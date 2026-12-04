#!/usr/bin/env bash
# Construit le paquet Debian/Ubuntu/Zorin de Plume : aucune compilation, aucun
# privilège pour construire, `sudo dpkg -i` pour installer.
#
#   bash scripts/build-deb.sh     # => dist/plume_<version>_all.deb
#
# Plume n'a pas de démon : le paquet installe la commande `plume`, son entrée de
# menu et sa documentation. Rien n'est démarré, aucun service n'est créé.
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VERSION="$(PYTHONPATH="${PROJECT_DIR}" python3 -c 'from plume import __version__; print(__version__)')"
NAME="plume"
ARCH="all"
BUILD_DIR="${PROJECT_DIR}/build/${NAME}_${VERSION}_${ARCH}"
DIST_DIR="${PROJECT_DIR}/dist"

echo "Construction de ${NAME} ${VERSION}"
rm -rf "${BUILD_DIR}"
mkdir -p "${BUILD_DIR}/DEBIAN" \
         "${BUILD_DIR}/usr/lib/${NAME}" \
         "${BUILD_DIR}/usr/bin" \
         "${BUILD_DIR}/usr/share/applications" \
         "${BUILD_DIR}/usr/share/doc/${NAME}" \
         "${BUILD_DIR}/usr/share/${NAME}/scripts"

cp -a "${PROJECT_DIR}/plume" "${BUILD_DIR}/usr/lib/${NAME}/"
cp -a "${PROJECT_DIR}/config" "${BUILD_DIR}/usr/lib/${NAME}/"
find "${BUILD_DIR}/usr/lib/${NAME}" -name "__pycache__" -type d -prune -exec rm -rf {} +

cat > "${BUILD_DIR}/usr/bin/${NAME}" <<'WRAPPER'
#!/usr/bin/env bash
set -euo pipefail
export PYTHONPATH="/usr/lib/plume${PYTHONPATH:+:${PYTHONPATH}}"
exec python3 -m plume.cli "$@"
WRAPPER
chmod 0755 "${BUILD_DIR}/usr/bin/${NAME}"

sed "s|@PROJECT_DIR@|/usr/lib/${NAME}|g" "${PROJECT_DIR}/share/plume.desktop" \
    > "${BUILD_DIR}/usr/share/applications/${NAME}.desktop"
cp "${PROJECT_DIR}/scripts/setup-ydotool.sh" "${BUILD_DIR}/usr/share/${NAME}/scripts/"
chmod 0755 "${BUILD_DIR}/usr/share/${NAME}/scripts/setup-ydotool.sh"
cp "${PROJECT_DIR}/README.md" "${BUILD_DIR}/usr/share/doc/${NAME}/README.fr.md"
[[ -f "${PROJECT_DIR}/README.en.md" ]] && cp "${PROJECT_DIR}/README.en.md" "${BUILD_DIR}/usr/share/doc/${NAME}/README.en.md"
cp "${PROJECT_DIR}/LICENSE" "${BUILD_DIR}/usr/share/doc/${NAME}/copyright"

INSTALLED_SIZE="$(du -sk --exclude=DEBIAN "${BUILD_DIR}" | cut -f1)"
cat > "${BUILD_DIR}/DEBIAN/control" <<CONTROL
Package: ${NAME}
Version: ${VERSION}
Section: utils
Priority: optional
Architecture: ${ARCH}
Installed-Size: ${INSTALLED_SIZE}
Depends: python3 (>= 3.10), python3-gi, python3-gi-cairo, gir1.2-gtk-3.0, gir1.2-atspi-2.0, gir1.2-gtk-4.0, gir1.2-adw-1
Recommends: ydotool, speech-dispatcher, python3-vosk
Maintainer: Plume <plume@localhost>
Description: Plume — dictée vocale locale pour Linux
 Transforme la voix en texte dans n'importe quelle fenêtre et prononce la phrase
 écrite. La transcription est locale (Vosk), l'écriture passe par l'accessibilité
 puis par de vraies frappes clavier, et les mots de ponctuation prononcés
 deviennent des signes.
 .
 Aucun service permanent, aucune donnée envoyée sur Internet.
CONTROL

cat > "${BUILD_DIR}/DEBIAN/postinst" <<'POSTINST'
#!/bin/sh
set -e
cat <<'TXT'
Plume est installé. Pour l'utiliser (aucun privilège root) :
    plume state        # micro, moteur, écriture, voix, raccourci
    plume shortcut --auto
    plume dictate
TXT
exit 0
POSTINST
chmod 0755 "${BUILD_DIR}/DEBIAN/postinst"

mkdir -p "${DIST_DIR}"
if command -v dpkg-deb >/dev/null 2>&1; then
    dpkg-deb --build --root-owner-group "${BUILD_DIR}" "${DIST_DIR}/${NAME}_${VERSION}_${ARCH}.deb" >/dev/null
    echo "Paquet prêt : ${DIST_DIR}/${NAME}_${VERSION}_${ARCH}.deb"
    echo "Installation : sudo dpkg -i ${DIST_DIR}/${NAME}_${VERSION}_${ARCH}.deb"
else
    echo "dpkg-deb absent : arborescence préparée dans ${BUILD_DIR}" >&2
    exit 1
fi
