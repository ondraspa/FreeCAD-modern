#!/usr/bin/env bash
# SPDX-License-Identifier: LGPL-2.1-or-later
#
# Prepares a lightweight macOS FreeCAD.app bundle inside a CMake/Pixi build
# directory and launches it through LaunchServices (`open -W -n`), satisfying
# macOS bundle identity requirements (including 3Dconnexion Navigation Framework).

set -euo pipefail

PREPARE_ONLY=0
if [ "${1:-}" = "--prepare-only" ]; then
    PREPARE_ONLY=1
    shift
fi

if [ "$#" -lt 1 ]; then
    echo "Usage: $0 [--prepare-only] <build-dir> [FreeCAD args...]" >&2
    exit 2
fi

BUILD_DIR_ARG="$1"
shift

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd -P)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd -P)"

if [ ! -d "$BUILD_DIR_ARG" ]; then
    echo "Error: Build directory '$BUILD_DIR_ARG' does not exist. Run 'pixi run build' first." >&2
    exit 1
fi

BUILD_DIR="$(cd "$BUILD_DIR_ARG" && pwd -P)"
BIN_PATH="$BUILD_DIR/bin/FreeCAD"

if [ ! -x "$BIN_PATH" ]; then
    echo "Error: FreeCAD executable not found at '$BIN_PATH'. Run 'pixi run build' first." >&2
    exit 1
fi

APP_DIR="$BUILD_DIR/FreeCAD.app"
CONTENTS_DIR="$APP_DIR/Contents"
MACOS_DIR="$CONTENTS_DIR/MacOS"
RESOURCES_DIR="$CONTENTS_DIR/Resources"
APP_BIN="$MACOS_DIR/FreeCAD"
PLIST_PATH="$CONTENTS_DIR/Info.plist"

mkdir -p "$MACOS_DIR" "$RESOURCES_DIR"

NEEDS_SIGN=0

# Copy (do not symlink) the small launcher executable so proc_pidpath() resolves
# inside FreeCAD.app/Contents/MacOS/FreeCAD as required by 3Dconnexion Navlib.
if [ ! -f "$APP_BIN" ] || ! cmp -s "$BIN_PATH" "$APP_BIN"; then
    cp -f "$BIN_PATH" "$APP_BIN"
    chmod +x "$APP_BIN"
    NEEDS_SIGN=1
fi

# Symlink build-tree directories into Contents/ so ApplicationDirectories::findHomePath()
# (which resolves to FreeCAD.app/Contents/) finds lib, Mod, Ext, share, data, doc, and bin.
for subdir in bin data doc Ext lib Mod share; do
    if [ -e "$BUILD_DIR/$subdir" ]; then
        target="../../$subdir"
        link_path="$CONTENTS_DIR/$subdir"
        if [ ! -L "$link_path" ] || [ "$(readlink "$link_path")" != "$target" ]; then
            rm -rf "$link_path"
            ln -s "$target" "$link_path"
        fi
    fi
done

# Copy macOS icons without copying qt.conf (Pixi Qt6 resolves its own plugins directly).
TEMPLATE_RES="$REPO_ROOT/src/MacAppBundle/FreeCAD.app/Contents/Resources"
for icon in freecad.icns freecad-doc.icns freecad-script.icns; do
    if [ -f "$TEMPLATE_RES/$icon" ] && [ ! -f "$RESOURCES_DIR/$icon" ]; then
        cp -f "$TEMPLATE_RES/$icon" "$RESOURCES_DIR/$icon"
    fi
done

# Generate a valid Info.plist with non-empty CFBundleIdentifier so LaunchServices
# registers the bundle identity for 3Dconnexion 3DxWare and macOS integration.
PLIST_TMP="$PLIST_PATH.tmp"
cat > "$PLIST_TMP" <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
	<key>CFBundleDevelopmentRegion</key>
	<string>English</string>
	<key>CFBundleDisplayName</key>
	<string>FreeCAD-modern</string>
	<key>CFBundleDocumentTypes</key>
	<array>
		<dict>
			<key>CFBundleTypeExtensions</key>
			<array>
				<string>FCStd</string>
				<string>FCMat</string>
				<string>FCParam</string>
			</array>
			<key>CFBundleTypeIconFile</key>
			<string>freecad-doc.icns</string>
			<key>CFBundleTypeRole</key>
			<string>Editor</string>
		</dict>
	</array>
	<key>CFBundleExecutable</key>
	<string>FreeCAD</string>
	<key>CFBundleIconFile</key>
	<string>freecad.icns</string>
	<key>CFBundleIdentifier</key>
	<string>org.freecad.FreeCAD</string>
	<key>CFBundleInfoDictionaryVersion</key>
	<string>6.0</string>
	<key>CFBundleName</key>
	<string>FreeCAD</string>
	<key>CFBundlePackageType</key>
	<string>APPL</string>
	<key>CFBundleShortVersionString</key>
	<string>1.1.0</string>
	<key>CFBundleSignature</key>
	<string>????</string>
	<key>CFBundleVersion</key>
	<string>1.1.0</string>
	<key>CSResourcesFileMapped</key>
	<true/>
	<key>NSHighResolutionCapable</key>
	<true/>
	<key>NSPrincipalClass</key>
	<string>NSApplication</string>
</dict>
</plist>
EOF

if [ ! -f "$PLIST_PATH" ] || ! cmp -s "$PLIST_TMP" "$PLIST_PATH"; then
    mv -f "$PLIST_TMP" "$PLIST_PATH"
    NEEDS_SIGN=1
else
    rm -f "$PLIST_TMP"
fi

# Ad-hoc sign the bundle on macOS (preserving library loading entitlements) when updated.
if [ "$NEEDS_SIGN" -eq 1 ] && command -v codesign >/dev/null 2>&1; then
    ENTITLEMENTS="$REPO_ROOT/src/Tools/entitlements.plist"
    if [ -f "$ENTITLEMENTS" ]; then
        codesign --force --sign - --identifier org.freecad.FreeCAD --entitlements "$ENTITLEMENTS" "$APP_DIR" >/dev/null 2>&1 || true
    else
        codesign --force --sign - --identifier org.freecad.FreeCAD "$APP_DIR" >/dev/null 2>&1 || true
    fi
fi

if [ "$PREPARE_ONLY" -eq 1 ]; then
    echo "$APP_DIR"
    exit 0
fi

# Forward active Pixi / user environment variables to the LaunchServices process.
ENV_ARGS=()
for var in PATH HOME CONDA_PREFIX FREECAD_USER_HOME XDG_CONFIG_HOME XDG_DATA_HOME QT_QPA_PLATFORM_PLUGIN_PATH SSL_CERT_FILE REQUESTS_CA_BUNDLE; do
    val="${!var:-}"
    if [ -n "$val" ]; then
        ENV_ARGS+=(--env "$var=$val")
    fi
done

if [ "$#" -gt 0 ]; then
    exec open -W -n ${ENV_ARGS[@]+"${ENV_ARGS[@]}"} "$APP_DIR" --args "$@"
else
    exec open -W -n ${ENV_ARGS[@]+"${ENV_ARGS[@]}"} "$APP_DIR"
fi
