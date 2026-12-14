"""Turn what a user pastes (a YouTube link or a bare id) into a video id.

Pure string handling: nothing here touches the network.
"""

from __future__ import annotations

import re
from urllib.parse import parse_qs, urlsplit

_ID = re.compile(r"[A-Za-z0-9_-]{11}")
_HOSTS = ("youtube.com", "youtube-nocookie.com")
# Path prefixes whose next segment is the id: /shorts/ID, /live/ID, /embed/ID, /v/ID.
_ID_PATHS = ("shorts", "live", "embed", "v", "e")


def video_id_from(text: str) -> str:
    """The 11-character video id in `text`, or raise `ValueError`.

    Accepts a bare id, or a watch, youtu.be, shorts, live or embed link, with or
    without a scheme, `www.`/`m.`/`music.` host, or extra parameters
    (`&t=90s`, `&list=...`, `?si=...`).
    """
    candidate = text.strip()
    if _ID.fullmatch(candidate):
        return candidate
    if "://" not in candidate:
        candidate = f"https://{candidate}"
    parts = urlsplit(candidate)
    host = (parts.hostname or "").lower()
    segments = [segment for segment in parts.path.split("/") if segment]
    found = ""
    if host == "youtu.be" and segments:
        found = segments[0]
    elif any(host == name or host.endswith(f".{name}") for name in _HOSTS):
        if segments[:1] == ["watch"]:
            found = (parse_qs(parts.query).get("v") or [""])[0]
        elif len(segments) >= 2 and segments[0] in _ID_PATHS:
            found = segments[1]
    if _ID.fullmatch(found):
        return found
    raise ValueError(f"not a YouTube video link or 11-character video id: {text!r}")
