#!/usr/bin/env bash
# ramseyer installer for macOS and Linux (M12; see INSTALL.md). Run from the ramseyer folder:
#
#   bash scripts/install.sh                  # install, download the Code, make the app icon
#   bash scripts/install.sh --weekly-update  # also keep the Code current every week
#
# It installs uv (a Python installer) if missing, then Python 3.11 and ramseyer into .venv inside this folder,
# downloads and indexes the U.S. Code (about 3 minutes and 2 GB of disk), and puts a ramseyer icon on the Desktop.
# Nothing outside this folder changes except the uv install, the icon, and (if asked) the weekly update.
# Safe to run again: each step is skipped when already done.
set -euo pipefail

SYNC=1 LAUNCHER=1 WEEKLY=0
for arg in "$@"; do
  case "$arg" in
    --no-sync) SYNC=0 ;;              # skip downloading the Code (the M12 gate reuses an index)
    --no-launcher) LAUNCHER=0 ;;
    --weekly-update) WEEKLY=1 ;;
    -h|--help) sed -n 2,10p "$0"; exit 0 ;;
    *) echo "unknown option: $arg" >&2; exit 2 ;;
  esac
done

cd "$(dirname "$0")/.."
HERE="$(pwd)"
step() { printf '\n==> %s\n' "$1"; }

case "$(uname -s)" in
  Darwin|Linux) ;;
  *) echo "This installer is for macOS and Linux. On Windows, use WSL (see INSTALL.md)." >&2; exit 1 ;;
esac

step "1 of 5: uv (installs Python for ramseyer)"
if command -v uv >/dev/null 2>&1; then
  UV="$(command -v uv)"
elif [ -x "$HOME/.local/bin/uv" ]; then
  UV="$HOME/.local/bin/uv"
else
  echo "Installing uv from astral.sh ..."
  curl -LsSf https://astral.sh/uv/install.sh | sh
  UV="$HOME/.local/bin/uv"
fi
"$UV" --version

step "2 of 5: Python 3.11 and ramseyer (into $HERE/.venv)"
[ -x .venv/bin/python ] || "$UV" venv -q -p 3.11 .venv
"$UV" pip install -q -p .venv/bin/python -e .
.venv/bin/ramseyer --help >/dev/null && echo "ramseyer installed."

step "3 of 5: settings"
if [ ! -f .env ]; then
  cp .env.example .env
  echo "Created .env (optional settings; nothing needs filling in to start)."
else
  echo ".env already exists; left as is."
fi

step "4 of 5: the U.S. Code"
if [ "$SYNC" = 1 ]; then
  free_kb=$(df -Pk . | awk 'NR==2 {print $4}')
  if [ "${free_kb:-0}" -lt 3000000 ]; then
    echo "Only $((free_kb / 1024)) MB free here; ramseyer needs about 3 GB. Free some space and run this again." >&2
    exit 1
  fi
  echo "Downloading and indexing the Code from uscode.house.gov (about 3 minutes) ..."
  .venv/bin/ramseyer sync
else
  echo "Skipped (--no-sync)."
fi

step "5 of 5: the app icon"
if [ "$LAUNCHER" = 1 ]; then
  if [ "$(uname -s)" = Darwin ]; then
    icon="$HOME/Desktop/ramseyer.command"
    printf '#!/bin/bash\ncd %q && exec .venv/bin/ramseyer app\n' "$HERE" > "$icon"
    chmod +x "$icon"
  else
    mkdir -p "$HOME/.local/share/applications"
    icon="$HOME/.local/share/applications/ramseyer.desktop"
    printf '[Desktop Entry]\nType=Application\nName=ramseyer\nComment=Map a draft bill onto the U.S. Code\nExec=%s/.venv/bin/ramseyer app\nPath=%s\nTerminal=true\n' \
      "$HERE" "$HERE" > "$icon"
    chmod +x "$icon"
    [ -d "$HOME/Desktop" ] && cp "$icon" "$HOME/Desktop/" && chmod +x "$HOME/Desktop/ramseyer.desktop"
  fi
  echo "Made $icon. Double-click it to start ramseyer."
else
  echo "Skipped (--no-launcher)."
fi

if [ "$WEEKLY" = 1 ]; then
  line="17 6 * * 1 cd $(printf '%q' "$HERE") && .venv/bin/ramseyer sync --release current --update-pin >> var/weekly-sync.log 2>&1"
  ( crontab -l 2>/dev/null | grep -v 'ramseyer sync --release current' ; echo "$line" ) | crontab -
  echo "Weekly update scheduled (Mondays 6:17 am): $line"
fi

printf '\nDone. Try the sample: .venv/bin/ramseyer analyze examples/sample-draft.xml --out report\n'
printf 'or double-click the ramseyer icon and drop examples/sample-draft.xml on the page.\n'
