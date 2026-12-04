#!/usr/bin/env bash
# Construit et installe Plume en Flatpak, au niveau de l'utilisateur.
#
# Ce script ne demande AUCUN privilège : tout reste dans ~/.local/share/flatpak.
# Il refuse de continuer si les outils ou le runtime manquent, et affiche alors
# la commande exacte à lancer — jamais de sudo implicite.
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MANIFEST="$PROJECT_DIR/flatpak/fr.plume.Plume.yml"
BUILD_DIR="$PROJECT_DIR/build-dir"
RUNTIME_VERSION="51"

DRY_RUN=0
for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY_RUN=1 ;;
    -h|--help)
      cat <<'USAGE'
Usage : scripts/build-flatpak.sh [--dry-run]

Construit le paquet Flatpak de Plume et l'installe pour l'utilisateur courant.

Prérequis (à installer une fois, avec votre accord) :
  sudo apt install flatpak-builder
  flatpak install --user flathub org.gnome.Platform//51 org.gnome.Sdk//51

Le modèle Vosk n'est pas inclus dans le paquet (~50 Mio) : après installation,
copiez-le dans le dossier indiqué par « flatpak run fr.plume.Plume state ».
USAGE
      exit 0
      ;;
  esac
done

say() { printf '  %s\n' "$*"; }

echo "Flatpak de Plume"
missing=0
if ! command -v flatpak >/dev/null 2>&1; then
  say "flatpak absent : sudo apt install flatpak"
  missing=1
fi
if ! command -v flatpak-builder >/dev/null 2>&1; then
  say "flatpak-builder absent : sudo apt install flatpak-builder"
  missing=1
fi
if [[ $missing -eq 0 ]]; then
  if ! flatpak info --user "org.gnome.Sdk//${RUNTIME_VERSION}" >/dev/null 2>&1; then
    say "SDK GNOME ${RUNTIME_VERSION} absent : flatpak install --user flathub org.gnome.Sdk//${RUNTIME_VERSION}"
    missing=1
  fi
fi
if [[ $missing -ne 0 && $DRY_RUN -eq 0 ]]; then
  echo "Prérequis manquants : rien n'a été modifié."
  exit 1
fi

# Les roues Python et leurs empreintes doivent être à jour. La version de
# Python est celle du SDK, pas celle de la machine : c'est elle qui décide de
# l'ABI des roues compilées.
SDK_PYTHON="$(flatpak run --command=python3 "org.gnome.Sdk//${RUNTIME_VERSION}" -V 2>/dev/null | sed 's/^Python //' | cut -d. -f1,2)"
if [[ -z "$SDK_PYTHON" ]]; then
  say "impossible de lire la version de Python du SDK GNOME ${RUNTIME_VERSION}"
  exit 1
fi
say "Python du SDK : ${SDK_PYTHON}"
if [[ $DRY_RUN -eq 0 ]]; then
  python3 "$PROJECT_DIR/scripts/flatpak_sources.py" --python "$SDK_PYTHON"
fi

COMMAND=(flatpak-builder --user --install --force-clean --repo="$PROJECT_DIR/flatpak-repo" "$BUILD_DIR" "$MANIFEST")
if [[ $DRY_RUN -eq 1 ]]; then
  say "[simulation] ${COMMAND[*]}"
  say "[simulation] aucune construction, aucune installation"
  exit 0
fi

"${COMMAND[@]}"
echo
say "Installé : flatpak run fr.plume.Plume"
say "Réglages : flatpak run fr.plume.Plume gui"
say "Modele Vosk : placez-le dans ~/.var/app/fr.plume.Plume/data/plume/models/"
