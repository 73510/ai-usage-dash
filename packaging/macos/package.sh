#!/usr/bin/env bash
# Wrap dist/AI Usage Dash.app into a drag-to-Applications disk image.
set -euo pipefail

label="${1:?usage: package.sh <label> <arch>}"
arch="${2:?usage: package.sh <label> <arch>}"
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
app="$root/dist/AI Usage Dash.app"
stage="$root/dist/dmg"
dmg="$root/dist/AIUsageDash-$label-macos-$arch.dmg"

[[ -d "$app" ]] || { echo "Build the app first: python -m PyInstaller --noconfirm AIUsageDash.spec" >&2; exit 1; }
rm -rf "$stage" "$dmg"
mkdir -p "$stage"
ditto "$app" "$stage/AI Usage Dash.app"   # keeps the bundle's symlinks and signature
ln -s /Applications "$stage/Applications"

# hdiutil intermittently reports "Resource busy" on CI machines; retry before failing.
for attempt in 1 2 3; do
  hdiutil create -volname "AI Usage Dash" -srcfolder "$stage" -ov -format UDZO "$dmg" && break
  [[ $attempt == 3 ]] && exit 1
  sleep 5
done
echo "$dmg"
