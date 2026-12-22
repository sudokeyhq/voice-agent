#!/usr/bin/env bash
# Render the video cards (title, architecture, end) to 1920x1080 PNGs.
#   docs/video/render.sh
# Needs a Chrome or Chromium; set CHROME to its path if it isn't found.
set -euo pipefail
cd "$(dirname "$0")"
CHROME="${CHROME:-$(command -v google-chrome || command -v chromium || command -v chromium-browser \
  || ls ~/.cache/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell 2>/dev/null | head -1 || true)}"
if [ -z "$CHROME" ]; then
  echo "No Chrome or Chromium found. Set CHROME=/path/to/chrome and run again." >&2
  exit 1
fi
for card in title architecture end; do
  "$CHROME" --headless --disable-gpu --hide-scrollbars --force-device-scale-factor=1 \
    --window-size=1920,1080 --screenshot="$PWD/$card.png" "file://$PWD/$card.html" >/dev/null 2>&1
  echo "wrote docs/video/$card.png"
done
