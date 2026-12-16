# RackNerd upload cadence (Stage 6.5)

The tick this crontab runs is [`../../../cadence/`](../../../cadence/README.md). Studio map: [`../../../TOPOLOGY.md`](../../../TOPOLOGY.md).

The clock is **cron on the RackNerd host**, not a loop in the upload worker and not a Compose service. Each tick is one `python -m cadence once` against the existing till upload door. Do not install this crontab until the operator asks.

## Zone

Clocks are **host civil time**. `crontab.example` sets `CRON_TZ` (UTC in the example). Change `CRON_TZ` to the box's civil timezone; do not invent a second scheduler.

## Count

For now each channel posts **five** videos per platform in 24 hours. That count lives in this crontab (`--daily-cap 5` and five lines per platform per channel), not a Python constant. A later count is more or fewer lines and a new `--daily-cap`. `--posted-today` is omitted: the tick counts uploaded+uploading rows for that platform on the till. A supplied `--posted-today` must be zero or more; a cap of 0 or less is a usage error (exit 2).

## Channels

| Channel | till | MEDIA_ROOT |
| --- | --- | --- |
| crypto | `http://127.0.0.1:8000` | `/var/lib/clipfarm/crypto/clips` |
| gaming | `http://127.0.0.1:8001` | `/var/lib/clipfarm/gaming/clips` |
| misc | `http://127.0.0.1:8002` | `/var/lib/clipfarm/misc/clips` |

Misc may have no till yet. Those ticks idle (exit 0) until the files and door exist.

## Clocks

**YouTube and Instagram.** Five ticks, **4 hours 48 minutes** (288 minutes) apart. Crypto's first clock is `00:00`; gaming is +5 minutes, misc +10, so those tills do not share the exact minute. That first clock is an operator choice.

**TikTok Studio.** Named clocks: `09:30`, `12:00`, `15:30`, `18:00`, `20:00`, `23:00`. While the count is five, the crontab posts five of those six. **TikTok named clock `23:00` is skipped (waiting)** in this example; pick a different waiting clock by editing the file, not the publisher. Named clocks are shared across channels.

## What a tick is

```text
python -m cadence once --platform {youtube|instagram|tiktok} \
  --base-url http://127.0.0.1:8000 \
  --media-root /var/lib/clipfarm/crypto/clips \
  --daily-cap 5
```

`--base-url` is the till on loopback (or Tailscale), not a public host. The CLI scans MEDIA_ROOT for `clip_NNN.mp4` plus `listing.json`, reads `/jobs/{id}/uploads`, then POSTs the existing upload door. A missing copy, listing, or credential fails that upload. A finished cook does not post.

## Not this file

Do not add `cadence`, `cron`, or `crond` to `ops/racknerd/compose.yaml`. Postgres and Redis stay on host systemd. Do not curl the upload path from cron; the CLI is the composition root.
