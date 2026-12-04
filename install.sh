#!/usr/bin/env bash
# Installation de Plume dans le répertoire personnel. Aucun privilège root.
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONFIG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/plume"
DATA_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/plume"
STATE_DIR="${XDG_STATE_HOME:-$HOME/.local/state}/plume"
BIN_DIR="$HOME/.local/bin"
APPLICATIONS_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"

DRY_RUN=0
NO_SHORTCUT=0
for argument in "$@"; do
  case "$argument" in
    --dry-run) DRY_RUN=1 ;;
    --no-shortcut) NO_SHORTCUT=1 ;;
    -h|--help) sed -n '2,8p' "$0"; exit 0 ;;
    *) echo "Option inconnue : $argument" >&2; exit 2 ;;
  esac
done

run() {
  if [[ ${DRY_RUN} -eq 1 ]]; then echo "  [simulation] $*"; else echo "  $*"; "$@"; fi
}

echo "Plume — installation utilisateur"
echo "  projet : $PROJECT_DIR"
[[ ${DRY_RUN} -eq 1 ]] && echo "  (simulation : rien n'est modifié)"

run mkdir -p "$CONFIG_DIR" "$DATA_DIR" "$STATE_DIR" "$BIN_DIR" "$APPLICATIONS_DIR"
[[ -f "$CONFIG_DIR/config.toml" ]] || run cp "$PROJECT_DIR/config/default.toml" "$CONFIG_DIR/config.toml"
run chmod +x "$PROJECT_DIR/bin/plume"
run ln -sfn "$PROJECT_DIR/bin/plume" "$BIN_DIR/plume"
if [[ ${DRY_RUN} -eq 1 ]]; then
  echo "  [simulation] écriture de $APPLICATIONS_DIR/plume.desktop"
else
  sed "s|@PROJECT_DIR@|$PROJECT_DIR|g" "$PROJECT_DIR/share/plume.desktop" > "$APPLICATIONS_DIR/plume.desktop"
  echo "  $APPLICATIONS_DIR/plume.desktop"
fi

if [[ ${NO_SHORTCUT} -eq 0 ]]; then
  echo "Raccourci clavier :"
  run "$PROJECT_DIR/bin/plume" shortcut --auto
fi

echo
echo "Terminé. Vérifications :"
echo "  plume state          # ce qui est prêt, ce qui manque"
echo "  plume voice-test     # entendre la voix"
echo "  plume dictate        # dicter"
