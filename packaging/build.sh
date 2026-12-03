#!/bin/bash
# Construit les paquets de Denon Control dans dist/ :
#   denon-control_<version>_amd64.deb, denon-control_<version>_arm64.deb,
#   DenonControl-<version>-windows-x64.zip (Python embarqué, rien à installer).
# Usage : packaging/build.sh   (version lue dans server/version.py)
set -euo pipefail
cd "$(dirname "$0")/.."
VERSION=$(python3 -c 'import sys; sys.path.insert(0, "server"); from version import VERSION; print(VERSION)')
PY_WIN=${PY_WIN:-3.12.8}
BUILD=build; DIST=dist
rm -rf "$BUILD" "$DIST"; mkdir -p "$BUILD" "$DIST"

copy_app() {   # $1 : dossier cible (reçoit server/ et web/)
    mkdir -p "$1/server" "$1/web"
    cp server/*.py "$1/server/"
    cp web/* "$1/web/"
    chmod -R u=rwX,go=rX "$1"
}

# ---------------------------------------------------------------- .deb
for ARCH in amd64 arm64; do
    R="$BUILD/deb-$ARCH"
    copy_app "$R/opt/denon-control"
    install -Dm644 packaging/debian/denon-control.service "$R/lib/systemd/system/denon-control.service"
    install -Dm644 packaging/debian/default "$R/etc/default/denon-control"
    install -Dm644 README.md "$R/usr/share/doc/denon-control/README.md"
    chmod 755 "$R" "$R"/opt "$R"/etc "$R"/lib "$R"/usr
    mkdir -p "$R/DEBIAN"
    for f in postinst prerm postrm; do install -m755 "packaging/debian/$f" "$R/DEBIAN/$f"; done
    echo "/etc/default/denon-control" > "$R/DEBIAN/conffiles"
    SIZE=$(du -sk --exclude=DEBIAN "$R" | cut -f1)
    cat > "$R/DEBIAN/control" <<CTRL
Package: denon-control
Version: $VERSION
Architecture: $ARCH
Maintainer: DABodr <46652797+DABodr@users.noreply.github.com>
Depends: python3 (>= 3.9)
Installed-Size: $SIZE
Section: sound
Priority: optional
Homepage: https://github.com/DABodr/Denon-Control-App
Description: télécommande web du tuner DAB/FM des amplis Denon
 Serveur léger (Python, sans dépendance) qui pilote le tuner d'un ampli Denon
 ou Marantz par le réseau et sert une page de contrôle pour iPhone, Android et
 PC : stations DAB et FM, présélections, favoris, volume, catalogue des services.
 Page sur le port 8095, service systemd denon-control.
CTRL
    dpkg-deb --root-owner-group -Zxz --build "$R" "$DIST/denon-control_${VERSION}_${ARCH}.deb" >/dev/null
done

# ---------------------------------------------------------------- Windows
W="$BUILD/win/DenonControl"
copy_app "$W/app"
mkdir -p "$BUILD/cache" "$W/python"
EMBED="$BUILD/cache/python-$PY_WIN-embed-amd64.zip"
[ -f "$EMBED" ] || curl -fsSL -o "$EMBED" "https://www.python.org/ftp/python/$PY_WIN/python-$PY_WIN-embed-amd64.zip"
python3 - "$EMBED" "$W/python" <<'PY'
import sys, zipfile; zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])
PY
PTH=$(ls "$W"/python/python3*._pth)
printf '\r\n..\\app\\server\r\n' >> "$PTH"         # l'interpréteur embarqué ne lit que ce fichier pour sys.path
printf '@echo off\r\ntitle Denon Control %s\r\ncd /d "%%~dp0"\r\necho Denon Control %s : fermez cette fenetre pour arreter.\r\necho.\r\npython\\python.exe app\\server\\app.py --open %%*\r\npause\r\n' "$VERSION" "$VERSION" > "$W/Denon Control.bat"
sed 's/$/\r/' packaging/windows/LISEZMOI.txt > "$W/LISEZMOI.txt"
(cd "$BUILD/win" && python3 -m zipfile -c "../../$DIST/DenonControl-$VERSION-windows-x64.zip" DenonControl)

(cd "$DIST" && sha256sum * > SHA256SUMS.txt)
ls -la "$DIST"
