"""Stage 6.5 milestone 2: POST the existing upload door for one picked clip."""

from __future__ import annotations

import inspect
import json
from pathlib import Path

import httpx
import pytest

from cadence.pick import Pick
from domain.upload import Platform


def _load_request_api():
    from cadence import request

    return request


def _sample_pick(
    tmp_path: Path,
    *,
    job_id: str = "job-42",
    clip_id: str = "0",
    platform: Platform = Platform.YOUTUBE,
) -> Pick:
    return Pick(
        job_id=job_id,
        clip_id=clip_id,
        platform=platform,
        path=tmp_path / "media" / "clip_00" / "clip_00.mp4",
    )


def _mock_client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_fetch_job_uploads_reads_existing_till_rows(tmp_path: Path) -> None:
    req = _load_request_api()

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert str(request.url) == "http://127.0.0.1:8000/jobs/job-42/uploads"
        return httpx.Response(
            200,
            json={
                "uploads": [
                    {
                        "job_id": "job-42",
                        "clip_id": "0",
                        "platform": "youtube",
                        "status": "uploaded",
                        "error": None,
                        "public_url": "https://youtu.be/x",
                    }
                ]
            },
        )

    rows = req.fetch_job_uploads(
        "job-42",
        base_url="http://127.0.0.1:8000",
        client=_mock_client(handler),
    )
    assert len(rows) == 1
    assert rows[0].job_id == "job-42"
    assert rows[0].clip_id == "0"
    assert rows[0].platform is Platform.YOUTUBE
    assert req.posted_count(rows, Platform.YOUTUBE) == 1
    assert req.posted_count(rows, Platform.TIKTOK) == 0
    del tmp_path


def test_post_upload_sends_post_to_existing_upload_door_with_platform_json(
    tmp_path: Path,
) -> None:
    req = _load_request_api()
    pick = _sample_pick(tmp_path, job_id="job-42", clip_id="2", platform=Platform.INSTAGRAM)
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "platform": "instagram",
                "status": "uploading",
                "error": None,
                "public_url": None,
            },
        )

    result = req.post_upload(
        pick,
        base_url="http://127.0.0.1:8000",
        client=_mock_client(handler),
    )

    assert len(seen) == 1
    sent = seen[0]
    assert sent.method == "POST"
    assert str(sent.url) == "http://127.0.0.1:8000/jobs/job-42/clips/2/upload"
    assert json.loads(sent.content.decode("utf-8")) == {"platform": "instagram"}
    assert result.ok is True
    assert result.status_code == 200
    assert result.job_id == "job-42"
    assert result.clip_id == "2"
    assert result.platform is Platform.INSTAGRAM
    assert result.upload_status == "uploading"


def test_post_upload_requires_caller_supplied_base_url_and_normalizes_trailing_slash(
    tmp_path: Path,
) -> None:
    req = _load_request_api()
    sig = inspect.signature(req.post_upload)
    assert "base_url" in sig.parameters
    assert sig.parameters["base_url"].default is inspect.Parameter.empty

    pick = _sample_pick(tmp_path, job_id="job-9", clip_id="0", platform=Platform.TIKTOK)
    seen_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        return httpx.Response(
            200,
            json={
                "platform": "tiktok",
                "status": "uploading",
                "error": None,
                "public_url": None,
            },
        )

    req.post_upload(
        pick,
        base_url="http://127.0.0.1:9123/",
        client=_mock_client(handler),
    )

    assert seen_urls == ["http://127.0.0.1:9123/jobs/job-9/clips/0/upload"]


def test_post_upload_accepts_2xx_success_and_returns_clear_result(tmp_path: Path) -> None:
    req = _load_request_api()
    pick = _sample_pick(tmp_path, job_id="job-7", clip_id="1", platform=Platform.YOUTUBE)

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            202,
            json={
                "platform": "youtube",
                "status": "uploading",
                "error": None,
                "public_url": None,
            },
        )

    result = req.post_upload(
        pick,
        base_url="http://127.0.0.1:8000",
        client=_mock_client(handler),
    )

    assert result.ok is True
    assert result.status_code == 202
    assert result.upload_status == "uploading"


@pytest.mark.parametrize(
    "detail",
    [
        "upload is already uploading",
        "upload already posted",
    ],
)
def test_post_upload_raises_named_error_on_409_conflict(
    tmp_path: Path, detail: str
) -> None:
    req = _load_request_api()
    pick = _sample_pick(tmp_path)

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(409, json={"detail": detail})

    with pytest.raises(req.CadenceRequestError, match="409") as caught:
        req.post_upload(
            pick,
            base_url="http://127.0.0.1:8000",
            client=_mock_client(handler),
        )

    assert caught.value.status_code == 409
    assert detail in str(caught.value)


def test_post_upload_raises_named_error_on_503_rail_unreachable(tmp_path: Path) -> None:
    req = _load_request_api()
    pick = _sample_pick(tmp_path)

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"detail": "rail unreachable"})

    with pytest.raises(req.CadenceRequestError, match="503") as caught:
        req.post_upload(
            pick,
            base_url="http://127.0.0.1:8000",
            client=_mock_client(handler),
        )

    assert caught.value.status_code == 503
    assert "rail unreachable" in str(caught.value)


@pytest.mark.parametrize(
    ("status_code", "detail"),
    [
        (400, "clip file is missing"),
        (404, "clip not found"),
        (500, "internal server error"),
    ],
)
def test_post_upload_raises_named_error_on_other_4xx_and_5xx(
    tmp_path: Path, status_code: int, detail: str
) -> None:
    req = _load_request_api()
    pick = _sample_pick(tmp_path)

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, json={"detail": detail})

    with pytest.raises(req.CadenceRequestError, match=str(status_code)) as caught:
        req.post_upload(
            pick,
            base_url="http://127.0.0.1:8000",
            client=_mock_client(handler),
        )

    assert caught.value.status_code == status_code
    assert detail in str(caught.value)


@pytest.mark.parametrize(
    ("response", "expected_status", "expected_detail"),
    [
        (httpx.Response(502, text="<html>Bad Gateway</html>"), 502, "Bad Gateway"),
        (httpx.Response(500), 500, "Internal Server Error"),
        (httpx.Response(302, headers={"location": "http://elsewhere/"}), 302, "Found"),
    ],
)
def test_post_upload_raises_named_error_on_non_json_error_and_3xx(
    tmp_path: Path,
    response: httpx.Response,
    expected_status: int,
    expected_detail: str,
) -> None:
    req = _load_request_api()
    pick = _sample_pick(tmp_path)

    def handler(_request: httpx.Request) -> httpx.Response:
        return response

    with pytest.raises(req.CadenceRequestError, match=str(expected_status)) as caught:
        req.post_upload(
            pick,
            base_url="http://127.0.0.1:8000",
            client=httpx.Client(transport=httpx.MockTransport(handler)),
        )

    assert caught.value.status_code == expected_status
    assert expected_detail in str(caught.value)


def test_post_upload_raises_named_error_when_door_is_unreachable(tmp_path: Path) -> None:
    req = _load_request_api()
    pick = _sample_pick(tmp_path)

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    with pytest.raises(req.CadenceRequestError) as caught:
        req.post_upload(
            pick,
            base_url="http://127.0.0.1:8000",
            client=_mock_client(handler),
        )

    assert caught.value.status_code is None
