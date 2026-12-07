#!/bin/sh
# Build a movable archive of this folder (source stays plain and editable).
#   ./pack.sh               ../gacha-screen-reader-YYYYMMDD.tar.gz  (code only)
#   ./pack.sh --with-data   also ships your scraped database + saved inventory (userdata/) and calibration
# On the other PC:  tar xzf gacha-screen-reader-*.tar.gz && cd gacha-screen-reader && ./install.sh
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
NAME="gacha-screen-reader"
OUT="$(dirname "$DIR")/$NAME-$(date +%Y%m%d).tar.gz"
DATA="${XDG_DATA_HOME:-$HOME/.local/share}/gacha-screen-reader"
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
mkdir "$STAGE/$NAME"
# code + docs + tools; no venv, caches, old experiments or machine-specific bits
(cd "$DIR" && tar cf - --exclude='.git' --exclude='.venv' --exclude='__pycache__' --exclude='*.pyc' --exclude='old' --exclude='userdata' \
    --exclude='*.tar.gz' .) | (cd "$STAGE/$NAME" && tar xf -)
if [ "$1" = "--with-data" ]; then
    mkdir "$STAGE/$NAME/userdata"
    for f in builds.db inventory.db; do      # consistent copies even while the app is open
        [ -f "$DATA/$f" ] && "${PYTHON:-python3}" - "$DATA/$f" "$STAGE/$NAME/userdata/$f" <<'PY'
import sqlite3, sys
src = sqlite3.connect(sys.argv[1]); dst = sqlite3.connect(sys.argv[2]); src.backup(dst); dst.close(); src.close()
PY
    done
    CFG="${XDG_CONFIG_HOME:-$HOME/.config}/gacha-screen-reader/layout.json"
    [ -f "$CFG" ] && cp "$CFG" "$STAGE/$NAME/userdata/"
fi
tar czf "$OUT" -C "$STAGE" "$NAME"
echo "$OUT ($(du -h "$OUT" | cut -f1))"
