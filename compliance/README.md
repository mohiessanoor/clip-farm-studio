# Upload compliance

Policy for posting. The code that posts is [`../upload/`](../upload/README.md). The clock is [`../cadence/`](../cadence/README.md). Studio map: [`../TOPOLOGY.md`](../TOPOLOGY.md).

This is the studio's rule for posting a clip, written 21 November 2026 from the platform pages linked below. Those pages are the source. This note is the reading the studio will build against until those pages change.

YouTube and Instagram post through their approved APIs. TikTok on this instance posts through Playwright on TikTok Studio (direct post), using `tiktok.json` under `UPLOAD_SESSION_DIR`. A missing YouTube/Instagram token or a refused audit fails that upload and does not open Chrome for those platforms. TikTok without a session file fails naming the platform.

The till does not change. `POST /jobs/{id}/clips/{clipId}/upload` still names a platform and enqueues. The publisher for that name calls the API. Tokens and client secrets stay off git, the same way session files already do.

An approved endpoint does not clear the footage. Each API posts to the operator's own account, and the operator is the person who must have the right to publish that clip. A cut from someone else's stream is still their picture and their audio.

The studio is one person, and one channel is one deployed instance. Gaming, crypto, and misc are three copies, each with its own credentials and env. A copy will not become multi-user. YouTube's private-only lock for an unaudited project was lifted, so `videos.insert` sets `public` and the video is visible when the insert finishes. TikTok Studio on the web posts publicly via Playwright (Post → Post now when the content check is still running). Web Save draft is not the door: this account's Studio footer is Post/Discard only, and phone drafts are a separate pool. Instagram publishes the Reel, and the single-user account already did that once.

`videos.insert` has no draft status. A YouTube clip with `privacyStatus` `public` does not wait for an operator button. TikTok's `uploaded` is a completed Studio post handoff.

For now each channel publishes five videos in a 24-hour period. Gaming, crypto, and misc make fifteen clip files in a day while that count holds. The count can change, and it lives in the crontab. YouTube still allows 100 inserts a day, and Instagram's publishing guide still allows far more than five. Those are the platforms' ceilings. Five per channel is the studio's current cap. A finished cook does not post. The clock is cron on the RackNerd host, and each run calls the same upload door for one clip already on the disk that worker may read. YouTube and Instagram take the current five posts spread evenly across the 24 hours, 4 hours 48 minutes apart, and a different count splits the same day by the new count. The first clock is chosen in the crontab. TikTok Studio posts use the same five-per-day cap and named clocks (09:30, 12:00, 15:30, 18:00, 20:00, 23:00 — five of six while the count is five). The zone is the host's civil time. After the six cooks are scored, the ten highest clips stay; five go up and five may wait one night on the shelf. That shelf wait is its own clock from the 48-hour search horizon. The five that go up get a `listing.json` (title, description, hashtags) before sync; mp4 and listing are sent to RackNerd and deleted from the laptop once that copy has landed. The other five stay one day when they were cooked today. A clip that already waited, and is not in the next day's five, is removed. RackNerd deletes its copy only after that clip's YouTube, Instagram, and TikTok records are all `uploaded`. Discovery is not scheduled. A failed upload keeps the RackNerd file. One platform reporting `uploaded` leaves the file for the other two.

## YouTube

The approved call is [videos.insert](https://developers.google.com/youtube/data/reference/rest/v3/videos/insert) on the YouTube Data API v3.

```
POST https://www.googleapis.com/upload/youtube/v3/videos
```

The upload is resumable. The guide is [Upload a Video](https://developers.google.com/youtube/v3/guides/uploading_a_video) and the protocol is [Resumable Uploads](https://developers.google.com/youtube/data/guides/using_resumable_upload_protocol). The scope is `https://www.googleapis.com/auth/youtube.upload`. That scope manages the signed-in channel's videos and does not ask for the rest of the account. The operator signs in once with a desktop OAuth client. The refresh token lives outside the repo. The studio does not ask for a password, and it does not collect what Google shows on the consent screen.

The call sets `status.privacyStatus` to `public`. Left unset, the API's default is already `public`, and the publisher sends `public` anyway so the body does not depend on that default. From 28 July 2020 an unaudited project was locked to private until it passed a compliance audit. The [revision history](https://developers.google.com/youtube/data/revision_history) records that this lock was lifted on 2 November 2026. An unaudited project may set `public`, and this studio does. The [quota guide](https://developers.google.com/youtube/data/guides/quota_and_compliance_audits) keeps the audit for a quota above the default 100 inserts a day. This studio does not ask for that quota. The call also sets `status.selfDeclaredMadeForKids`, and `status.containsSyntheticMedia` when the frames are synthetic or realistically altered. A cut of a real recording, with a hook banner on the clip file, is edited footage. The operator decides the synthetic flag. The workshop paint is not an upload workaround.

The file may be up to 256 GB. The body is `video/*` or `application/octet-stream`. As of the reference page updated 12 November 2026, `videos.insert` allows 100 calls a day, and each call costs 1 unit in the Video Uploads quota bucket. The [API Terms](https://developers.google.com/youtube/terms/api-services-terms-of-service) forbid working around a quota. The [Developer Policies](https://developers.google.com/youtube/terms/developer-policies) forbid scraping YouTube. The browser fallback is that scrape. It stays off.

## Instagram

The approved call is the [Content Publishing](https://developers.facebook.com/docs/instagram-platform/content-publishing/) API on the Instagram Platform.

The account is a professional Instagram account linked to a Facebook Page. The token is a Facebook user token, or a Page token taken from that user, with `instagram_basic`, `instagram_content_publish`, and `pages_read_engagement`. The user must be allowed to `MANAGE` or `CREATE_CONTENT` on the Page. A username is not a token. A cookie file is not a token. The login the studio already used is Facebook Login for Business. Instagram Login is a second door, with `instagram_business_basic` and `instagram_business_content_publish`, and the host `graph.instagram.com`. One login per publisher. The token stays off git.

A Reel is `media_type=REELS`. Meta fetches a `video_url` on a public address, or accepts a resumable upload at `rupload.facebook.com`. The Reel that posted used `video_url`, because the resumable call processes the file inside that one request and gave up after about 35 seconds on a minute of 1080p. The address comes down when the container reaches `FINISHED` and `media_publish` has been called.

The [media reference](https://developers.facebook.com/docs/instagram-platform/instagram-graph-api/reference/ig-user/media/) states the Reel file. MP4 or MOV, `moov` at the front, no edit lists. H.264 or HEVC, closed GOP, 4:2:0. AAC, at most 48 kHz, mono or stereo. 23 to 60 frames a second. At most 1920 pixels wide. Aspect ratio between 0.01:1 and 10:1. At most 25 Mbps video and 128 kbps audio. 3 seconds to 15 minutes. At most 300 MB.

The publishing guide caps a professional account at 100 API-published posts in a rolling 24 hours. The [media_publish reference](https://developers.facebook.com/docs/instagram-platform/instagram-graph-api/reference/ig-user/media_publish) still says 50. The live number is `GET /{ig-user-id}/content_publishing_limit`. Container creates are capped at 400 in 24 hours, and a container expires after 24 hours. A Page that requires Page Publishing Authorization cannot publish until that step is done.

## TikTok

This instance posts with Playwright on [TikTok Studio upload](https://www.tiktok.com/tiktokstudio/upload): load `tiktok.json` from `UPLOAD_SESSION_DIR`, attach the mp4, set the caption from that clip's Stage 6 `listing.json` (description + hashtags, cut to Studio's limit), click **Post**, and click **Post now** if the “Continue to post?” content-check modal appears. Done when the browser reaches Studio content (or an equivalent posted signal).

Credentials: browser `storage_state` only (`tiktok.json`). Client key/secret in `.env` may exist for a future API path; they are not required for this Studio door. The Content Posting inbox API (`video.upload`) and API Direct Post (`video.publish`) stay out of the day-to-day publisher until the operator changes this note.

## What the publisher does

The rail looks up a publisher by platform name via `publisher_for(platform, creds)`. After Stage 6, each publisher packs title/description/hashtags from that clip's `listing.json` (YouTube snippet, Instagram caption, TikTok Studio caption) and fails the upload if the listing is missing. YouTube's publisher calls `videos.insert` with `YouTubeCredentials` and sets `public`. Instagram's publisher calls Content Publishing with `InstagramCredentials` and publishes the Reel. TikTok's publisher opens Studio with `TikTokCredentials` (`session_dir`) and completes a direct post. Credentials are popped once from `os.environ` at worker startup (`rail/__main__.py` via `config/loader.py`) into narrow frozen dataclasses (`config/credentials.py`, secret fields marked `repr=False`) and injected explicitly—publishers never read `os.environ` directly, and none of them is handed another platform's secret by the rail.

A failed post stores the error on the `uploads` row and leaves the mp4 where it was. The job stays `COMPLETED`. A second attempt is a new request.
