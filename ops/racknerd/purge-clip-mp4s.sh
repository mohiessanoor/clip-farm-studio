#!/usr/bin/env bash
set -u
for c in crypto gaming misc; do
  root="/var/lib/clipfarm/${c}/clips"
  if [ -d "$root" ]; then
    before=$(find "$root" -name '*.mp4' 2>/dev/null | wc -l)
    find "$root" -type f -name '*.mp4' -delete 2>/dev/null
    after=$(find "$root" -name '*.mp4' 2>/dev/null | wc -l)
    echo "${c}: removed $((before - after)) mp4 (remaining ${after})"
  else
    echo "${c}: no dir"
  fi
done