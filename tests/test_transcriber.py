"""Offline tests for the Gladia transcription flow (HTTP fully mocked)."""

import pytest

from app import transcriber
from app.transcriber import GladiaAuthError, GladiaError, transcribe


class FakeResponse:
    """Minimal stand-in for requests.Response."""

    def __init__(self, status_code: int, payload: dict | None = None, text: str = ""):
        self.status_code = status_code
        self._payload = payload or {}
        self.text = text or str(self._payload)

    def json(self) -> dict:
        return self._payload


@pytest.fixture
def wav(tmp_path):
    """A real (tiny, fake) file so _upload can open it."""
    path = tmp_path / "rec.wav"
    path.write_bytes(b"RIFFfake")
    return path


def _install(monkeypatch, post_responses, get_response):
    """Wire fake post (by call order) and a single get response onto transcriber.requests."""
    calls = {"post": 0}

    def fake_post(url, **kwargs):
        response = post_responses[calls["post"]]
        calls["post"] += 1
        return response

    def fake_get(url, **kwargs):
        return get_response

    monkeypatch.setattr(transcriber.requests, "post", fake_post)
    monkeypatch.setattr(transcriber.requests, "get", fake_get)
    monkeypatch.setattr(transcriber.time, "sleep", lambda _s: None)


def test_happy_path(monkeypatch, wav):
    _install(
        monkeypatch,
        post_responses=[
            FakeResponse(200, {"audio_url": "https://x/audio"}),
            FakeResponse(200, {"id": "job1", "result_url": "https://x/result/job1"}),
        ],
        get_response=FakeResponse(
            200,
            {"status": "done", "result": {"transcription": {"full_transcript": "hello world"}}},
        ),
    )
    assert transcribe(wav, "key") == "hello world"


def test_missing_key_raises_auth_error(wav):
    with pytest.raises(GladiaAuthError):
        transcribe(wav, "")


def test_upload_401_raises_auth_error(monkeypatch, wav):
    _install(monkeypatch, post_responses=[FakeResponse(401)], get_response=FakeResponse(200))
    with pytest.raises(GladiaAuthError):
        transcribe(wav, "key")


def test_create_402_raises_auth_error(monkeypatch, wav):
    _install(
        monkeypatch,
        post_responses=[
            FakeResponse(200, {"audio_url": "https://x/audio"}),
            FakeResponse(402),
        ],
        get_response=FakeResponse(200),
    )
    with pytest.raises(GladiaAuthError):
        transcribe(wav, "key")


def test_poll_error_status_raises_gladia_error(monkeypatch, wav):
    _install(
        monkeypatch,
        post_responses=[
            FakeResponse(200, {"audio_url": "https://x/audio"}),
            FakeResponse(200, {"id": "job1"}),
        ],
        get_response=FakeResponse(200, {"status": "error", "error": "bad audio"}),
    )
    with pytest.raises(GladiaError):
        transcribe(wav, "key")


def test_timeout_raises_gladia_error(monkeypatch, wav):
    _install(
        monkeypatch,
        post_responses=[
            FakeResponse(200, {"audio_url": "https://x/audio"}),
            FakeResponse(200, {"id": "job1"}),
        ],
        get_response=FakeResponse(200, {"status": "processing"}),
    )
    with pytest.raises(GladiaError):
        transcribe(wav, "key", poll_interval=0.0, timeout=0.0)
