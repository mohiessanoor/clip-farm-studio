"""Turn a platform chat export into a line log. Unknown text is left alone."""

import json
from collections.abc import Iterable


def normalize_chat_export(raw: str) -> str:
    """TwitchDownloader, YouTube replay, or Kick replay. Plain text is unchanged."""
    text = raw.strip()
    if not text:
        return ""
    twitch = _from_twitch(text)
    if twitch is not None:
        return twitch
    kick = _from_kick(text)
    if kick is not None:
        return kick
    youtube = _from_youtube(text)
    if youtube is not None:
        return youtube
    return raw


def _from_twitch(text: str) -> str | None:
    payload = _json_object(text)
    comments = payload.get("comments") if isinstance(payload, dict) else None
    if not isinstance(comments, list):
        return None
    lines: list[str] = []
    for item in comments:
        if not isinstance(item, dict):
            continue
        offset = item.get("content_offset_seconds")
        if isinstance(offset, bool) or not isinstance(offset, (int, float)):
            continue
        commenter = item.get("commenter")
        name = commenter.get("display_name") if isinstance(commenter, dict) else None
        message = item.get("message")
        body = message.get("body") if isinstance(message, dict) else None
        line = _line(float(offset), name, body)
        if line:
            lines.append(line)
    return "\n".join(lines) if lines else None


def _from_kick(text: str) -> str | None:
    payload = _json_object(text)
    if isinstance(payload, dict):
        messages = payload.get("messages")
        if messages is None and isinstance(payload.get("data"), dict):
            messages = payload["data"].get("messages")
    elif isinstance(payload, list):
        messages = payload
    else:
        return None
    if not isinstance(messages, list) or not messages:
        return None
    sample = messages[0]
    if not isinstance(sample, dict) or "content" not in sample:
        return None
    if "replayChatItemAction" in sample or "content_offset_seconds" in sample:
        return None
    lines: list[str] = []
    for item in messages:
        if not isinstance(item, dict):
            continue
        offset = item.get("offset", item.get("content_offset_seconds"))
        if isinstance(offset, bool) or not isinstance(offset, (int, float)):
            continue
        sender = item.get("sender")
        name = sender.get("username") if isinstance(sender, dict) else sender
        line = _line(float(offset), name, item.get("content"))
        if line:
            lines.append(line)
    return "\n".join(lines) if lines else None


def _from_youtube(text: str) -> str | None:
    rows = _json_rows(text)
    lines: list[str] = []
    for row in rows:
        if not isinstance(row, dict) or "replayChatItemAction" not in row:
            continue
        replay = row["replayChatItemAction"]
        if not isinstance(replay, dict):
            continue
        msec = replay.get("videoOffsetTimeMsec")
        if msec is None or isinstance(msec, bool) or not isinstance(msec, (int, float, str)):
            continue
        try:
            offset = float(msec) / 1000.0
        except (TypeError, ValueError):
            continue
        for action in replay.get("actions") or ():
            if not isinstance(action, dict):
                continue
            added = action.get("addChatItemAction")
            item = added.get("item") if isinstance(added, dict) else None
            renderer = None
            if isinstance(item, dict):
                renderer = item.get("liveChatTextMessageRenderer")
            if not isinstance(renderer, dict):
                continue
            author = renderer.get("authorName")
            name = author.get("simpleText") if isinstance(author, dict) else None
            message = renderer.get("message")
            runs = message.get("runs") if isinstance(message, dict) else None
            body = ""
            if isinstance(runs, list):
                body = "".join(
                    part.get("text", "") for part in runs if isinstance(part, dict)
                )
            line = _line(offset, name, body)
            if line:
                lines.append(line)
    return "\n".join(lines) if lines else None


def _json_object(text: str) -> object | None:
    try:
        parsed: object = json.loads(text)
        return parsed
    except json.JSONDecodeError:
        return None


def _json_rows(text: str) -> Iterable[object]:
    parsed = _json_object(text)
    if isinstance(parsed, list):
        return parsed
    if isinstance(parsed, dict):
        return (parsed,)
    rows: list[object] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def _line(offset: float, name: object, body: object) -> str:
    if not isinstance(body, str) or not body.strip():
        return ""
    who = name.strip() if isinstance(name, str) and name.strip() else "viewer"
    return f"{_clock(offset)} {who}: {body.strip()}"


def _clock(seconds: float) -> str:
    if seconds == int(seconds):
        return str(int(seconds))
    text = f"{seconds:.3f}".rstrip("0").rstrip(".")
    return text
