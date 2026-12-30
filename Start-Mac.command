#!/bin/bash
# Double-click to play. / Spusť dvojklikem.
cd "$(dirname "$0")" || exit 1
if ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 8))' 2>/dev/null; then
  echo "Chybí Python 3.8+. Nainstaluj ho z https://www.python.org/downloads/ a zkus to znovu."
  echo "Python 3.8+ is missing. Install it from https://www.python.org/downloads/ and try again."
  read -r -p "Enter..."
  exit 1
fi
case "$(defaults read -g AppleLocale 2>/dev/null)" in cs*|sk*) lang=cs ;; *) lang=en ;; esac
python3 skills/maly-vlcek-hacker/scripts/vlcek_hacker.py --lang "$lang" "$@"
