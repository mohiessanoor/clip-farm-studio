"""Exports become a line log. Unknown text is left alone."""

from workshop.chat_export import normalize_chat_export


def test_plain_text_is_left_alone() -> None:
    assert normalize_chat_export("viewer: Pog") == "viewer: Pog"


def test_a_twitchdownloader_export_becomes_offset_lines() -> None:
    raw = """
    {
      "comments": [
        {
          "content_offset_seconds": 70,
          "commenter": {"display_name": "viewer"},
          "message": {"body": "Pog"}
        }
      ]
    }
    """
    assert normalize_chat_export(raw) == "70 viewer: Pog"


def test_a_youtube_replay_uses_video_offset() -> None:
    raw = (
        '{"replayChatItemAction":{"actions":[{"addChatItemAction":{"item":'
        '{"liveChatTextMessageRenderer":{"authorName":{"simpleText":"viewer"},'
        '"message":{"runs":[{"text":"Pog"}]}}}}}],'
        '"videoOffsetTimeMsec":"70000"}}\n'
    )
    assert normalize_chat_export(raw) == "70 viewer: Pog"


def test_a_kick_replay_uses_offset() -> None:
    raw = """
    {
      "messages": [
        {
          "offset": 12.5,
          "sender": {"username": "bob"},
          "content": "hi"
        }
      ]
    }
    """
    assert normalize_chat_export(raw) == "12.5 bob: hi"
