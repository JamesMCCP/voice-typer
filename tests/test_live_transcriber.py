"""Offline tests for the live (streaming) transcriber — init mocked, socket faked."""

import json

import pytest

from app import live_transcriber
from app.live_transcriber import LiveSession
from app.transcriber import GladiaAuthError, GladiaError


class FakeResponse:
    def __init__(self, status_code: int, payload: dict | None = None, text: str = ""):
        self.status_code = status_code
        self._payload = payload or {}
        self.text = text or str(self._payload)

    def json(self) -> dict:
        return self._payload


class FakeWS:
    """Fake websocket: replays `messages` from recv(), records sends, then closes."""

    def __init__(self, messages):
        self._messages = list(messages)
        self.sent: list[str] = []
        self.binary: list[bytes] = []
        self.closed = False

    def recv(self):
        if self._messages:
            return self._messages.pop(0)
        raise OSError("connection closed")   # ends the receive loop

    def send(self, data):
        self.sent.append(data)

    def send_binary(self, data):
        self.binary.append(data)

    def close(self):
        self.closed = True


def _transcript(text: str, is_final: bool) -> str:
    return json.dumps(
        {"type": "transcript", "data": {"is_final": is_final, "utterance": {"text": text}}}
    )


def _wire(monkeypatch, post_response, fake_ws=None):
    monkeypatch.setattr(live_transcriber.requests, "post", lambda *a, **k: post_response)
    if fake_ws is not None:
        monkeypatch.setattr(
            live_transcriber.websocket, "create_connection", lambda *a, **k: fake_ws
        )


def test_streaming_accumulates_final_utterances(monkeypatch):
    ws = FakeWS([
        _transcript("hel", is_final=False),         # partial — ignored
        _transcript("Hello there", is_final=True),
        _transcript("how are you", is_final=True),
    ])
    _wire(monkeypatch, FakeResponse(201, {"url": "wss://x/live?token=abc"}), ws)
    session = LiveSession("key")
    session.start()                                  # connects on a background thread
    session.feed(b"\x00\x01")                        # queued; flushed to the socket on connect
    assert session.stop(timeout=5) == "Hello there how are you"
    assert ws.closed is True
    assert any('"stop_recording"' in s for s in ws.sent)


def test_missing_key_fails_to_connect_and_returns_empty():
    # start() no longer blocks/raises; the failure surfaces as empty + .error after stop().
    session = LiveSession("")
    session.start()
    assert session.stop(timeout=2) == ""
    assert isinstance(session.error, GladiaAuthError)


def test_init_401_captures_auth_error(monkeypatch):
    _wire(monkeypatch, FakeResponse(401))
    session = LiveSession("key")
    session.start()
    assert session.stop(timeout=2) == ""
    assert isinstance(session.error, GladiaAuthError)


def test_init_without_url_captures_gladia_error(monkeypatch):
    _wire(monkeypatch, FakeResponse(201, {}))
    session = LiveSession("key")
    session.start()
    assert session.stop(timeout=2) == ""
    assert isinstance(session.error, GladiaError)
