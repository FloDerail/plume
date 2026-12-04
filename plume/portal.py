"""Écriture par le portail XDG RemoteDesktop, au lieu de `/dev/uinput`.

`ydotool` a besoin de `/dev/uinput`, donc d'une règle udev et d'un accès au
périphérique de la machine : impossible dans un bac à sable (Flatpak) et fragile
sur Wayland. Le portail `org.freedesktop.portal.RemoteDesktop` expose la même
capacité, mais **avec l'accord explicite de l'utilisateur** : il affiche une
fenêtre d'autorisation, une seule fois si la session est persistante.

Déroulé d'une injection :

1. `CreateSession` — ouvre une session de portail (aucun dialogue) ;
2. `SelectDevices(types=1)` — demande le clavier, avec `persist_mode=2` et le
   jeton de restauration enregistré lors de l'utilisation précédente ;
3. `Start` — affiche le dialogue si l'autorisation n'est pas déjà mémorisée ;
   le portail renvoie alors un nouveau jeton, à usage unique, réenregistré ici ;
4. `NotifyKeyboardKeysym` — frappe caractère par caractère, par *keysym* X11,
   donc indépendamment de la disposition clavier (é, à, ç passent sans
   gymnastique AZERTY/QWERTY) ;
5. `Session.Close` — referme la session : rien ne reste ouvert.

Tout passe par le bus de session D-Bus, rien par le réseau. Si le portail est
absent, refuse ou répond trop tard, l'appel renvoie `False` et son motif ; les
autres moyens d'écriture (AT-SPI, ydotool) prennent le relais.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

from . import paths

#: Destination et objet du portail.
BUS_NAME = "org.freedesktop.portal.Desktop"
OBJECT_PATH = "/org/freedesktop/portal/desktop"
REMOTE_DESKTOP = "org.freedesktop.portal.RemoteDesktop"
REQUEST = "org.freedesktop.portal.Request"
SESSION = "org.freedesktop.portal.Session"

#: Types de périphériques demandés (1 = clavier).
DEVICE_KEYBOARD = 1
#: Persistance de l'autorisation : 2 = jusqu'à révocation explicite.
PERSIST_UNTIL_REVOKED = 2
#: Touche relâchée / pressée, pour `NotifyKeyboardKeysym`.
RELEASED = 0
PRESSED = 1

#: Délai d'attente du dialogue d'autorisation (l'utilisateur doit cliquer).
AUTHORIZATION_TIMEOUT_S = 45.0
#: Délai d'attente des réponses sans dialogue (création de session, etc.).
QUIET_TIMEOUT_S = 10.0
#: Pause entre deux caractères : un terminal perd des touches si c'est trop court.
KEY_DELAY_S = 0.006
#: Longueur maximale d'une injection (une dictée reste courte).
MAX_CHARS = 4000
#: Identifiant présenté au portail hors Flatpak.
DEFAULT_APP_ID = "fr.plume.Plume"

#: Retour à la ligne et tabulation n'ont pas de keysym Unicode.
SPECIAL_KEYSYMS = {"\n": 0xFF0D, "\r": 0xFF0D, "\t": 0xFF09}


# --- partie pure (testable sans D-Bus) -------------------------------------
def keysym(char: str) -> int:
    """Keysym X11 d'un caractère : latin-1 tel quel, sinon ``0x01000000 + code``.

    C'est la convention X11 des keysyms Unicode : ``é`` vaut ``0xe9`` et ``œ``
    ``0x1000153``. Aucune disposition clavier n'entre en jeu ici.
    """
    if char in SPECIAL_KEYSYMS:
        return SPECIAL_KEYSYMS[char]
    code = ord(char)
    if 0x20 <= code <= 0x7E or 0xA0 <= code <= 0xFF:
        return code
    return 0x01000000 | code


def keysyms(text: str) -> list[int]:
    """Keysyms de tout un texte, dans l'ordre."""
    return [keysym(char) for char in text]


def token_path() -> Path:
    """Fichier où vit le jeton de restauration (lisible par l'utilisateur seul)."""
    return paths.config_dir() / "portal_token"


def read_token() -> str:
    """Jeton mémorisé, ou chaîne vide."""
    try:
        return token_path().read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def write_token(token: str) -> None:
    """Enregistre le jeton en 0600 ; un échec d'écriture n'interrompt rien."""
    if not token:
        return
    path = token_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(token + "\n", encoding="utf-8")
        path.chmod(0o600)
    except OSError:
        pass


def forget_token() -> bool:
    """Oublie l'autorisation : le prochain essai redemandera le dialogue."""
    try:
        token_path().unlink()
        return True
    except OSError:
        return False


def in_flatpak() -> bool:
    """Vrai dans un bac à sable Flatpak : le portail est alors le seul moyen."""
    return Path("/.flatpak-info").exists()


def app_id() -> str:
    """Identifiant présenté au portail : celui du Flatpak, sinon ``fr.plume.Plume``."""
    if in_flatpak():
        flatpak_id = os.environ.get("FLATPAK_ID", "").strip()
        if flatpak_id:
            return flatpak_id
    return DEFAULT_APP_ID


# --- accès D-Bus -----------------------------------------------------------
def _gio():
    """Gio et GLib importés à la demande : la CLI reste utilisable sans PyGObject."""
    import gi

    gi.require_version("Gio", "2.0")
    from gi.repository import Gio, GLib

    return Gio, GLib


def _connection():
    Gio, _GLib = _gio()
    return Gio.bus_get_sync(Gio.BusType.SESSION, None)


def _sender_segment(connection) -> str:
    """Segment d'objet dérivé du nom unique du bus (``:1.42`` → ``1_42``)."""
    unique = connection.get_unique_name() or ""
    return unique.lstrip(":").replace(".", "_")


def _request_path(connection, token: str) -> str:
    return f"{OBJECT_PATH}/request/{_sender_segment(connection)}/{token}"


def _session_path(connection, token: str) -> str:
    return f"{OBJECT_PATH}/session/{_sender_segment(connection)}/{token}"


def available() -> tuple[bool, str]:
    """Le portail répond-il, avec l'interface RemoteDesktop ?"""
    try:
        connection = _connection()
    except Exception as error:  # noqa: BLE001 - pas de bus, ou pas de PyGObject
        return False, f"bus de session indisponible : {error}"
    try:
        Gio, GLib = _gio()
        result = connection.call_sync(
            BUS_NAME,
            OBJECT_PATH,
            "org.freedesktop.DBus.Properties",
            "Get",
            GLib.Variant("(ss)", (REMOTE_DESKTOP, "version")),
            GLib.VariantType.new("(v)"),
            Gio.DBusCallFlags.NONE,
            5000,
            None,
        )
    except Exception as error:  # noqa: BLE001 - portail absent
        return False, f"portail RemoteDesktop absent : {error}"
    version = result.get_child_value(0).get_variant().get_uint32()
    return True, f"portail RemoteDesktop version {version}"


def _call(
    connection,
    method: str,
    signature: str,
    values,
    timeout_ms: int = int(QUIET_TIMEOUT_S * 1000),
):
    """Appel court du portail : renvoie le handle de requête, jamais le dialogue."""
    Gio, GLib = _gio()
    result = connection.call_sync(
        BUS_NAME,
        OBJECT_PATH,
        REMOTE_DESKTOP,
        method,
        GLib.Variant(signature, values),
        GLib.VariantType.new("(o)"),
        Gio.DBusCallFlags.NONE,
        int(timeout_ms),
        None,
    )
    return result.unpack() if result is not None else ()


def _subscribe(connection, path: str, timeout_s: float):
    """Abonne `Response` sur `path` et renvoie la fonction d'attente."""
    Gio, GLib = _gio()
    outcome: dict = {"response": None, "results": {}, "expired": False}
    loop = GLib.MainLoop()

    def on_signal(_conn, _sender, _object, _iface, _signal, parameters, *_rest):
        response, results = parameters.unpack()
        outcome["response"] = int(response)
        outcome["results"] = dict(results)
        loop.quit()

    subscription = connection.signal_subscribe(
        BUS_NAME, REQUEST, "Response", path, None, Gio.DBusSignalFlags.NONE, on_signal
    )

    def on_timeout() -> bool:
        outcome["expired"] = True
        loop.quit()
        return False

    timer = GLib.timeout_add(int(timeout_s * 1000), on_timeout)

    def wait() -> tuple[bool, dict]:
        try:
            loop.run()
        finally:
            if not outcome["expired"]:
                GLib.source_remove(timer)
            connection.signal_unsubscribe(subscription)
        # 1 = annulé par l'utilisateur, 2 = autre erreur : on ne force jamais.
        if outcome["expired"] or outcome["response"] != 0:
            return False, outcome["results"]
        return True, outcome["results"]

    return wait


def _request(connection, method: str, signature: str, values, token: str, timeout_s: float):
    """Abonne la réponse *avant* l'appel, puis attend : aucune course possible."""
    wait = _subscribe(connection, _request_path(connection, token), timeout_s)
    _call(connection, method, signature, values, timeout_ms=int(timeout_s * 1000))
    return wait()


class Session:
    """Session de portail ouverte : à utiliser comme contexte (`with`)."""

    def __init__(self, connection, path: str, devices: int = 0) -> None:
        self.connection = connection
        self.path = path
        self.devices = devices
        self.restore_token = ""

    # --- cycle de vie ------------------------------------------------------
    def close(self) -> None:
        Gio, _GLib = _gio()
        try:
            self.connection.call_sync(
                BUS_NAME, self.path, SESSION, "Close", None, None, Gio.DBusCallFlags.NONE, 2000, None
            )
        except Exception:  # noqa: BLE001 - fermer ne doit jamais échouer bruyamment
            pass

    def __enter__(self) -> "Session":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    # --- frappe ------------------------------------------------------------
    def key(self, value: int, state: int) -> None:
        Gio, GLib = _gio()
        self.connection.call_sync(
            BUS_NAME,
            OBJECT_PATH,
            REMOTE_DESKTOP,
            "NotifyKeyboardKeysym",
            GLib.Variant("(oa{sv}iu)", (self.path, {}, value, state)),
            None,
            Gio.DBusCallFlags.NONE,
            5000,
            None,
        )

    def type_text(self, text: str, key_delay_s: float = KEY_DELAY_S) -> None:
        for value in keysyms(text):
            self.key(value, PRESSED)
            self.key(value, RELEASED)
            if key_delay_s:
                time.sleep(key_delay_s)


def open_session(timeout_s: float = AUTHORIZATION_TIMEOUT_S) -> tuple["Session | None", str]:
    """Ouvre une session clavier, en demandant l'accord si nécessaire."""
    ok, detail = available()
    if not ok:
        return None, detail
    try:
        _Gio, GLib = _gio()
        connection = _connection()
        stamp = int(time.time() * 1000) % 100000
        session_token = f"plume{stamp}"
        session_path = _session_path(connection, session_token)

        create_token = f"create{stamp}"
        created, results = _request(
            connection,
            "CreateSession",
            "(a{sv})",
            (
                {
                    "handle_token": GLib.Variant("s", create_token),
                    "session_handle_token": GLib.Variant("s", session_token),
                },
            ),
            create_token,
            QUIET_TIMEOUT_S,
        )
        if not created:
            return None, "session refusée par le portail"
        session_path = str(results.get("session_handle") or session_path)

        select_token = f"select{stamp}"
        options: dict = {
            "handle_token": GLib.Variant("s", select_token),
            "types": GLib.Variant("u", DEVICE_KEYBOARD),
            "persist_mode": GLib.Variant("u", PERSIST_UNTIL_REVOKED),
        }
        saved = read_token()
        if saved:
            options["restore_token"] = GLib.Variant("s", saved)
        selected, _selected_results = _request(
            connection, "SelectDevices", "(oa{sv})", (session_path, options), select_token, QUIET_TIMEOUT_S
        )
        if not selected:
            return None, "sélection du clavier refusée par le portail"

        start_token = f"start{stamp}"
        started, start_results = _request(
            connection,
            "Start",
            "(osa{sv})",
            (session_path, "", {"handle_token": GLib.Variant("s", start_token)}),
            start_token,
            timeout_s,
        )
        if not started:
            return None, (
                "autorisation refusée ou expirée : cliquez sur « Autoriser » dans la fenêtre du portail"
            )

        session = Session(connection, session_path, devices=int(start_results.get("devices") or 0))
        session.restore_token = str(start_results.get("restore_token") or "")
        write_token(session.restore_token)
        if session.devices and not session.devices & DEVICE_KEYBOARD:
            session.close()
            return None, "le portail n'a accordé que la souris, pas le clavier"
        return session, "session clavier ouverte"
    except Exception as error:  # noqa: BLE001 - un portail absent ne doit rien casser
        return None, f"portail indisponible : {error}"


def type_text(text: str, key_delay_s: float = KEY_DELAY_S) -> tuple[bool, str]:
    """Écrit `text` via le portail, dans la fenêtre focalisée."""
    cleaned = str(text or "")
    if not cleaned.strip():
        return False, "texte vide"
    if len(cleaned) > MAX_CHARS:
        return False, f"texte trop long pour le portail ({len(cleaned)} caractères, maximum {MAX_CHARS})"
    session, detail = open_session()
    if session is None:
        return False, detail
    try:
        session.type_text(cleaned, key_delay_s)
        return True, f"portail ({len(cleaned)} caractères)"
    except Exception as error:  # noqa: BLE001 - session fermée, refus du portail…
        return False, f"portail : {error}"
    finally:
        session.close()


def repeat_key(value: int, count: int) -> tuple[bool, str]:
    """Frappe `count` fois une même touche (retour arrière pour annuler)."""
    if count <= 0:
        return False, "rien à frapper"
    session, detail = open_session()
    if session is None:
        return False, detail
    try:
        for _ in range(count):
            session.key(value, PRESSED)
            session.key(value, RELEASED)
        return True, f"{count} frappes (portail)"
    except Exception as error:  # noqa: BLE001 - session fermée, refus, etc.
        return False, f"portail : {error}"
    finally:
        session.close()


def authorize() -> tuple[bool, str]:
    """Ouvre puis referme une session : mémorise l'autorisation pour la suite."""
    session, detail = open_session()
    if session is None:
        return False, detail
    session.close()
    return True, "autorisation mémorisée" if read_token() else detail


def describe() -> dict:
    """État lisible par `plume state` et par l'interface graphique."""
    ok, detail = available()
    return {
        "available": ok,
        "detail": detail,
        "token": bool(read_token()),
        "flatpak": in_flatpak(),
        "app_id": app_id(),
    }
