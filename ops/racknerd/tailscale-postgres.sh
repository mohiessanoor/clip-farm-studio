set -euo pipefail
# Bind host Postgres to Tailscale only (not 0.0.0.0). Run via apply-tailscale-postgres.ps1 after `tailscale up`.

if ! command -v tailscale >/dev/null 2>&1; then
  echo "Install Tailscale first: curl -fsSL https://tailscale.com/install.sh | sh"
  exit 1
fi

TS_IP="$(tailscale ip -4 2>/dev/null | head -1)"
if [ -z "$TS_IP" ]; then
  echo "Tailscale has no IPv4. Run: sudo tailscale up"
  exit 1
fi

PG_CONF="$(ls -d /etc/postgresql/*/main/postgresql.conf 2>/dev/null | head -1)"
PG_HBA="$(ls -d /etc/postgresql/*/main/pg_hba.conf 2>/dev/null | head -1)"
if [ -z "$PG_CONF" ] || [ -z "$PG_HBA" ]; then
  echo "PostgreSQL config not found under /etc/postgresql"
  exit 1
fi

echo "Tailscale IPv4: $TS_IP"
echo "Config: $PG_CONF"

# listen on loopback + tailscale IP only
if grep -q "^listen_addresses" "$PG_CONF"; then
  sudo sed -i "s/^listen_addresses.*/listen_addresses = '127.0.0.1,${TS_IP}'/" "$PG_CONF"
else
  sudo sed -i "s/^#listen_addresses.*/listen_addresses = '127.0.0.1,${TS_IP}'/" "$PG_CONF"
fi

MARK="# clip-farm tailnet (added by tailscale-postgres.sh)"
if ! sudo grep -q "clip-farm tailnet" "$PG_HBA"; then
  sudo tee -a "$PG_HBA" >/dev/null <<EOF

$MARK
host    clipfarm_misc    clipfarm_misc    100.64.0.0/10    scram-sha-256
host    clipfarm_gaming  clipfarm_gaming  100.64.0.0/10    scram-sha-256
host    clipfarm_crypto  clipfarm_crypto  100.64.0.0/10    scram-sha-256
EOF
fi

sudo systemctl restart postgresql
echo "PostgreSQL reloaded. Verify:"
ss -tlnp | grep 5432 || true
echo "Laptop URL: postgresql://clipfarm_misc:PASSWORD@${TS_IP}:5432/clipfarm_misc"