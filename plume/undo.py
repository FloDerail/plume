"""Dernière dictée : la mémoriser pour pouvoir l'annuler.

Une transcription ratée oblige aujourd'hui à effacer le texte à la main. Plume
note donc la dernière insertion (texte, longueur, heure, canal) dans son état
local, puis sait la retirer en rejouant des retours arrière.

Trois garde-fous, parce qu'un retrait est irréversible :

* la note expire au bout de quelques minutes — au-delà, le curseur a bougé et
  l'effacement abîmerait un autre texte ;
* le nombre de caractères est borné ;
* l'appelant doit confirmer (`plume undo` demande, `--yes` pour un script).

Rien du texte dicté n'est conservé plus longtemps que nécessaire : la note est
effacée dès qu'elle sert, et une nouvelle dictée remplace l'ancienne.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from . import paths

#: Au-delà de ce délai, le contexte a changé : on refuse d'effacer.
MAX_AGE_S = 600.0
#: Nombre maximal de caractères retirés d'un coup.
MAX_CHARS = 500
#: Touche Retour arrière (keysym X11 / code clavier evdev).
BACKSPACE_KEYSYM = 0xFF08
BACKSPACE_KEYCODE = 14


def state_path() -> Path:
    """Fichier où vit la note de la dernière dictée."""
    return paths.state_dir() / "last_dictation.json"


def record(text: str, channel: str = "") -> None:
    """Note la dernière insertion (silencieusement : jamais bloquant)."""
    cleaned = str(text or "")
    if not cleaned:
        return
    payload = {
        "text": cleaned,
        "chars": len(cleaned),
        "at": time.time(),
        "channel": str(channel or ""),
    }
    path = state_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        path.chmod(0o600)
    except OSError:
        pass


def last() -> dict | None:
    """Note enregistrée, ou None si aucune dictée récente."""
    try:
        payload = json.loads(state_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(payload, dict) or not payload.get("chars"):
        return None
    return payload


def clear() -> None:
    """Oublie la note (après un retrait, ou sur demande)."""
    try:
        state_path().unlink()
    except OSError:
        pass


def check(max_age_s: float = MAX_AGE_S) -> tuple[bool, str, dict | None]:
    """La note est-elle utilisable ? (âge, longueur)"""
    payload = last()
    if payload is None:
        return False, "aucune dictée à annuler", None
    age = time.time() - float(payload.get("at") or 0)
    if age > max_age_s:
        return False, (
            f"dernière dictée trop ancienne ({age / 60:.0f} min) : "
            "effacez à la main, pour ne rien abîmer"
        ), None
    if int(payload.get("chars") or 0) > MAX_CHARS:
        return False, f"texte trop long à annuler d'un coup ({payload['chars']} caractères)", None
    return True, f"{payload['chars']} caractères", payload


def apply(config=None) -> tuple[bool, str]:
    """Retire la dernière dictée en rejouant des retours arrière."""
    ok, detail, payload = check()
    if not ok or payload is None:
        return False, detail
    count = int(payload["chars"])

    from . import delivery, injection, portal

    if delivery.portal_allowed(config):
        done, message = portal.repeat_key(BACKSPACE_KEYSYM, count)
        if done:
            clear()
            return True, f"{count} caractères retirés (portail)"
        if portal.in_flatpak():
            return False, message

    done, message = injection.repeat_key(BACKSPACE_KEYCODE, count)
    if done:
        clear()
        return True, f"{count} caractères retirés (clavier)"
    return False, f"{message} ; {detail}"
