"""An upload is a later step on a clip that already exists."""

'''can this state legally exist, is the correct pattern'''

from pathlib import Path

import pytest

from domain.upload import (
    Platform,
    UploadError,
    UploadStatus,
    auto_upload_enabled,
    request_upload,
    require_session,
    upload_failed,
)


def test_a_request_starts_uploading() -> None:
    upload = request_upload(None, "job1", "0", Platform.YOUTUBE)
    assert upload.status is UploadStatus.UPLOADING
    assert upload.error is None
    assert upload.public_url is None


def test_a_second_request_while_uploading_is_rejected() -> None:
    current = request_upload(None, "job1", "0", Platform.YOUTUBE)
    with pytest.raises(UploadError):
        request_upload(current, "job1", "0", Platform.YOUTUBE)


def test_a_failed_upload_can_be_requested_again() -> None:
    current = request_upload(None, "job1", "0", Platform.YOUTUBE)
    failed = upload_failed(current, "youtube session is missing")
    assert failed.status is UploadStatus.FAILED
    assert failed.error == "youtube session is missing"
    again = request_upload(failed, "job1", "0", Platform.YOUTUBE)
    assert again.status is UploadStatus.UPLOADING
    assert again.error is None


def test_a_missing_session_names_the_platform_and_leaves_the_file(tmp_path: Path) -> None:
    clip = tmp_path / "clip_000.mp4"
    clip.write_bytes(b"clip")
    with pytest.raises(UploadError, match="youtube"):
        require_session(Platform.YOUTUBE, tmp_path / "sessions")
    assert clip.is_file()


def test_upload_is_off_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AUTO_UPLOAD", raising=False)
    assert auto_upload_enabled() is False
