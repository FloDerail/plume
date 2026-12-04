"""Moteurs en ligne, facultatifs et jamais activés par défaut.

Plume fonctionne sans réseau. Ce module ajoute deux services distants, chacun
désactivé tant que l'utilisateur ne le demande pas explicitement :

* **Mistral — transcription** (`Voxtral`) : l'audio de la dictée est envoyé à
  `api.mistral.ai` et le texte revient. C'est le seul cas où une partie de votre
  voix quitte la machine, et il n'arrive que si le moteur `mistral` est choisi.
* **Relecture du texte** (Mistral ou Claude) : après une dictée locale, le
  **texte seul** est envoyé pour corriger la ponctuation, les majuscules et les
  hésitations. L'audio, lui, ne sort jamais par ce chemin.

Chaque appel échoue proprement : pas de clé, pas de réseau, réponse illisible →
on renvoie le motif et l'appelant retombe sur le moteur local.

La clé d'accès n'est jamais écrite dans la configuration : elle est lue dans la
variable d'environnement (`MISTRAL_API_KEY`, `ANTHROPIC_API_KEY`), puis dans le
trousseau GNOME si `secret-tool` est disponible, puis dans
`~/.config/plume/cloud.toml` en 0600 — dernier recours, pour les machines sans
trousseau.
"""

from __future__ import annotations

import json
import os
import shutil
import tomllib
import urllib.error
import urllib.request
import uuid
from pathlib import Path

from . import paths

#: Fournisseurs connus.
PROVIDERS = ("mistral", "claude")

#: Points d'entrée (fixes : aucune URL n'est construite à partir d'une entrée).
MISTRAL_API = "https://api.mistral.ai/v1"
ANTHROPIC_API = "https://api.anthropic.com/v1"
#: Version d'API exigée par Anthropic.
ANTHROPIC_VERSION = "2023-06-01"

#: Modèles par défaut, surchargeables par variable d'environnement.
TRANSCRIBE_MODEL = os.environ.get("PLUME_MISTRAL_TRANSCRIBE_MODEL", "voxtral-mini-latest")
MISTRAL_TEXT_MODEL = os.environ.get("PLUME_MISTRAL_TEXT_MODEL", "mistral-small-latest")
CLAUDE_TEXT_MODEL = os.environ.get("PLUME_CLAUDE_TEXT_MODEL", "claude-sonnet-4-5")

#: Délais : une dictée doit répondre vite, une relecture peut prendre plus.
TRANSCRIBE_TIMEOUT_S = 45.0
CLEANUP_TIMEOUT_S = 25.0
#: Taille maximale envoyée (une dictée de plusieurs minutes reste bien en dessous).
MAX_AUDIO_BYTES = 20 * 1024 * 1024

#: Assistants déjà connectés sur la machine : aucune clé, aucun paiement à l'usage.
#: (nom, libellé, binaire, arguments, prompt par l'entrée standard)
CLIS: tuple[tuple[str, str, str, tuple[str, ...], bool], ...] = (
    ("claude", "Claude Code", "claude", ("-p", "--output-format", "text"), True),
    (
        "vibe",
        "Mistral Vibe",
        "vibe",
        ("--output", "text", "--max-turns", "2", "--max-price", "0.15"),
        False,
    ),
    ("gemini", "Gemini CLI", "gemini", ("-p",), True),
)
#: Délai d'un appel CLI : un abonnement peut être lent au démarrage.
CLI_TIMEOUT_S = 90.0
#: Une réponse qui est en fait un message d'erreur du CLI.
CLI_ERRORS = (
    "quota",
    "rate limit",
    "weekly limit",
    "usage limit",
    "hit your",
    "resets ",
    "too many requests",
    "try again",
    "not logged in",
    "please log in",
    "login required",
    "authentification",
    "session expired",
    "invalid api key",
    "credit balance",
)
_ANSI_RE = __import__("re").compile(r"\x1b\[[0-9;]*[A-Za-z]")

#: Consignes de relecture : corriger sans jamais inventer.
CLEANUP_PROMPT = """Tu corriges la transcription d'une dictée vocale en français.

Règles absolues :
- ne remplace aucun mot par un synonyme et n'ajoute aucune information ;
- corrige seulement la ponctuation, les majuscules, les espaces et les accents ;
- supprime les hésitations (« euh », « hum », « bah ») et les répétitions involontaires ;
- conserve les noms propres, les sigles et les chiffres tels quels ;
- rends uniquement le texte corrigé, sans commentaire, sans guillemets, sans préambule ;
- si le texte est vide, rends-le vide ; si tu ne comprends pas, rends-le inchangé.
"""


# --- clés d'accès ----------------------------------------------------------
def _cloud_file() -> Path:
    return paths.config_dir() / "cloud.toml"


def _env_key(provider: str) -> str:
    variable = {"mistral": "MISTRAL_API_KEY", "claude": "ANTHROPIC_API_KEY"}.get(provider, "")
    return os.environ.get(variable, "").strip() if variable else ""


def _keyring_key(provider: str) -> str:
    """Clé du trousseau GNOME, si `secret-tool` existe."""
    if not shutil.which("secret-tool"):
        return ""
    from .util import run

    result = run(
        ["secret-tool", "lookup", "service", "plume", "provider", provider], timeout=10
    )
    return (result.stdout or "").strip() if result.returncode == 0 else ""


def _file_key(provider: str) -> str:
    try:
        data = tomllib.loads(_cloud_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    section = data.get(provider)
    if not isinstance(section, dict):
        return ""
    return str(section.get("api_key") or "").strip()


def api_key(provider: str) -> str:
    """Clé d'accès : environnement, puis trousseau, puis fichier 0600."""
    for source in (_env_key, _keyring_key, _file_key):
        value = source(provider)
        if value:
            return value
    return ""


def key_source(provider: str) -> str:
    """D'où vient la clé (pour l'affichage, jamais la clé elle-même)."""
    if _env_key(provider):
        return "variable d'environnement"
    if _keyring_key(provider):
        return "trousseau GNOME"
    if _file_key(provider):
        return f"fichier {_cloud_file()} (0600)"
    return "aucune"


def store_key(provider: str, value: str) -> tuple[bool, str]:
    """Enregistre la clé dans le trousseau, ou à défaut dans un fichier 0600."""
    key = str(value or "").strip()
    if provider not in PROVIDERS:
        return False, f"fournisseur inconnu : {provider}"
    if not key:
        return False, "clé vide"
    if shutil.which("secret-tool"):
        from .util import run

        result = run(
            ["secret-tool", "store", "--label", f"Plume ({provider})", "service", "plume", "provider", provider],
            timeout=10,
            input=key,
        )
        if result.returncode == 0:
            return True, f"clé {provider} enregistrée dans le trousseau GNOME"
    path = _cloud_file()
    try:
        data: dict = {}
        if path.exists():
            try:
                data = tomllib.loads(path.read_text(encoding="utf-8"))
            except ValueError:
                data = {}
        entry = data.get(provider) if isinstance(data.get(provider), dict) else {}
        entry["api_key"] = key
        data[provider] = entry
        document = []
        for name, section in sorted(data.items()):
            if not isinstance(section, dict):
                continue
            document.append(f"[{name}]")
            for field, field_value in section.items():
                document.append(f'{field} = "{str(field_value).replace(chr(34), chr(92) + chr(34))}"')
            document.append("")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(document), encoding="utf-8")
        path.chmod(0o600)
    except OSError as error:
        return False, f"enregistrement impossible : {error}"
    return True, f"clé {provider} enregistrée dans {path} (0600)"


def forget_key(provider: str) -> tuple[bool, str]:
    """Oublie la clé : trousseau et fichier."""
    removed = False
    if shutil.which("secret-tool"):
        from .util import run

        result = run(["secret-tool", "clear", "service", "plume", "provider", provider], timeout=10)
        removed = result.returncode == 0
    path = _cloud_file()
    if path.exists():
        try:
            data = tomllib.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            data = {}
        if provider in data:
            data.pop(provider)
            document = []
            for name, section in sorted(data.items()):
                if not isinstance(section, dict):
                    continue
                document.append(f"[{name}]")
                document.extend(f'{field} = "{value}"' for field, value in section.items())
                document.append("")
            try:
                path.write_text("\n".join(document), encoding="utf-8")
                removed = True
            except OSError:
                pass
    return (True, "clé oubliée") if removed else (False, "aucune clé enregistrée")


def available(provider: str) -> tuple[bool, str]:
    """Le fournisseur est-il utilisable ? (clé présente, module réseau prêt)"""
    if provider not in PROVIDERS:
        return False, f"fournisseur inconnu : {provider}"
    if not api_key(provider):
        return False, f"aucune clé {provider} (plume key --set {provider})"
    from . import portal

    if portal.in_flatpak():
        return False, (
            "le bac à sable Flatpak de Plume n'a pas d'accès réseau : "
            "utilisez la version installée dans votre dossier personnel"
        )
    return True, f"clé {provider} présente ({key_source(provider)})"


# --- assistants déjà connectés (CLI) ---------------------------------------
def cli_providers() -> list[tuple[str, str, bool]]:
    """(nom, libellé, installé ?) pour chaque CLI connu."""
    return [(name, label, shutil.which(binary) is not None) for name, label, binary, _args, _stdin in CLIS]


def first_cli() -> str:
    """Premier CLI disponible, ou chaîne vide."""
    for name, _label, binary, _args, _stdin in CLIS:
        if shutil.which(binary):
            return name
    return ""


def cli_available() -> tuple[bool, str]:
    """Y a-t-il un assistant déjà connecté, utilisable sans clé ?"""
    name = os.environ.get("PLUME_CLEANUP_CLI", "").strip() or first_cli()
    if not name:
        return False, "aucun CLI trouvé (claude, vibe, gemini)"
    for candidate, label, binary, _args, _stdin in CLIS:
        if candidate == name:
            if not shutil.which(binary):
                return False, f"{label} introuvable ({binary})"
            return True, f"{label} déjà connecté (abonnement, aucune clé)"
    return False, f"CLI inconnu : {name}"


def _cli_command(provider: str, prompt_path: Path) -> tuple[list[str], bool]:
    """Commande du CLI et indication « prompt par l'entrée standard »."""
    for name, _label, binary, args, stdin_prompt in CLIS:
        if name != provider:
            continue
        if provider == "vibe":
            return [binary, *args, "--prompt-file", str(prompt_path), "--time-limit", str(int(CLI_TIMEOUT_S))], stdin_prompt
        return [binary, *args], stdin_prompt
    return [], False


def _words(value: str) -> set[str]:
    """Mots normalisés (minuscules, sans ponctuation) pour comparer deux textes."""
    import unicodedata

    folded = unicodedata.normalize("NFKC", value).lower()
    cleaned = "".join(char if char.isalnum() or char.isspace() else " " for char in folded)
    return {word for word in cleaned.split() if word}


def resembles(original: str, proposal: str, minimum: float = 0.45) -> bool:
    """La relecture ressemble-t-elle au texte dicté ?

    Un modèle qui répond à côté — ou un CLI qui renvoie un message de quota à la
    place du texte — produit une phrase sans rapport. On exige donc que la
    majorité des mots soient communs, ce qui laisse passer la ponctuation, les
    accents et les « euh » retirés.
    """
    source = _words(original)
    if not source:
        return False
    produced = _words(proposal)
    if not produced:
        return False
    common = len(source & produced)
    return common / max(1, len(source)) >= minimum


def cleanup_cli(text: str, provider: str = "") -> tuple[bool, str]:
    """Relit le texte avec un assistant déjà connecté (aucune clé, aucun coût).

    Sans nom explicite, les CLI installés sont essayés l'un après l'autre : si
    Claude Code a épuisé son quota, Vibe prend le relais sans que l'utilisateur
    ait à changer quoi que ce soit.
    """
    forced = provider or os.environ.get("PLUME_CLEANUP_CLI", "").strip()
    if forced:
        return _cleanup_one(text, forced)

    installed = [name for name, _label, binary, _args, _stdin in CLIS if shutil.which(binary)]
    if not installed:
        return False, "aucun CLI trouvé (claude, vibe, gemini)"
    failures: list[str] = []
    for name in installed:
        done, detail = _cleanup_one(text, name)
        if done:
            return True, detail
        failures.append(detail)
    return False, " ; ".join(failures)


def _cleanup_one(text: str, chosen: str) -> tuple[bool, str]:
    """Un seul assistant : prépare le prompt, l'exécute, vérifie la réponse."""

    from .util import run

    paths.ensure_dirs()
    prompt = f"{CLEANUP_PROMPT}\nTexte à corriger :\n{text}\n"
    prompt_path = paths.tmp_dir() / f"plume-cleanup-{uuid.uuid4().hex[:8]}.txt"
    try:
        prompt_path.parent.mkdir(parents=True, exist_ok=True)
        prompt_path.write_text(prompt, encoding="utf-8")
        prompt_path.chmod(0o600)
    except OSError as error:
        return False, f"fichier de prompt impossible : {error}"

    command, stdin_prompt = _cli_command(chosen, prompt_path)
    if not command:
        prompt_path.unlink(missing_ok=True)
        return False, f"CLI inconnu : {chosen}"
    handle = None
    try:
        if stdin_prompt:
            handle = prompt_path.open("r", encoding="utf-8")
        result = run(command, timeout=CLI_TIMEOUT_S, stdin=handle)
    except Exception as error:  # noqa: BLE001 - une relecture ne doit jamais casser la dictée
        return False, f"{chosen} : {error}"
    finally:
        if handle is not None:
            handle.close()
        prompt_path.unlink(missing_ok=True)

    output = _ANSI_RE.sub("", result.stdout or "").strip()
    if result.returncode == 124:
        return False, f"{chosen} : délai dépassé"
    if not output:
        reason = (result.stderr or "").strip().splitlines()
        return False, f"{chosen} : aucune réponse{f' ({reason[-1][:120]})' if reason else ''}"
    head = output[:400].lower()
    for pattern in CLI_ERRORS:
        if pattern in head:
            return False, f"{chosen} : {output.splitlines()[0][:140]}"
    if len(output) > max(80, int(len(text) * 2)):
        return False, f"{chosen} : réponse suspecte (trop longue), texte d'origine conservé"
    if not resembles(text, output):
        return False, f"{chosen} : réponse sans rapport avec le texte, texte d'origine conservé"
    return True, output


# --- transport -------------------------------------------------------------
def _post(url: str, body: bytes, headers: dict[str, str], timeout: float) -> tuple[bool, dict | str]:
    """POST minimal, sans dépendance : renvoie le JSON ou un motif lisible."""
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")  # noqa: S310 - URL fixe
    try:
        with urllib.request.urlopen(request, timeout=timeout) as answer:  # noqa: S310 - URL fixe, https
            payload = answer.read()
    except urllib.error.HTTPError as error:
        detail = ""
        try:
            detail = error.read().decode("utf-8", "replace")[:200]
        except Exception:  # noqa: BLE001 - corps illisible
            detail = ""
        mapping = {
            401: "clé refusée",
            403: "accès interdit (offre ou pays)",
            402: "crédit épuisé",
            413: "audio trop long",
            422: "requête refusée",
            429: "trop de requêtes, réessayez dans un instant",
        }
        return False, f"{mapping.get(error.code, f'erreur HTTP {error.code}')}{f' : {detail}' if detail else ''}"
    except urllib.error.URLError as error:
        return False, f"réseau indisponible ({error.reason})"
    except Exception as error:  # noqa: BLE001 - timeouts, DNS, TLS…
        return False, f"appel impossible : {error}"
    try:
        return True, json.loads(payload or b"{}")
    except ValueError:
        return False, "réponse illisible"


def _multipart(fields: dict[str, str], file_field: str, filename: str, content: bytes) -> tuple[bytes, str]:
    boundary = f"----plume{uuid.uuid4().hex}"
    chunks: list[bytes] = []
    for name, value in fields.items():
        chunks.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
        )
    chunks.append(
        f'--{boundary}\r\nContent-Disposition: form-data; name="{file_field}"; '
        f'filename="{filename}"\r\nContent-Type: audio/wav\r\n\r\n'.encode()
    )
    chunks.append(content)
    chunks.append(f"\r\n--{boundary}--\r\n".encode())
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


# --- transcription ---------------------------------------------------------
def transcribe(path: Path, config=None, language: str = "fr") -> tuple[bool, str]:
    """Transcrit un fichier WAV avec Mistral (Voxtral). L'audio quitte la machine."""
    ok, detail = available("mistral")
    if not ok:
        return False, detail
    try:
        content = Path(path).read_bytes()
    except OSError as error:
        return False, f"audio illisible : {error}"
    if not content:
        return False, "audio vide"
    if len(content) > MAX_AUDIO_BYTES:
        return False, f"audio trop lourd ({len(content) // (1024 * 1024)} Mio, maximum 20)"

    body, content_type = _multipart(
        {"model": TRANSCRIBE_MODEL, "language": language},
        "file",
        Path(path).name,
        content,
    )
    sent, answer = _post(
        f"{MISTRAL_API}/audio/transcriptions",
        body,
        {"Authorization": f"Bearer {api_key('mistral')}", "Content-Type": content_type},
        TRANSCRIBE_TIMEOUT_S,
    )
    if not sent:
        return False, f"Mistral : {answer}"
    text = ""
    if isinstance(answer, dict):
        text = str(answer.get("text") or "").strip()
        if not text:
            segments = answer.get("segments")
            if isinstance(segments, list):
                text = " ".join(str(item.get("text", "")) for item in segments if isinstance(item, dict)).strip()
    if not text:
        return False, "Mistral : réponse sans texte"
    return True, text


# --- relecture du texte ----------------------------------------------------
def _request_text(provider: str, text: str) -> tuple[bool, dict | str]:
    """Envoie le texte au fournisseur choisi (jamais d'audio ici)."""
    if provider == "mistral":
        body = json.dumps(
            {
                "model": MISTRAL_TEXT_MODEL,
                "temperature": 0,
                "messages": [
                    {"role": "system", "content": CLEANUP_PROMPT},
                    {"role": "user", "content": text},
                ],
            }
        ).encode()
        return _post(
            f"{MISTRAL_API}/chat/completions",
            body,
            {"Authorization": f"Bearer {api_key('mistral')}", "Content-Type": "application/json"},
            CLEANUP_TIMEOUT_S,
        )
    body = json.dumps(
        {
            "model": CLAUDE_TEXT_MODEL,
            "max_tokens": 2048,
            "system": CLEANUP_PROMPT,
            "messages": [{"role": "user", "content": text}],
        }
    ).encode()
    return _post(
        f"{ANTHROPIC_API}/messages",
        body,
        {
            "x-api-key": api_key("claude"),
            "anthropic-version": ANTHROPIC_VERSION,
            "content-type": "application/json",
        },
        CLEANUP_TIMEOUT_S,
    )


def _extract_text(provider: str, answer: dict) -> str:
    if provider == "mistral":
        choices = answer.get("choices")
        if isinstance(choices, list) and choices:
            message = choices[0].get("message") if isinstance(choices[0], dict) else {}
            if isinstance(message, dict):
                return str(message.get("content") or "").strip()
        return ""
    blocks = answer.get("content")
    if isinstance(blocks, list):
        return " ".join(
            str(block.get("text") or "") for block in blocks if isinstance(block, dict) and block.get("type") == "text"
        ).strip()
    return ""


def cleanup(text: str, config=None, provider: str = "") -> tuple[bool, str]:
    """Relit le texte dicté (ponctuation, hésitations) : le texte seul transite."""
    cleaned = " ".join(str(text or "").split())
    if not cleaned:
        return False, "texte vide"
    chosen = provider or str((config or {}).get("dictation.cleanup", "none") if config is not None else "none")
    if chosen == "cli":
        return cleanup_cli(cleaned)
    if chosen.startswith("cli:"):
        return cleanup_cli(cleaned, chosen.split(":", 1)[1])
    if chosen not in PROVIDERS:
        return False, "aucune relecture configurée"
    ok, detail = available(chosen)
    if not ok:
        return False, detail

    sent, answer = _request_text(chosen, cleaned)
    if not sent:
        return False, f"{chosen} : {answer}"
    proposal = _extract_text(chosen, answer if isinstance(answer, dict) else {})
    if not proposal:
        return False, f"{chosen} : réponse vide"
    # Garde-fou : une relecture ne doit ni inventer, ni doubler, ni répondre à côté.
    if len(proposal) > max(80, int(len(cleaned) * 2)):
        return False, f"{chosen} : réponse suspecte (trop longue), texte d'origine conservé"
    if not resembles(cleaned, proposal):
        return False, f"{chosen} : réponse sans rapport avec le texte, texte d'origine conservé"
    return True, proposal


def describe(config=None) -> dict[str, object]:
    """État des services en ligne, pour `plume state` et la fenêtre de réglages."""
    engine = str((config or {}).get("dictation.engine", "vosk") if config is not None else "vosk")
    mode = str((config or {}).get("dictation.cleanup", "none") if config is not None else "none")
    return {
        "engine": engine,
        "cleanup": mode,
        "cli": cli_available(),
        "clis": cli_providers(),
        "mistral": available("mistral"),
        "claude": available("claude"),
        "mistral_source": key_source("mistral"),
        "claude_source": key_source("claude"),
    }
