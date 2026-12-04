#!/usr/bin/env python3
"""Génère `flatpak/python-sources.yml` depuis PyPI, empreintes comprises.

Un manifeste Flatpak ne peut pas télécharger pendant la construction : chaque
paquet Python doit être déclaré en source, avec son URL et son `sha256`. Ce
script interroge PyPI (réseau, à la génération seulement), résout les
dépendances et écrit le module `python-deps` correspondant.

    python3 scripts/flatpak_sources.py            # écrit le fichier
    python3 scripts/flatpak_sources.py --check    # ne fait qu'afficher

Aucun privilège, aucune installation : le résultat est relu et versionné.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path

#: Racine du dépôt.
ROOT = Path(__file__).resolve().parent.parent
#: Fichier produit.
TARGET = ROOT / "flatpak" / "python-sources.yml"

#: Paquets de l'application et versions épinglées (reproductibilité).
REQUIREMENTS = {"vosk": "0.3.45"}

#: Dépendances attendues de vosk, figées ici pour ne pas dépendre de PyPI.
EXTRA = {
    "cffi": None,
    "pycparser": None,
    "requests": None,
    "charset-normalizer": None,
    "idna": None,
    "urllib3": None,
    "certifi": None,
    "srt": None,
    "tqdm": None,
    "websockets": None,
}


def fetch(name: str, version: str | None = None) -> dict:
    url = f"https://pypi.org/pypi/{name}/json" if not version else f"https://pypi.org/pypi/{name}/{version}/json"
    with urllib.request.urlopen(url, timeout=30) as answer:  # noqa: S310 - URL fixe, https
        return json.load(answer)


def wheel_for(data: dict, python: str = "3.11") -> dict | None:
    """Meilleure source pour `python` sur x86_64 : roue native, puis universelle, puis sdist."""
    major, minor = python.split(".")[:2]
    abi = f"cp{major}{minor}"
    candidates: list[tuple[int, dict]] = []
    for item in data.get("urls", []):
        name = item["filename"]
        if name.endswith(".tar.gz"):
            candidates.append((3, item))
            continue
        if not name.endswith(".whl"):
            continue
        if "macosx" in name or "win" in name or "aarch64" in name or "armv7l" in name:
            continue
        if "x86_64" not in name and "py3-none-any" not in name:
            continue
        # Roue compilée pour une autre version de Python : inutilisable ici.
        for tag in ("cp39", "cp310", "cp312", "cp313", "cp314"):
            if tag in name and tag != abi:
                break
        else:
            if abi in name and "manylinux" in name:
                candidates.append((0, item))
            elif ("abi3" in name or "py3-none" in name) and "manylinux" in name:
                candidates.append((1, item))
            elif "py3-none-any" in name:
                candidates.append((2, item))
    if not candidates:
        return None
    return sorted(candidates, key=lambda pair: pair[0])[0][1]


def resolve(names: dict[str, str | None], python: str = "3.11") -> tuple[list[dict], list[str]]:
    wheels: list[dict] = []
    problems: list[str] = []
    for name, version in names.items():
        try:
            data = fetch(name, version)
        except Exception as error:  # noqa: BLE001 - réseau absent : on le dit
            problems.append(f"{name} : {error}")
            continue
        chosen = wheel_for(data, python)
        if chosen is None:
            problems.append(f"{name} : aucune roue binaire utilisable (à compiler à la main)")
            continue
        wheels.append({"name": name, "version": data["info"]["version"], "wheel": chosen})
    return wheels, problems


def render(wheels: list[dict], python: str = "3.11") -> str:
    # Un module inclus doit être un mapping, pas une liste : flatpak-builder
    # attend ici la définition d'un module unique.
    lines = [
        "# Généré par scripts/flatpak_sources.py — ne pas éditer à la main.",
        "# Roues Python épinglées pour la construction Flatpak (aucun réseau au build).",
        f"# Interpréteur visé : CPython {python} (celui du SDK GNOME).",
        "name: python-deps",
        "buildsystem: simple",
        "build-commands:",
        # Les dépendances sont toutes listées ici : --no-deps évite que pip
        # cherche un index inexistant pendant la construction.
        '  - for f in *.tar.gz; do test -e "$f" && '
        "pip3 install --no-index --no-build-isolation --no-deps --prefix=/app \"$f\"; done || true",
        "  - pip3 install --no-index --no-build-isolation --no-deps --prefix=/app *.whl",
        "sources:",
    ]
    for item in sorted(wheels, key=lambda wheel: wheel["name"]):
        filename = item["wheel"]["filename"]
        lines.extend(
            [
                f"  # {item['name']} {item['version']}",
                "  - type: file",
                f"    url: {item['wheel']['url']}",
                f"    sha256: {item['wheel']['digests']['sha256']}",
                f"    dest-filename: {filename}",
            ]
        )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="afficher sans écrire")
    parser.add_argument("--python", default="3.11", help="version de Python du runtime (défaut 3.11)")
    args = parser.parse_args(argv)

    wheels, problems = resolve({**REQUIREMENTS, **EXTRA}, args.python)
    for problem in problems:
        print(f"  ! {problem}", file=sys.stderr)
    content = render(wheels, args.python)
    if args.check:
        print(content)
        return 0 if not problems else 1
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_text(content, encoding="utf-8")
    print(f"{len(wheels)} roues épinglées → {TARGET}")
    return 0 if not problems else 1


if __name__ == "__main__":
    raise SystemExit(main())
