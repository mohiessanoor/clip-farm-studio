# Tailscale (laptop ↔ RackNerd Postgres)

Replaces the manual SSH tunnel for `CLIP_FARM_VPS_DATABASE_URL`. File sync still uses SSH (`CLIP_FARM_SYNC_REMOTE`).

## 1. VPS — install and join tailnet

```bash
ssh racknerd
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up
```

Follow the browser link; sign in with the same Tailscale account you will use on the laptop.

Optional one-shot key (Tailscale admin → Settings → Keys): `sudo tailscale up --auth-key=tskey-auth-...`

Note the VPS tailnet IPv4:

```bash
tailscale ip -4
```

## 2. VPS — Postgres listen on tailnet only

From the repo on the laptop (do **not** use `Get-Content | ssh` — CRLF breaks `set -o pipefail`):

```powershell
.\ops\desktop\apply-tailscale-postgres.ps1
```

Or on the server after copying the script:

```bash
sudo bash tailscale-postgres.sh
```

Postgres must **not** bind `0.0.0.0`; the script sets `listen_addresses = '127.0.0.1,<tailscale-ip>'` and `pg_hba` for `100.64.0.0/10`.

## 3. Windows laptop — install Tailscale

```powershell
winget install --id Tailscale.Tailscale -e
```

Sign in to the **same** tailnet. Open Tailscale from the tray; confirm the VPS machine is **Connected**.

```powershell
tailscale status
tailscale ip -4
```

## 4. Laptop `.env` — drop the SSH tunnel port

Replace `127.0.0.1:55433` with the VPS **Tailscale IPv4**:

```env
CLIP_FARM_VPS_DATABASE_URL=postgresql://clipfarm_misc:PASSWORD@100.x.y.z:5432/clipfarm_misc
```

Keep `CLIP_FARM_SYNC_REMOTE=racknerd:/var/lib/clipfarm/misc/clips/` unchanged.

Close the manual `ssh -N -L 55433:...` tab; it is no longer needed for Postgres.

## 5. Prove

```powershell
cd <repo>
python -c "from config import env; env.load_env(); import os, psycopg; psycopg.connect(os.environ['CLIP_FARM_VPS_DATABASE_URL'], connect_timeout=8).execute('SELECT 1'); print('vps_db_OK')"
.\ops\desktop\ping-all.ps1 -SkipOllamaLive
.\ops\desktop\start-autonomous.ps1
```

`postgres vps misc` should show the `100.x` address, not `127.0.0.1:55433`.

## Prove Tailscale Postgres (laptop)

```powershell
.\ops\desktop\test-tailscale-postgres.ps1
```

`.env` should use the VPS Tailscale IPv4:

```env
CLIP_FARM_VPS_DATABASE_URL=postgresql://clipfarm_misc:PASSWORD@100.x.y.z:5432/clipfarm_misc
```

No SSH tunnel tab required when this test passes.

## If Windows shows WinError 10013 / Bad access

`tailscale ping` can work while raw TCP to `100.x:5432` fails. Check in order:

1. **VPS UFW** — must allow `5432/tcp` from `100.64.0.0/10` (see `tailscale-postgres.sh` / `apply-tailscale-postgres.ps1`).
2. **VirtualBox** — old Host-Only drivers caused `10013` with Tailscale; update VirtualBox or disable unused Host-Only adapters.
3. **Other VPN / WFP filters** (e.g. Proton) — exclude Tailscale CGNAT `100.64.0.0/10` from the VPN tunnel.
4. **Hyper-V / HNS** — last resort: elevated `net stop hns` then `net start hns` (see [Tailscale #11114](https://github.com/tailscale/tailscale/issues/11114)).
5. **Restart Tailscale** (tray → Log out / in, or restart `Tailscale` service).

**Fallback** until TCP works: `.\ops\desktop\install-postgres-tunnel.ps1` and `@127.0.0.1:55433` in `.env` (not `5433`).

## Fallback

If Tailscale is down, use the SSH tunnel and `127.0.0.1:<local-forward-port>`.