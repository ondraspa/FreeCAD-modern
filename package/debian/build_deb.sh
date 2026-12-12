#!/usr/bin/env bash
# SPDX-License-Identifier: LGPL-2.1-or-later
#
# Builds a self-contained Debian (.deb) package of FreeCAD-modern for Ubuntu
# (22.04 / 24.04+) and Linux Mint (21 / 22+). Installs under /opt/freecad-modern
# so it coexists cleanly with upstream FreeCAD without file conflicts.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd -P)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd -P)"

BUILD_DIR="$REPO_ROOT/build/relWithDebInfo"
PIXI_ENV="$REPO_ROOT/.pixi/envs/default"
OUTPUT_DIR="$REPO_ROOT/dist"
PKG_VERSION=""
SKIP_SMOKE=0

usage() {
    cat <<EOF
Usage: $0 [options]
  --build-dir <dir>    CMake build directory (default: build/relWithDebInfo)
  --output-dir <dir>   Directory for output .deb package (default: dist)
  --version <ver>      Override Debian package version
  --skip-smoke         Skip post-pack extraction smoke tests
EOF
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --build-dir)
            BUILD_DIR="$2"
            shift 2
            ;;
        --output-dir)
            OUTPUT_DIR="$2"
            shift 2
            ;;
        --version)
            PKG_VERSION="$2"
            shift 2
            ;;
        --skip-smoke)
            SKIP_SMOKE=1
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            echo "Unknown option: $1" >&2
            usage >&2
            exit 2
            ;;
    esac
done

BUILD_DIR="$(cd "$BUILD_DIR" && pwd -P)"

if [ ! -x "$BUILD_DIR/bin/FreeCAD" ]; then
    echo "Error: '$BUILD_DIR/bin/FreeCAD' not found. Run 'pixi run build' first." >&2
    exit 1
fi
if [ ! -d "$PIXI_ENV" ]; then
    echo "Error: Pixi environment '$PIXI_ENV' not found." >&2
    exit 1
fi
if ! command -v dpkg-deb >/dev/null 2>&1; then
    echo "Error: 'dpkg-deb' is required to build a .deb package." >&2
    exit 1
fi

# Resolve patchelf (prefer system patchelf, otherwise resolve cached pixi exec binary)
PATCHELF_BIN="$(command -v patchelf || true)"
if [ -z "$PATCHELF_BIN" ]; then
    echo "==> Resolving patchelf via pixi exec..."
    PATCHELF_BIN="$(pixi exec --spec patchelf -- sh -c 'command -v patchelf')"
fi
if [ -z "$PATCHELF_BIN" ] || [ ! -x "$PATCHELF_BIN" ]; then
    echo "Error: patchelf could not be found." >&2
    exit 1
fi
echo "==> Using patchelf: $PATCHELF_BIN ($("$PATCHELF_BIN" --version))"

ARCH="$(dpkg --print-architecture)"

# Derive valid Debian version from Version.h + git short SHA unless overridden
if [ -z "$PKG_VERSION" ]; then
    VER_H="$BUILD_DIR/src/Build/Version.h"
    MAJOR="27"
    MINOR="1"
    POINT="0"
    if [ -f "$VER_H" ]; then
        MAJOR="$(awk -F'"' '/#define FCVersionMajor/ {print $2}' "$VER_H")"
        MINOR="$(awk -F'"' '/#define FCVersionMinor/ {print $2}' "$VER_H")"
        POINT="$(awk -F'"' '/#define FCVersionPoint/ {print $2}' "$VER_H")"
    fi
    GIT_SHA="$(git -C "$REPO_ROOT" rev-parse --short HEAD 2>/dev/null || echo "local")"
    PKG_VERSION="${MAJOR}.${MINOR}.${POINT}~modern+git${GIT_SHA}"
fi

PKG_NAME="freecad-modern"
DEB_FILE="${OUTPUT_DIR}/${PKG_NAME}_${PKG_VERSION}_${ARCH}.deb"
WORK_DIR="$(mktemp -d /tmp/freecad-modern-deb.XXXXXX)"
STAGE="${WORK_DIR}/pkg"
APP_ROOT="${STAGE}/opt/freecad-modern"

cleanup() {
    rm -rf "$WORK_DIR"
}
trap cleanup EXIT

echo "==> Packaging ${PKG_NAME} ${PKG_VERSION} (${ARCH})"
echo "    Build dir : ${BUILD_DIR}"
echo "    Output    : ${DEB_FILE}"

mkdir -p "$APP_ROOT" "$OUTPUT_DIR"

# 1. Copy Pixi runtime environment into /opt/freecad-modern and prune build-only bloat
echo "==> Staging Pixi runtime into /opt/freecad-modern..."
cp -a "$PIXI_ENV"/* "$APP_ROOT/"

echo "==> Pruning compiler toolchains, headers, static libs, and dev artifacts..."
rm -rf "$APP_ROOT/include"
find "$APP_ROOT" -name "*.a" -type f -delete

mv "$APP_ROOT/bin" "$APP_ROOT/bin_tmp"
mkdir -p "$APP_ROOT/bin"
for tool in ccx python python3 python3.13 pip pyside6-rcc gmsh dot unflatten; do
    if [ -e "$APP_ROOT/bin_tmp/$tool" ]; then
        cp -a "$APP_ROOT/bin_tmp/$tool" "$APP_ROOT/bin/"
    fi
done
rm -rf "$APP_ROOT/bin_tmp"

if [ -f "$APP_ROOT/bin/pip" ]; then
    sed -i '1s|.*|#!/usr/bin/env python3|' "$APP_ROOT/bin/pip"
fi

rm -rf \
    "$APP_ROOT/__clobbers__" \
    "$APP_ROOT/build" \
    "$APP_ROOT/conda" \
    "$APP_ROOT/condabin" \
    "$APP_ROOT/conda-meta" \
    "$APP_ROOT/doc" \
    "$APP_ROOT/etc/conda" \
    "$APP_ROOT/home" \
    "$APP_ROOT/lib/clang" \
    "$APP_ROOT/lib/cmake" \
    "$APP_ROOT/lib/dri" \
    "$APP_ROOT/lib/gcc" \
    "$APP_ROOT/lib/pkgconfig" \
    "$APP_ROOT/lib/libarcher.so.bak" \
    "$APP_ROOT/lib/libasan."* \
    "$APP_ROOT/lib/libhwasan."* \
    "$APP_ROOT/lib/libgmock"* \
    "$APP_ROOT/lib/libgtest"* \
    "$APP_ROOT/lib/liblsan."* \
    "$APP_ROOT/lib/libtsan."* \
    "$APP_ROOT/lib/libubsan."* \
    "$APP_ROOT/lib/libnode.so."* \
    "$APP_ROOT/lib/libclang-cpp.so."* \
    "$APP_ROOT/lib/libclang.so."* \
    "$APP_ROOT/lib/libLLVM-"*.so \
    "$APP_ROOT/lib/libLLVM.so."* \
    "$APP_ROOT/lib/libdrm"*.so* \
    "$APP_ROOT/lib/node_modules" \
    "$APP_ROOT/lib/objects-Release" \
    "$APP_ROOT/lib/perl5" \
    "$APP_ROOT/lib/python"*/site-packages/_pytest \
    "$APP_ROOT/lib/python"*/site-packages/conda \
    "$APP_ROOT/lib/python"*/site-packages/debugpy \
    "$APP_ROOT/lib/python"*/site-packages/distlib \
    "$APP_ROOT/lib/python"*/site-packages/libmambapy \
    "$APP_ROOT/lib/python"*/site-packages/mypy* \
    "$APP_ROOT/lib/python"*/site-packages/pandas/tests \
    "$APP_ROOT/lib/python"*/site-packages/pre_commit \
    "$APP_ROOT/lib/python"*/site-packages/pyright* \
    "$APP_ROOT/lib/python"*/site-packages/pytest* \
    "$APP_ROOT/lib/python"*/site-packages/qtpy/tests \
    "$APP_ROOT/lib/python"*/site-packages/rattler \
    "$APP_ROOT/lib/python"*/site-packages/ruff* \
    "$APP_ROOT/lib/python"*/site-packages/tests \
    "$APP_ROOT/lib/python"*/site-packages/tornado \
    "$APP_ROOT/lib/python"*/site-packages/virtualenv \
    "$APP_ROOT/lib/qt6/bin" \
    "$APP_ROOT/lib/qt6/mkspecs" \
    "$APP_ROOT/lib/qt6/metatypes" \
    "$APP_ROOT/lib/qt6/modules" \
    "$APP_ROOT/lib/qt6/sbom" \
    "$APP_ROOT/lib/qt6/moc" \
    "$APP_ROOT/lib/qt6/uic" \
    "$APP_ROOT/lib/qt6/rcc" \
    "$APP_ROOT/lib/qt6/qhelpgenerator" \
    "$APP_ROOT/lib/qt6/qlalr" \
    "$APP_ROOT/lib/qt6/syncqt" \
    "$APP_ROOT/lib/qt6/tracegen" \
    "$APP_ROOT/lib/qt6/tracepointgen" \
    "$APP_ROOT/lib/qt6/cmake_automoc_parser" \
    "$APP_ROOT/lib/qt6/qtwaylandscanner" \
    "$APP_ROOT/lib/qt6/qvkgen" \
    "$APP_ROOT/lib/qt6/qtattributionsscanner" \
    "$APP_ROOT/lib/qt6/qml"* \
    "$APP_ROOT/libexec/gcc" \
    "$APP_ROOT/libexec/git-core" \
    "$APP_ROOT/man" \
    "$APP_ROOT/share/cmake" \
    "$APP_ROOT/share/cmake-"* \
    "$APP_ROOT/share/doc" \
    "$APP_ROOT/share/emacs" \
    "$APP_ROOT/share/git-core" \
    "$APP_ROOT/share/git-gui" \
    "$APP_ROOT/share/gitk" \
    "$APP_ROOT/share/gitweb" \
    "$APP_ROOT/share/gtk-doc" \
    "$APP_ROOT/share/info" \
    "$APP_ROOT/share/man" \
    "$APP_ROOT/share/swig" \
    "$APP_ROOT/share/vim" \
    "$APP_ROOT/shell" \
    "$APP_ROOT/shiboken6_generator" \
    "$APP_ROOT/aarch64-conda-linux-gnu" \
    "$APP_ROOT/x86_64-conda-linux-gnu"

find "$APP_ROOT" -name "*.h" -type f -delete
find "$APP_ROOT" -name "*.cmake" -type f -delete

# 2. Install freshly built FreeCAD-modern artifacts on top (stripped cleanly)
echo "==> Installing FreeCAD-modern from ${BUILD_DIR}..."
pixi run cmake --install "$BUILD_DIR" --prefix "$APP_ROOT" --strip >/dev/null

# Prune any headers, CMake configs, pkg-config files, or static libs installed by subprojects
rm -rf "$APP_ROOT/include" "$APP_ROOT/lib/cmake" "$APP_ROOT/lib/pkgconfig"
find "$APP_ROOT" -type f \( -name "*.a" -o -name "*.h" -o -name "*.cmake" \) -delete

# Ensure any remaining FreeCAD ELF artifacts in bin/, lib/, and Mod/ are stripped
if command -v strip >/dev/null 2>&1; then
    find "$APP_ROOT/bin" "$APP_ROOT/lib" "$APP_ROOT/Mod" -maxdepth 3 -type f \( -name "*.so*" -o -executable \) 2>/dev/null | \
        while IFS= read -r f; do
            if [ ! -L "$f" ] && head -c 4 "$f" 2>/dev/null | grep -q $'\x7fELF'; then
                strip --strip-unneeded "$f" 2>/dev/null || true
            fi
        done
fi

# Remove Python bytecode caches after install
find "$APP_ROOT" -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
find "$APP_ROOT" -name "*.pyc" -type f -delete 2>/dev/null || true

# 3. Write relocatable Qt 6 qt.conf so Qt plugins resolve inside /opt/freecad-modern
cat > "$APP_ROOT/bin/qt.conf" <<'EOF'
[Paths]
Prefix = ..
Plugins = lib/qt6/plugins
Imports = lib/qt6/qml
Qml2Imports = lib/qt6/qml
Translations = share/qt6/translations
EOF

# 4. Relocate all ELF RUNPATHs to clean $ORIGIN-relative paths (zero build-machine paths)
echo "==> Relocating ELF RUNPATHs with patchelf..."
python3 - "$APP_ROOT" "$REPO_ROOT" "$PATCHELF_BIN" <<'PYEOF'
import os
import subprocess
import sys

app_root = os.path.abspath(sys.argv[1])
repo_root = os.path.abspath(sys.argv[2])
patchelf = sys.argv[3]
lib_dir = os.path.join(app_root, "lib")

patched = 0
checked = 0
leaked = []

for dirpath, _, filenames in os.walk(app_root):
    for name in filenames:
        fpath = os.path.join(dirpath, name)
        if os.path.islink(fpath) or not os.path.isfile(fpath):
            continue
        try:
            with open(fpath, "rb") as fh:
                if fh.read(4) != b"\x7fELF":
                    continue
        except OSError:
            continue

        checked += 1
        res = subprocess.run(
            [patchelf, "--print-rpath", fpath],
            capture_output=True,
            text=True,
        )
        if res.returncode != 0:
            continue

        old_rpath = res.stdout.strip()
        rel_to_lib = os.path.relpath(lib_dir, dirpath)
        origin_lib = "$ORIGIN" if rel_to_lib == "." else f"$ORIGIN/{rel_to_lib}"

        parts = [p for p in old_rpath.split(":") if p]
        new_parts = []
        changed = False

        for p in parts:
            if p.startswith(repo_root) or p.startswith("/home/") or ".pixi/envs/" in p:
                changed = True
                if origin_lib not in new_parts:
                    new_parts.append(origin_lib)
                if "$ORIGIN" not in new_parts and dirpath != os.path.join(app_root, "bin"):
                    new_parts.append("$ORIGIN")
            else:
                if p not in new_parts:
                    new_parts.append(p)

        # Ensure FreeCAD binaries, lib/, and Mod/ shared objects always include $ORIGIN-relative lib
        if (
            dirpath == os.path.join(app_root, "bin")
            or dirpath == lib_dir
            or dirpath.startswith(os.path.join(app_root, "Mod"))
        ):
            if origin_lib not in new_parts:
                new_parts.insert(0, origin_lib)
                changed = True

        new_rpath = ":".join(new_parts)
        if changed or new_rpath != old_rpath:
            # Make writable temporarily if needed
            mode = os.stat(fpath).st_mode
            if not (mode & 0o200):
                os.chmod(fpath, mode | 0o200)
            upd = subprocess.run(
                [patchelf, "--set-rpath", new_rpath, fpath],
                capture_output=True,
                text=True,
            )
            if upd.returncode == 0:
                patched += 1

        verify = subprocess.run(
            [patchelf, "--print-rpath", fpath],
            capture_output=True,
            text=True,
        ).stdout.strip()
        if repo_root in verify or "/home/" in verify:
            leaked.append((fpath, verify))

print(f"    ELF files checked: {checked}, RUNPATHs relocated: {patched}")
if leaked:
    for f, rp in leaked[:10]:
        print(f"ERROR: Build-host path leaked in RUNPATH of {f}: {rp}", file=sys.stderr)
    sys.exit(1)
PYEOF

# Configure Graphviz plugin cache inside the relocated bundle
if [ -x "$APP_ROOT/bin/dot" ]; then
    LD_LIBRARY_PATH="$APP_ROOT/lib" "$APP_ROOT/bin/dot" -c 2>/dev/null || true
fi

# 5. Install standalone launchers under /opt/freecad-modern and symlinks in /usr/bin
cat > "$APP_ROOT/freecad-modern-launcher" <<'EOF'
#!/usr/bin/env bash
set -eu

HERE="$(dirname "$(readlink -f "$0")")"
export PREFIX="${HERE}"
export PATH="${HERE}/bin:${PATH:-/usr/bin:/bin}"

export PYTHONHOME="${HERE}"
export PATH_TO_FREECAD_LIBDIR="${HERE}/lib"
export FONTCONFIG_FILE="${FONTCONFIG_FILE:-/etc/fonts/fonts.conf}"
export FONTCONFIG_PATH="${FONTCONFIG_PATH:-/etc/fonts}"

# Default to XCB for Coin3D/OpenGL reliability across Ubuntu/Mint X11 & Wayland sessions
# (override with FREECAD_QT_QPA_PLATFORM=wayland if desired).
export QT_QPA_PLATFORM="${FREECAD_QT_QPA_PLATFORM:-xcb}"
export QT_QPA_PLATFORMTHEME="${QT_QPA_PLATFORMTHEME:-xdgdesktopportal}"
export XKB_CONFIG_EXTRA_PATH="${XKB_CONFIG_EXTRA_PATH:-${HERE}/share/xkeyboard-config-2}"
export XCURSOR_PATH="${XCURSOR_PATH:-${HOME}/.local/share/icons:${HOME}/.icons:/usr/share/icons:/usr/share/pixmaps:${HERE}/share/icons:${HERE}/share/pixmaps}"

if [ -f "${HERE}/ssl/cacert.pem" ]; then
    export SSL_CERT_FILE="${SSL_CERT_FILE:-${HERE}/ssl/cacert.pem}"
    export GIT_SSL_CAINFO="${GIT_SSL_CAINFO:-${HERE}/ssl/cacert.pem}"
fi

exec "${HERE}/bin/FreeCAD" "$@"
EOF
chmod 0755 "$APP_ROOT/freecad-modern-launcher"

cat > "$APP_ROOT/freecad-modern-cmd-launcher" <<'EOF'
#!/usr/bin/env bash
set -eu

HERE="$(dirname "$(readlink -f "$0")")"
export PATH="${HERE}/bin:${PATH:-/usr/bin:/bin}"
export PYTHONHOME="${HERE}"
export PATH_TO_FREECAD_LIBDIR="${HERE}/lib"
if [ -f "${HERE}/ssl/cacert.pem" ]; then
    export SSL_CERT_FILE="${SSL_CERT_FILE:-${HERE}/ssl/cacert.pem}"
    export GIT_SSL_CAINFO="${GIT_SSL_CAINFO:-${HERE}/ssl/cacert.pem}"
fi

exec "${HERE}/bin/FreeCADCmd" "$@"
EOF
chmod 0755 "$APP_ROOT/freecad-modern-cmd-launcher"

mkdir -p \
    "$STAGE/usr/bin" \
    "$STAGE/usr/share/applications" \
    "$STAGE/usr/share/icons/hicolor/scalable/apps" \
    "$STAGE/usr/share/mime/packages" \
    "$STAGE/usr/share/metainfo" \
    "$STAGE/DEBIAN"

ln -s "/opt/freecad-modern/freecad-modern-launcher" "$STAGE/usr/bin/freecad-modern"
ln -s "/opt/freecad-modern/freecad-modern-cmd-launcher" "$STAGE/usr/bin/freecad-modern-cmd"

# 6. Desktop entry, icons, MIME type, and AppStream metadata (non-conflicting with upstream freecad)
cp -f "$REPO_ROOT/src/Gui/Icons/freecad.svg" \
    "$STAGE/usr/share/icons/hicolor/scalable/apps/freecad-modern.svg"
for sz in 16 32 48 64; do
    if [ -f "$REPO_ROOT/src/Gui/Icons/freecad-icon-${sz}.png" ]; then
        mkdir -p "$STAGE/usr/share/icons/hicolor/${sz}x${sz}/apps"
        cp -f "$REPO_ROOT/src/Gui/Icons/freecad-icon-${sz}.png" \
            "$STAGE/usr/share/icons/hicolor/${sz}x${sz}/apps/freecad-modern.png"
    fi
done

cat > "$STAGE/usr/share/applications/org.freecad.FreeCADModern.desktop" <<'EOF'
[Desktop Entry]
Name=FreeCAD-modern
GenericName=Parametric 3D CAD Modeler
Comment=Modern UX parametric 3D CAD modeler compatible with FreeCAD .FCStd files
Exec=/usr/bin/freecad-modern --single-instance %F
Terminal=false
Type=Application
Icon=freecad-modern
Categories=Graphics;Science;Education;Engineering;
Keywords=CAD;3D;modeling;engineering;parametric;sketch;assembly;
StartupNotify=true
StartupWMClass=FreeCAD
MimeType=application/x-extension-fcstd;model/obj;image/vnd.dwg;image/vnd.dxf;model/vnd.collada+xml;application/iges;model/iges;model/step;model/step+zip;model/stl;application/vnd.shp;model/vrml;
EOF

cp -f "$REPO_ROOT/src/XDGData/org.freecad.FreeCAD.xml" \
    "$STAGE/usr/share/mime/packages/freecad-modern.xml"

cat > "$STAGE/usr/share/metainfo/org.freecad.FreeCADModern.metainfo.xml" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<component type="desktop-application">
  <id>org.freecad.FreeCADModern</id>
  <name>FreeCAD-modern</name>
  <summary>Modern UX parametric 3D CAD modeler</summary>
  <metadata_license>CC0-1.0</metadata_license>
  <project_license>LGPL-2.1-or-later</project_license>
  <description>
    <p>FreeCAD-modern is a usability-focused fork of FreeCAD featuring a compact desktop Command Ribbon, viewport overlays, sticky magnetic sketching with shaded closed contours, direct 3D editing handles, smart assembly mates and replication, inline variables drawer, dynamic tree dependency arrows, and 100% .FCStd file compatibility.</p>
  </description>
  <launchable type="desktop-id">org.freecad.FreeCADModern.desktop</launchable>
  <url type="homepage">https://github.com/ondraspa/FreeCAD-modern</url>
</component>
EOF

# 7. Debian control & maintainer scripts
INSTALLED_KB="$(du -sk "$STAGE" | awk '{print $1}')"

cat > "$STAGE/DEBIAN/control" <<EOF
Package: ${PKG_NAME}
Version: ${PKG_VERSION}
Section: science
Priority: optional
Architecture: ${ARCH}
Installed-Size: ${INSTALLED_KB}
Maintainer: FreeCAD-modern Contributors <https://github.com/ondraspa/FreeCAD-modern>
Homepage: https://github.com/ondraspa/FreeCAD-modern
Depends: libc6 (>= 2.35), libgl1, libegl1, libdrm2, libx11-6, libxcb1, libxkbcommon0, libfontconfig1, libdbus-1-3, desktop-file-utils, shared-mime-info
Recommends: xdg-desktop-portal, openfoam
Description: Modern UX fork of FreeCAD parametric 3D CAD modeler
 FreeCAD-modern layers compact desktop CAD ergonomics on top of FreeCAD's
 parametric modeling kernel while maintaining 100% compatibility with
 upstream .FCStd documents. Installs self-contained under /opt/freecad-modern
 so it can coexist alongside upstream FreeCAD on Ubuntu and Linux Mint.
EOF

cat > "$STAGE/DEBIAN/postinst" <<'EOF'
#!/bin/sh
set -e
if [ "$1" = "configure" ]; then
    if command -v update-desktop-database >/dev/null 2>&1; then
        update-desktop-database -q /usr/share/applications || true
    fi
    if command -v update-mime-database >/dev/null 2>&1; then
        update-mime-database /usr/share/mime >/dev/null 2>&1 || true
    fi
    if command -v gtk-update-icon-cache >/dev/null 2>&1; then
        gtk-update-icon-cache -q -t -f /usr/share/icons/hicolor || true
    fi
fi
exit 0
EOF
chmod 0755 "$STAGE/DEBIAN/postinst"

cat > "$STAGE/DEBIAN/postrm" <<'EOF'
#!/bin/sh
set -e
if [ "$1" = "remove" ] || [ "$1" = "purge" ]; then
    if command -v update-desktop-database >/dev/null 2>&1; then
        update-desktop-database -q /usr/share/applications || true
    fi
    if command -v update-mime-database >/dev/null 2>&1; then
        update-mime-database /usr/share/mime >/dev/null 2>&1 || true
    fi
    if command -v gtk-update-icon-cache >/dev/null 2>&1; then
        gtk-update-icon-cache -q -t -f /usr/share/icons/hicolor || true
    fi
fi
exit 0
EOF
chmod 0755 "$STAGE/DEBIAN/postrm"

# 8. Build .deb package (zstd compression supported natively by Ubuntu 22.04/24.04 & Mint 21/22+)
echo "==> Building ${DEB_FILE} (zstd level 9)..."
dpkg-deb --root-owner-group -Zzstd -z9 --build "$STAGE" "$DEB_FILE"

echo "==> Package built successfully:"
ls -lh "$DEB_FILE"
dpkg-deb --info "$DEB_FILE"

# 9. Standalone relocated extraction smoke test (stripped env -i, zero Pixi/repo env vars)
if [ "$SKIP_SMOKE" -eq 0 ]; then
    echo "==> Running standalone relocated smoke test from extracted .deb..."
    EXTRACT_DIR="${WORK_DIR}/extracted"
    SMOKE_HOME="${WORK_DIR}/smoke_home"
    mkdir -p "$EXTRACT_DIR" "$SMOKE_HOME"
    dpkg-deb -x "$DEB_FILE" "$EXTRACT_DIR"

    env -i HOME="$SMOKE_HOME" PATH="/usr/bin:/bin" \
        "$EXTRACT_DIR/opt/freecad-modern/freecad-modern-cmd-launcher" --version

    env -i HOME="$SMOKE_HOME" PATH="/usr/bin:/bin" \
        "$EXTRACT_DIR/opt/freecad-modern/freecad-modern-cmd-launcher" -c \
        "import FreeCAD, Part, Sketcher, PartDesign, pivy; from pivy import coin; from PySide6 import QtCore; print('DEB_SMOKE_OK', FreeCAD.Version()[:3], coin.SoDB.getVersion(), QtCore.__version__)"

    echo "==> Standalone .deb smoke test PASSED!"
fi

echo ""
echo "Install on Ubuntu 22.04/24.04+ or Linux Mint 21/22+:"
echo "  sudo apt install ./$(basename "$DEB_FILE")"
echo "Then launch from your app menu ('FreeCAD-modern') or run: freecad-modern"
