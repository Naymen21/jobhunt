#!/bin/bash
# Builds jobhunt.app: double-click it (or open it from Spotlight, Launchpad or the Dock) to use jobhunt in its own
# window, no Terminal needed. The app is a small launcher that points at THIS folder, so your code, .env and data/
# stay here. If you move this folder, run this script again.
# Usage:  ./scripts/build_mac_app.sh                  build into ~/Applications (shows in Spotlight and Launchpad)
#         ./scripts/build_mac_app.sh --dest <folder>  build somewhere else
#         ./scripts/build_mac_app.sh --remove         delete ~/Applications/jobhunt.app
set -e
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
PY="$ROOT/.venv/bin/python"
DEST="$HOME/Applications"
REMOVE=0
while [ $# -gt 0 ]; do
  case "$1" in
    --dest) DEST="$2"; shift 2 ;;
    --remove) REMOVE=1; shift ;;
    *) echo "Unknown option: $1"; exit 1 ;;
  esac
done
APP="$DEST/jobhunt.app"

if [ "$REMOVE" = "1" ]; then rm -rf "$APP"; echo "Removed $APP"; exit 0; fi
if [ "$(uname)" != "Darwin" ]; then echo "This builds a Mac app; on other systems use run.py."; exit 1; fi
if [ ! -x "$PY" ]; then echo "Run ./setup.command first (no .venv yet)."; exit 1; fi
if ! "$PY" -c "import webview" 2>/dev/null; then
  echo "Installing the app window package (pywebview)..."
  "$PY" -m pip install -q -r requirements.txt
fi

mkdir -p "$DEST"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

# Icon: app/static/app-icon.png (1024px, source in scripts/mac/app-icon.svg) -> AppIcon.icns.
ICONSET="$TMP/AppIcon.iconset"
mkdir -p "$ICONSET"
for s in 16 32 128 256 512; do
  sips -z $s $s app/static/app-icon.png --out "$ICONSET/icon_${s}x${s}.png" >/dev/null
  sips -z $((s * 2)) $((s * 2)) app/static/app-icon.png --out "$ICONSET/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o "$TMP/AppIcon.icns"

# launch.sh starts desktop.py from this folder. The path is written in now; printf %q quotes it safely for bash.
{
  echo '#!/bin/bash'
  printf 'ROOT=%q\n' "$ROOT"
  cat <<'EOF2'
if [ ! -x "$ROOT/.venv/bin/python" ] || [ ! -f "$ROOT/desktop.py" ]; then
  osascript - "$ROOT" <<'AS'
on run argv
  display alert "jobhunt can't find its folder" message "It was built for " & item 1 of argv & ". If you moved or deleted that folder, open Terminal in the new folder and run ./scripts/build_mac_app.sh (after ./setup.command if it's a fresh copy)." as critical
end run
AS
  exit 1
fi
cd "$ROOT"
mkdir -p data
# Apps opened from Finder get a bare PATH; add the usual places so the site can find Claude Code and friends.
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
exec .venv/bin/python desktop.py >> data/app.log 2>&1
EOF2
} > "$TMP/launch.sh"

rm -rf "$APP"
if [ -z "$JOBHUNT_APPLET" ] && xcode-select -p >/dev/null 2>&1; then
  # Best version: a tiny native program (scripts/mac/launcher.c) that hands over to launch.sh in the same process,
  # so macOS treats the running site window as jobhunt.app (name, icon, Dock, Cmd+Tab). Needs Apple's free
  # command line tools; macOS refuses apps whose main program is a plain shell script.
  mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
  cc -O2 -arch arm64 -arch x86_64 -mmacosx-version-min=11.0 -o "$APP/Contents/MacOS/jobhunt" scripts/mac/launcher.c
  cat > "$APP/Contents/Info.plist" <<EOF2
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>jobhunt</string>
  <key>CFBundleDisplayName</key><string>jobhunt</string>
  <key>CFBundleIdentifier</key><string>com.jobhunt.app</string>
  <key>CFBundleExecutable</key><string>jobhunt</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>CFBundleVersion</key><string>1</string>
  <key>LSMinimumSystemVersion</key><string>11.0</string>
  <key>LSApplicationCategoryType</key><string>public.app-category.productivity</string>
  <key>NSHighResolutionCapable</key><true/>
</dict></plist>
EOF2
  cp "$TMP/AppIcon.icns" "$APP/Contents/Resources/AppIcon.icns"
else
  # No command line tools: an AppleScript app (built into macOS) starts launch.sh in the background. Works the
  # same; the window shows in the Dock as its own icon. Run 'xcode-select --install' and build again for the
  # native version.
  echo "(Apple's command line tools aren't installed, so building the AppleScript version of the app.)"
  osacompile -o "$APP" -e 'do shell script "/bin/bash " & quoted form of (POSIX path of (path to me) & "Contents/Resources/launch.sh") & " > /dev/null 2>&1 &"'
  cp "$TMP/AppIcon.icns" "$APP/Contents/Resources/applet.icns"
  rm -f "$APP/Contents/Resources/Assets.car"  # newer osacompile also stores its default icon here
  /usr/libexec/PlistBuddy -c "Set :CFBundleIdentifier com.jobhunt.app" "$APP/Contents/Info.plist" 2>/dev/null \
    || /usr/libexec/PlistBuddy -c "Add :CFBundleIdentifier string com.jobhunt.app" "$APP/Contents/Info.plist"
  /usr/libexec/PlistBuddy -c "Delete :CFBundleIconName" "$APP/Contents/Info.plist" 2>/dev/null || true
fi
cp "$TMP/launch.sh" "$APP/Contents/Resources/launch.sh"
chmod +x "$APP/Contents/Resources/launch.sh"
# A free "ad-hoc" signature (no Apple account): newer macOS won't open an app bundle with no signature at all.
codesign --force --deep -s - "$APP" >/dev/null 2>&1 || echo "(Couldn't sign the app; if macOS won't open it, right-click it > Open.)"
touch "$APP"  # nudge Finder to pick up the icon

echo "Built $APP"
echo "Open it from Spotlight (Cmd+Space, type jobhunt) or Launchpad. To keep it in the Dock: while it's open,"
echo "right-click its Dock icon > Options > Keep in Dock."
