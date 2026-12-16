#!/bin/sh
set -e
SRC=/opt/clipfarm/app/ops/racknerd/cadence/crontab.example
TMP=$(mktemp)
trap 'rm -f "$TMP"' EXIT
sed \
  -e 's/\r$//' \
  -e 's|python -m cadence|cd /opt/clipfarm/app \&\& /opt/clipfarm/venv/bin/python -m cadence|g' \
  "$SRC" > "$TMP"
crontab -u vault "$TMP"
echo INSTALLED
crontab -u vault -l
echo COUNT
crontab -u vault -l | grep -c 'python -m cadence once'
