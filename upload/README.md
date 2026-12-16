# upload

Publishers. One clip, one platform, one attempt. The rail's `upload_run` calls this package after the till has enqueued the POST. The till itself does not import a platform API.

YouTube uses `videos.insert` (public). Instagram uses the Content Publishing API (Reel). TikTok posts through TikTok Studio in Playwright. The rule those calls follow is [`../compliance/README.md`](../compliance/README.md).

A missing token or session fails that upload. Publishers pack listing fields to the platform's limits in `fields.py`. The `listing.json` file stays intact.

Map: [`../TOPOLOGY.md`](../TOPOLOGY.md). Proofs: [`../tests/upload/`](../tests/upload/README.md).

| File | Owns |
| --- | --- |
| `__init__.py` | Dispatch by platform name. |
| `youtube.py` | Resumable `videos.insert`. |
| `instagram.py` | Graph content publishing. |
| `tiktok.py` | TikTok Studio direct post via Playwright. |
| `browser.py` | Browser adapters. TikTok is the Studio path. |
| `fields.py` | Title and caption limits. Packing happens here, not by editing the listing. |
