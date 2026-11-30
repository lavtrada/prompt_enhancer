#!/bin/sh
# Cross-platform launcher for enhance.py (macOS, Linux, Windows Git Bash).
# Finds a working Python 3: "python3" on macOS/Linux, "python" or "py -3" on
# Windows. Each candidate is actually executed, so the fake Microsoft Store
# "python3" alias on Windows is skipped. If no Python is found, exit 0 so the
# prompt still goes through unchanged.
# Folder of this script; handles both / and Windows \ separators.
DIR=${0%[/\\]*}
[ "$DIR" = "$0" ] && DIR=.
for PY in python3 python "py -3"; do
  if $PY -c "import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)" >/dev/null 2>&1; then
    exec $PY "$DIR/enhance.py" "$@"
  fi
done
case "$1" in --on|--off|--profile|--forget|--profile-context) echo "prompt-enhancer: Python 3.8+ not found. Install it from https://www.python.org/downloads/ (Windows: tick 'Add python.exe to PATH')." ;; esac
exit 0
