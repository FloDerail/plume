#!/usr/bin/env bash
# Désinstallation de Plume : retire le raccourci, le lien et l'entrée de menu.
# Les réglages et le modèle vocal sont CONSERVÉS sauf --purge explicite.
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONFIG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/plume"
DATA_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/plume"
STATE_DIR="${XDG_STATE_HOME:-$HOME/.local/state}/plume"
APPLICATIONS_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"

DRY_RUN=0
PURGE=0
for argument in "$@"; do
  case "$argument" in
    --dry-run) DRY_RUN=1 ;;
    --purge) PURGE=1 ;;
    -h|--help) sed -n '2,4p' "$0"; exit 0 ;;
    *) echo "Option inconnue : $argument" >&2; exit 2 ;;
  esac
done

run() {
  if [[ ${DRY_RUN} -eq 1 ]]; then echo "  [simulation] $*"; else echo "  $*"; "$@"; fi
}

echo "Désinstallation de Plume"
run "$PROJECT_DIR/bin/plume" shortcut --remove || true
run rm -f "$HOME/.local/bin/plume" "$APPLICATIONS_DIR/plume.desktop"
if [[ ${PURGE} -eq 1 ]]; then
  echo "Suppression des réglages et du modèle vocal (--purge) :"
  run rm -rf "$CONFIG_DIR" "$DATA_DIR" "$STATE_DIR"
else
  echo "Réglages conservés : $CONFIG_DIR"
  echo "Modèle vocal conservé : $DATA_DIR (relancer avec --purge pour tout retirer)"
fi
