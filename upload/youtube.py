"""One clip becomes a public YouTube video."""

import json
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from config.credentials import YouTubeCredentials
from domain.clip import Clip
from domain.upload import UploadError
from listing import Listing, read_listing
from upload.fields import pack_description, pack_title

_TITLE_LIMIT = 100
_CAPTION_LIMIT = 5000
_TOKEN_URL = "https://oauth2.googleapis.com/token"
_INSERT_URL = "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status"


#how should a clip appear on youtube?
def insert_body(clip: Clip, listing: Listing) -> dict[str, object]:
    """The insert body. Unset privacyStatus defaults to public, so the field is sent."""
    del clip
    return {
        "snippet": {
            "title": pack_title(listing, _TITLE_LIMIT),
            "description": pack_description(listing, _CAPTION_LIMIT),
        },
        "status": {
            "privacyStatus": "public",
            "selfDeclaredMadeForKids": False,
        },
    }


#orchestrator function. clean dependency chain.
def publish_video(clip: Clip, creds: YouTubeCredentials) -> str:
    """Resumable videos.insert. One session, then the file, then the watch URL."""
    if not clip.path.is_file():
        raise UploadError("youtube clip file is missing")
    listing = read_listing(clip.path)
    refresh_token = creds.refresh_token.strip()
    if not refresh_token:
        raise UploadError("YOUTUBE_REFRESH_TOKEN is not set")
    client = _desktop_client(creds.client_file)
    access_token = _access_token(client, refresh_token)
    session = _open_session(access_token, clip, listing)
    video_id = _send_file(session, access_token, clip)
    return f"https://youtu.be/{video_id}"


def _desktop_client(path: Path) -> dict[str, str]:
    if not path.is_file():
        raise UploadError("youtube client file is missing")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise UploadError("youtube client file is not JSON") from exc
    installed = data.get("installed") if isinstance(data, dict) else None
    if not isinstance(installed, dict):
        raise UploadError("youtube client file is not a desktop client")
    client_id = str(installed.get("client_id") or "").strip()
    client_secret = str(installed.get("client_secret") or "").strip()
    if not client_id or not client_secret:
        raise UploadError("youtube client file is not a desktop client")
    return {"client_id": client_id, "client_secret": client_secret}


#headers are metadata about requests. here oauth expects formdata via content type
#talk to yt oauth server for access token via refresh token. headers serve for interpretation.
def _access_token(client: dict[str, str], refresh_token: str) -> str:
    body = urllib.parse.urlencode(
        {
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": client["client_id"],
            "client_secret": client["client_secret"],
        }
    ).encode()
    status, _headers, payload = _open(
        urllib.request.Request(
            _TOKEN_URL,
            data=body,
            method="POST",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
    )
    token = _json(status, payload, "youtube refresh failed").get("access_token")
    if not token:
        raise UploadError("youtube refresh did not return an access token")
    return str(token)


#headers are metadata about requests.
# talk to yt api server and give details and ill give you a temporary upload mailbox. headers serve for authorization
def _open_session(access_token: str, clip: Clip, listing: Listing) -> str:
    body = json.dumps(insert_body(clip, listing)).encode()
    status, headers, payload = _open(
        urllib.request.Request(
            _INSERT_URL,
            data=body,
            method="POST",
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json; charset=UTF-8",
                "X-Upload-Content-Length": str(clip.path.stat().st_size),
                "X-Upload-Content-Type": "video/mp4",
            },
        )
    )
    if status >= 400:
        raise _failure("youtube upload failed", status, payload)
    session = headers.get("location", "").strip()
    if not session:
        raise UploadError("youtube upload session is missing")
    return session


#send the file to the upload mailbox. note every req to yt api has to have a token
def _send_file(session: str, access_token: str, clip: Clip) -> str:
    size = clip.path.stat().st_size
    status, _headers, payload = _open(
        urllib.request.Request(
            session,
            data=clip.path.read_bytes(),
            method="PUT",
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "video/mp4",
                "Content-Length": str(size),
            },
        )
    )
    video_id = _json(status, payload, "youtube upload failed").get("id")
    if not video_id:
        raise UploadError("youtube insert did not return a video id")
    return str(video_id)


def _open(request: urllib.request.Request) -> tuple[int, dict[str, str], bytes]:
    try:
        with urllib.request.urlopen(request) as response:
            headers = {key.lower(): value for key, value in response.headers.items()}
            return response.status, headers, response.read()
    except urllib.error.HTTPError as exc:
        payload = exc.read()
        raise _failure(_prefix(request.full_url), exc.code, payload) from None


#to differentiate between authentication and upload failures. _open is used for both.
def _prefix(url: str) -> str:
    if url.startswith(_TOKEN_URL):
        return "youtube refresh failed"
    return "youtube upload failed"


def _json(status: int, payload: bytes, prefix: str) -> dict[str, Any]:
    if status >= 400:
        raise _failure(prefix, status, payload)
    try:
        parsed = json.loads(payload.decode())
    except json.JSONDecodeError as exc:
        raise UploadError(f"{prefix} did not return JSON") from exc
    if not isinstance(parsed, dict):
        raise UploadError(f"{prefix} did not return JSON")
    return parsed


def _failure(prefix: str, status: int, payload: bytes) -> UploadError:
    reason = ""
    try:
        parsed = json.loads(payload.decode())
    except json.JSONDecodeError:
        parsed = None
    if isinstance(parsed, dict):
        error = parsed.get("error")
        if isinstance(error, str):
            reason = str(parsed.get("error_description") or error)
        elif isinstance(error, dict):
            reason = str(error.get("message") or "")
    reason = " ".join(str(reason).split())[:200]
    detail = f"{prefix} ({status})"
    if reason:
        detail = f"{detail} {reason}"
    return UploadError(detail)
