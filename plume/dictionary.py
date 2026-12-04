"""Dictionnaire personnel : corriger les mots que la dictée entend mal.

La reconnaissance vocale écrit ce qu'elle entend : un prénom, un nom de logiciel
ou un jargon ressortent souvent mal (« drif » pour Drift, « vosk » pour Vosk).
Le dictionnaire applique vos remplacements après la transcription, **mot
entier** et sans tenir compte des majuscules : « drif » → « Drift » corrige
« Drif », « drif » et « DRIF », mais jamais « driftwood ».

Fichier : `~/.config/plume/dictionnaire.toml`

    [remplacements]
    "drif" = "Drift"
    "vosk" = "Vosk"

Aucune correction n'est inventée : seules vos règles s'appliquent, dans l'ordre
des expressions les plus longues d'abord, pour que « point com » passe avant
« point ».
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

from . import paths

#: Nombre maximal de règles (au-delà, la dictée ralentirait pour rien).
MAX_ENTRIES = 200


def path() -> Path:
    """Fichier du dictionnaire."""
    return paths.config_dir() / "dictionnaire.toml"


def load() -> dict[str, str]:
    """Règles enregistrées (mot entendu → mot écrit)."""
    try:
        data = tomllib.loads(path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    rules = data.get("remplacements")
    if not isinstance(rules, dict):
        return {}
    return {str(source): str(target) for source, target in rules.items() if str(source).strip()}


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def save(rules: dict[str, str]) -> tuple[bool, str]:
    """Écrit le dictionnaire, en conservant les règles triées."""
    document = ["# Dictionnaire personnel de Plume.", "# Chaque ligne : ce que la dictée entend → ce qu'elle doit écrire.", "", "[remplacements]"]
    for source in sorted(rules):
        document.append(f'"{_escape(source)}" = "{_escape(rules[source])}"')
    target = path()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("\n".join(document) + "\n", encoding="utf-8")
    except OSError as error:
        return False, f"écriture impossible : {error}"
    return True, f"{len(rules)} règle(s) enregistrée(s)"


def add(source: str, target: str) -> tuple[bool, str]:
    """Ajoute ou remplace une règle."""
    heard = " ".join(str(source or "").split())
    written = " ".join(str(target or "").split())
    if not heard or not written:
        return False, "il faut un mot entendu et un mot écrit"
    rules = load()
    if heard not in rules and len(rules) >= MAX_ENTRIES:
        return False, f"dictionnaire plein ({MAX_ENTRIES} règles) : retirez-en une d'abord"
    rules[heard] = written
    return save(rules)


def remove(source: str) -> tuple[bool, str]:
    """Retire une règle (silencieux si elle n'existe pas)."""
    heard = " ".join(str(source or "").split())
    rules = load()
    if heard not in rules:
        return False, f"règle absente : {heard or '(vide)'}"
    del rules[heard]
    return save(rules)


def entries() -> list[tuple[str, str]]:
    """Règles triées, pour l'affichage."""
    return sorted(load().items())


def apply(text: str) -> str:
    """Applique les règles au texte transcrit (mot entier, casse ignorée)."""
    rules = load()
    cleaned = str(text or "")
    if not rules or not cleaned:
        return cleaned
    # Le plus long d'abord : « point com » avant « point ».
    ordered = sorted(rules, key=len, reverse=True)
    pattern = re.compile(r"\b(" + "|".join(re.escape(word) for word in ordered) + r")\b", re.IGNORECASE)
    lowered = {word.lower(): rules[word] for word in ordered}
    return pattern.sub(lambda match: lowered.get(match.group(0).lower(), match.group(0)), cleaned)
