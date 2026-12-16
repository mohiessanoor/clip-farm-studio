"""Publish one clip as an Instagram Reel through the Content Publishing API."""

import json
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from config.credentials import InstagramCredentials
from config.loader import safe_subprocess_env
from domain.clip import Clip
from domain.upload import UploadError
from listing import read_listing
from upload.fields import pack_caption

_GRAPH = "https://graph.facebook.com/v21.0"
_CAPTION_LIMIT = 2200
_POLL_TRIES = 60
_POLL_SECONDS = 5
_TUNNEL_WAIT_SECONDS = 30
_TUNNEL_URL = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")


def publish_reel(clip: Clip, creds: InstagramCredentials) -> str:
    """Hand Meta a URL, wait until the reel is finished, and return the permalink."""
    token = creds.access_token.strip()
    if not token:
        raise UploadError("INSTAGRAM_ACCESS_TOKEN is not set")
    user_id = creds.user_id.strip()
    if not user_id:
        raise UploadError("INSTAGRAM_USER_ID is not set")
    if not clip.path.is_file():
        raise UploadError("instagram clip file is missing")
    caption = pack_caption(read_listing(clip.path), _CAPTION_LIMIT)
    # rupload processes the reel inside the one upload request and gives up
    # after about 35 seconds. A minute of 1080p does not finish in that window.
    with _offered_clip(clip.path) as video_url:
        container = _create_container(user_id, token, video_url, caption)
        _wait_until_finished(container, token)
        media_id = _publish(user_id, token, container)
        return _permalink(media_id, token)


def _create_container(user_id: str, token: str, video_url: str, text: str) -> str:
    body = urllib.parse.urlencode(
        {
            "media_type": "REELS",
            "video_url": video_url,
            "caption": text[:_CAPTION_LIMIT],
            "share_to_feed": "true",
        }
    ).encode()
    created = _graph(
        f"{_GRAPH}/{user_id}/media",
        body,
        token,
    )
    container = created.get("id")
    if not container:
        raise UploadError("instagram container was not created")
    return str(container)


def _wait_until_finished(container: str, token: str) -> None:
    status = ""
    detail = ""
    for _ in range(_POLL_TRIES):
        state = _graph(
            f"{_GRAPH}/{container}?fields=status_code,status",
            None,
            token,
        )
        status = str(state.get("status_code") or "")
        if status in {"FINISHED", "ERROR", "EXPIRED", "PUBLISHED"}:
            detail = json.dumps(state.get("status"))
            break
        time.sleep(_POLL_SECONDS)
    if status != "FINISHED":
        raise UploadError(f"instagram container stopped at {status or 'unknown'} {detail}".strip())


def _publish(user_id: str, token: str, container: str) -> str:
    published = _graph(
        f"{_GRAPH}/{user_id}/media_publish",
        urllib.parse.urlencode({"creation_id": container}).encode(),
        token,
    )
    media_id = published.get("id")
    if not media_id:
        raise UploadError("instagram publish did not return a media id")
    return str(media_id)


def _permalink(media_id: str, token: str) -> str:
    info = _graph(f"{_GRAPH}/{media_id}?fields=permalink", None, token)
    permalink = info.get("permalink")
    if not permalink:
        raise UploadError("instagram publish did not return a permalink")
    return str(permalink)


def _graph(url: str, data: bytes | None, token: str) -> dict[str, Any]:
    headers = {"Authorization": f"Bearer {token}"}
    if data is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    request = urllib.request.Request(
        url,
        data=data,
        headers=headers,
        method="POST" if data is not None else "GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=300) as response:
            raw = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        raise UploadError(f"instagram publish failed: HTTP {exc.code} {detail}") from None
    except urllib.error.URLError as exc:
        raise UploadError(f"instagram publish failed: {exc.reason}") from None
    if not raw:
        return {}
    parsed = json.loads(raw)
    return parsed if isinstance(parsed, dict) else {}


#create server to turn clip path into a URL.
#cloudflared is a tool that creates a tunnel to the server.
#it is used to bypass the firewall and allow the server to be accessed from the internet.
#it is used to create a secure connection to the server.

class _OfferedClip:
    def __init__(self, path: Path) -> None:
        binary = shutil.which("cloudflared")
        if binary is None:
            raise UploadError("instagram publish needs cloudflared")
        handler = _handler_for(path)
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        port = self._server.server_address[1]
        self._process = subprocess.Popen(
            [binary, "tunnel", "--url", f"http://127.0.0.1:{port}", "--no-autoupdate"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            env=safe_subprocess_env(),
        )
        self.url = f"{self._tunnel_url()}/{urllib.parse.quote(path.name)}"

    def _tunnel_url(self) -> str:
        found: list[str] = []

        def read() -> None:
            assert self._process.stdout is not None
            for line in self._process.stdout:
                match = _TUNNEL_URL.search(line)
                if match:
                    found.append(match.group(0))
                    return

        reader = threading.Thread(target=read, daemon=True)
        reader.start()
        reader.join(_TUNNEL_WAIT_SECONDS)
        if not found:
            self.close()
            raise UploadError("instagram file could not be offered to Meta")
        return found[0]

    def close(self) -> None:
        if self._process.poll() is None:
            self._process.terminate()
        self._server.shutdown()
        self._server.server_close()

    def __enter__(self) -> str:
        return self.url

    def __exit__(self, *_args: object) -> None:
        self.close()


#encapsulation, hide implementation details of the server just in case it needs to be changed.
#the caller should ask for capability rather than implementation, how the capability is achieved.
#publishreel asks for capbiltity. _offered_clip provides capability. _offeredClip implements capability.
def _offered_clip(path: Path) -> _OfferedClip:
    return _OfferedClip(path)


def _handler_for(path: Path) -> type[BaseHTTPRequestHandler]:
    name = "/" + urllib.parse.quote(path.name)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path.split("?", 1)[0] != name:
                self.send_error(404)
                return
            length = path.stat().st_size
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Length", str(length))
            self.end_headers()
            with path.open("rb") as handle:
                while chunk := handle.read(1024 * 1024):
                    self.wfile.write(chunk)

        def do_HEAD(self) -> None:
            if self.path.split("?", 1)[0] != name:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Length", str(path.stat().st_size))
            self.end_headers()

        #no console spam. hide infrastructure noise. expose business events like reel published, upload failed.
        def log_message(self, format: str, *args: object) -> None:
            return

    return Handler
