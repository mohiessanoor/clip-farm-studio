"""Replay corpus proofs. Expected JSON is never rewritten by these tests."""

import pytest

from tests.corpus.replay_runner import _normalize, fixture_names, replay


def test_normalizer_does_not_remove_seated_ids() -> None:
    payload = {"seated_ids": ["tw1", "yt1"], "job_id": "ephemeral"}
    assert _normalize(payload, ["job_id"]) == {"seated_ids": ["tw1", "yt1"]}


def test_normalizer_rejects_unapproved_field_names() -> None:
    with pytest.raises(ValueError, match="unapproved"):
        _normalize({"seated_ids": ["tw1"]}, ["amount"])


@pytest.mark.parametrize("name", fixture_names())
def test_corpus_fixture_replays(name: str) -> None:
    replay(name)

#for more clarity and visibility.
def test_replay_seat_allocation() -> None:
    replay("seat_allocation")


def test_replay_candidate_admission() -> None:
    replay("candidate_admission")


def test_replay_failed_stream_replacement() -> None:
    replay("failed_stream_replacement")


def test_replay_shelf_ranking() -> None:
    replay("shelf_ranking")


def test_replay_one_clip_per_stream() -> None:
    replay("one_clip_per_stream")
