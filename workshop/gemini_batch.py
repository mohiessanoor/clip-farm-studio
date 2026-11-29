"""One Gemini JSON batch: submit, wait, read the inline reply. This module owns how to obtain
one JSON response from a Gemini batch."""

import json
import os
import time

from google import genai
from google.genai import types

import envfile

envfile.load_env()

_DONE = {
    "JOB_STATE_SUCCEEDED",
    "JOB_STATE_FAILED",
    "JOB_STATE_CANCELLED",
    "JOB_STATE_EXPIRED",
}
_POLL_SECONDS = 1.0


class GeminiBatchError(Exception):
    """The Gemini batch did not return JSON."""


def json_from_batch(model: str, request: dict[str, object]) -> object:
    """Create one inline batch job and return the parsed JSON body."""
    return payload_from_batch(wait_for_batch(submit_batch(model, request), model), model)


def submit_batch(model: str, request: dict[str, object]):
    client = _gemini_client()
    try:
        return client.batches.create(model=model, src=[request])
    except GeminiBatchError:
        raise
    except Exception as exc:
        detail = str(exc).strip() or exc.__class__.__name__
        raise GeminiBatchError(f"{model} failed: {detail}") from exc


def wait_for_batch(job, model: str = ""):
    client = _gemini_client()
    while getattr(getattr(job, "state", None), "name", "") not in _DONE:
        time.sleep(_POLL_SECONDS)
        job = client.batches.get(name=job.name)
    state = getattr(getattr(job, "state", None), "name", "")
    if state != "JOB_STATE_SUCCEEDED":
        who = model or "gemini"
        raise GeminiBatchError(f"{who} failed: batch {state or 'unknown'}")
    return job


def payload_from_batch(job, model: str) -> object:
    dest = getattr(job, "dest", None)
    replies = getattr(dest, "inlined_responses", None) or ()
    if not replies:
        raise GeminiBatchError(f"{model} failed: batch returned no replies")
    inline = replies[0]
    error = getattr(inline, "error", None)
    if error:
        raise GeminiBatchError(f"{model} failed: {error}")
    raw = (getattr(getattr(inline, "response", None), "text", None) or "").strip()
    if not raw:
        raise GeminiBatchError(f"{model} failed: returned no text")
    try:
        return json.loads(raw, strict=False)
    except json.JSONDecodeError as exc:
        raise GeminiBatchError(f"{model} failed: did not return JSON") from exc


def _env_key(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise GeminiBatchError(f"{name} is not set")
    return value


def _gemini_client() -> genai.Client:
    _env_key("GEMINI_API_KEY")
    return genai.Client(http_options=types.HttpOptions(api_version="v1beta"))
