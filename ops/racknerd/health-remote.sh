set -u
# RackNerd health probe. Fed on stdin: ssh racknerd bash -s
# Windows entry: ops/desktop/probe-studio.ps1

fail=0

echo "=== till health ==="
for port in 8000 8001 8002; do
  if curl -sf "http://127.0.0.1:${port}/health" -o "/tmp/clipfarm-health-${port}.json" 2>/dev/null; then
    body=$(tr -d '\n' <"/tmp/clipfarm-health-${port}.json")
    echo "port ${port}: OK ${body}"
  else
    echo "port ${port}: FAIL"
    fail=1
  fi
done

echo "=== host daemons ==="
for u in postgresql redis-server; do
  s=$(systemctl is-active "$u" 2>/dev/null || echo inactive)
  echo "$u: $s"
  if [ "$s" != active ]; then
    fail=1
  fi
done

echo "=== upload units ==="
units=$(systemctl list-units 'clipfarm-upload@*' --no-pager --no-legend 2>/dev/null || true)
if [ -z "$units" ]; then
  echo "clipfarm-upload@*: none listed"
  fail=1
else
  echo "$units"
fi

echo "=== clip mp4 counts ==="
for c in crypto gaming misc; do
  root="/var/lib/clipfarm/${c}/clips"
  if [ -d "$root" ]; then
    n=$(find "$root" -name '*.mp4' 2>/dev/null | wc -l)
    echo "${c}: ${n}"
  else
    echo "${c}: 0 (no dir)"
  fi
done

exit "$fail"