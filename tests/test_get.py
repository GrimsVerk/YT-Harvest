"""`yt-harvest get`: one video on demand, through the CLI, with the network faked."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from yt_harvest import transcripts
from yt_harvest.cli import EXIT_REFUSED, EXIT_USAGE, STOP_FILE, main
from yt_harvest.urls import video_id_from
from yt_harvest.ytdlp import JSON3, VideoFetch, _caption_track

VID = "abcDEF12_-x"


@pytest.mark.parametrize(
    "text",
    [
        VID,
        f"  {VID}\n",
        f"https://www.youtube.com/watch?v={VID}",
        f"https://www.youtube.com/watch?v={VID}&t=90s&list=PL123",
        f"https://www.youtube.com/watch?feature=share&v={VID}",
        f"youtube.com/watch?v={VID}",
        f"https://m.youtube.com/watch?v={VID}",
        f"https://music.youtube.com/watch?v={VID}&si=xyz",
        f"https://youtu.be/{VID}",
        f"https://youtu.be/{VID}?si=abc&t=12",
        f"https://www.youtube.com/shorts/{VID}?feature=share",
        f"https://www.youtube.com/live/{VID}",
        f"https://www.youtube.com/embed/{VID}?start=3",
        f"https://www.youtube-nocookie.com/embed/{VID}",
    ],
)
def test_links_and_bare_ids_give_the_video_id(text: str) -> None:
    assert video_id_from(text) == VID


@pytest.mark.parametrize(
    "text",
    [
        "",
        "abc",
        "https://www.youtube.com/@somechannel",
        "https://www.youtube.com/watch?v=tooshort",
        f"https://example.com/watch?v={VID}",
        f"https://notyoutube.com/watch?v={VID}",
    ],
)
def test_anything_else_is_rejected(text: str) -> None:
    with pytest.raises(ValueError):
        video_id_from(text)


def test_caption_track_takes_the_asked_language_original_first() -> None:
    info = {
        "automatic_captions": {
            "de-en": [{"ext": JSON3, "url": "translated"}],
            "de-orig": [{"ext": JSON3, "url": "original"}],
            "en": [{"ext": JSON3, "url": "english"}],
        }
    }
    assert _caption_track(info, "de") == ("original", JSON3)
    assert _caption_track(info, "en") == ("english", JSON3)
    assert _caption_track(info, "fr") is None


@pytest.fixture
def config_file(tmp_path: Path) -> Path:
    """A config with its data root in tmp and no channel list (get needs none)."""
    (tmp_path / "config.toml").write_text("")
    (tmp_path / "local.toml").write_text(f'data_root = "{tmp_path / "data"}"\n')
    return tmp_path / "config.toml"


def _fake(monkeypatch: pytest.MonkeyPatch, outcome: object) -> list[tuple[str, str]]:
    calls: list[tuple[str, str]] = []

    def fake(video_id: str, language: str = "en") -> VideoFetch:
        calls.append((video_id, language))
        if isinstance(outcome, Exception):
            raise outcome
        assert isinstance(outcome, VideoFetch)
        return outcome

    monkeypatch.setattr(transcripts, "fetch_video", fake)
    return calls


def _captions() -> VideoFetch:
    events = [
        {"tStartMs": 0, "segs": [{"utf8": "hello"}, {"utf8": " there"}]},
        {"tStartMs": 75_000, "segs": [{"utf8": "a minute later"}]},
    ]
    return VideoFetch(
        captions=json.dumps({"events": events}),
        description="d",
        caption_format=JSON3,
        title="A Title",
        channel="A Channel",
        upload_date="2026-12-01",
    )


def test_get_fetches_once_caches_and_prints_header_and_text(
    config_file: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = _fake(monkeypatch, _captions())
    link = f"https://youtu.be/{VID}?t=5"
    assert main(["--config", str(config_file), "get", link]) == 0
    out = capsys.readouterr().out
    assert out == (
        f"# A Title | A Channel | 2026-12-01 | https://www.youtube.com/watch?v={VID}\n\n"
        "hello there\n\na minute later\n"
    )
    assert (config_file.parent / "data" / "transcripts" / f"{VID}.json").exists()

    # The second time it comes from the cache, with the same header.
    assert main(["--config", str(config_file), "get", VID, "--timestamps"]) == 0
    assert calls == [(VID, "en")]
    out = capsys.readouterr().out
    assert out.startswith("# A Title | A Channel | 2026-12-01 |")
    assert "[0:00] hello there\n\n[1:15] a minute later\n" in out


def test_get_other_language_is_cached_apart(
    config_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _fake(monkeypatch, _captions())
    assert main(["--config", str(config_file), "get", VID, "--lang", "DE"]) == 0
    assert calls == [(VID, "de")]
    cache = config_file.parent / "data" / "transcripts"
    assert (cache / f"{VID}.de.json").exists()
    assert not (cache / f"{VID}.json").exists()


def test_get_refused_stops_at_once_and_leaves_the_stop_file_alone(
    config_file: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    data = config_file.parent / "data"
    data.mkdir()
    stop = data / STOP_FILE
    stop.write_text("from the bulk run\n")
    calls = _fake(monkeypatch, RuntimeError("ERROR: HTTP Error 429: Too Many Requests"))
    assert main(["--config", str(config_file), "get", VID]) == EXIT_REFUSED
    assert len(calls) == 1  # no retry
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "rate limit or bot check" in captured.err
    assert stop.read_text() == "from the bulk run\n"
    assert not (data / "transcripts").exists()


def test_get_refused_writes_no_stop_file(
    config_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fake(monkeypatch, RuntimeError("Sign in to confirm you're not a bot"))
    assert main(["--config", str(config_file), "get", VID]) == EXIT_REFUSED
    assert not (config_file.parent / "data" / STOP_FILE).exists()


def test_get_no_captions_and_unavailable_fail_clearly(
    config_file: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _fake(monkeypatch, VideoFetch(captions=None, description="", caption_format="unknown"))
    assert main(["--config", str(config_file), "get", VID]) == 1
    assert "has no 'en' captions" in capsys.readouterr().err

    _fake(monkeypatch, RuntimeError("ERROR: [youtube] x: Private video. Sign in if granted"))
    assert main(["--config", str(config_file), "get", VID]) == 1
    assert "unavailable" in capsys.readouterr().err


def test_get_rejects_a_bad_link_without_fetching(
    config_file: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = _fake(monkeypatch, _captions())
    assert main(["--config", str(config_file), "get", "https://example.com/x"]) == EXIT_USAGE
    assert calls == []
    assert "not a YouTube video link" in capsys.readouterr().err
