"""Real-time (streaming) transcription via Gladia's live WebSocket API.

Flow: POST /v2/live to open a session (returns a wss URL with a token) → connect → stream
raw 16-bit PCM frames as the user speaks → on stop, send {"type":"stop_recording"} and
collect the final transcript pieces. Because Gladia transcribes while you talk, the wait
*after* you stop is just a short flush — far less than the batch upload-then-poll path.

The connection is established on a BACKGROUND thread so recording can start instantly: audio
fed in via `feed()` is queued immediately and flushed to the socket the moment it connects
(the sender thread just drains the backlog). If the connection never succeeds, `stop()`
returns an empty string and the caller falls back to a batch upload of the kept WAV — so no
audio is lost. Reuses the GladiaAuthError/GladiaError types from the batch transcriber.
"""

import json
import logging
import queue
import threading

import requests
import websocket   # websocket-client

from app.transcriber import AUTH_STATUSES, GladiaAuthError, GladiaError

log = logging.getLogger(__name__)

LIVE_INIT_URL = "https://api.gladia.io/v2/live"
INIT_TIMEOUT = 30.0       # seconds for the init POST
CONNECT_TIMEOUT = 15.0    # seconds for the websocket handshake
CONNECT_WAIT = 3.0        # how long stop() waits for an in-flight connection before giving up
SAMPLE_RATE = 16_000
_STOP = object()          # sentinel placed on the send queue to end the sender thread


class LiveSession:
    """One streaming transcription session over a Gladia live WebSocket."""

    def __init__(self, api_key: str, sample_rate: int = SAMPLE_RATE, language: str = "") -> None:
        self._api_key = api_key
        self._sample_rate = sample_rate
        self._language = language
        self._ws: websocket.WebSocket | None = None
        self._send_queue: queue.Queue = queue.Queue()
        self._finals: list[str] = []
        self._closed = threading.Event()
        self._connected = threading.Event()   # set on success OR failure (see _error)
        self._error: Exception | None = None
        self._sender: threading.Thread | None = None
        self._receiver: threading.Thread | None = None

    @property
    def error(self) -> Exception | None:
        """The connection error, if the session failed to connect (else None)."""
        return self._error

    def start(self) -> None:
        """Begin connecting in the BACKGROUND (non-blocking) so recording starts instantly.

        Audio fed in via `feed()` before the socket is ready is queued and flushed on connect.
        """
        threading.Thread(target=self._connect, daemon=True).start()

    def _connect(self) -> None:
        """Open the session and connect the socket (runs on a background thread)."""
        try:
            if not self._api_key:
                raise GladiaAuthError("No Gladia API key is set.")
            body: dict = {
                "encoding": "wav/pcm",
                "bit_depth": 16,
                "sample_rate": self._sample_rate,
                "channels": 1,
            }
            if self._language:
                body["language_config"] = {"languages": [self._language]}

            response = requests.post(
                LIVE_INIT_URL, headers={"x-gladia-key": self._api_key},
                json=body, timeout=INIT_TIMEOUT,
            )
            if response.status_code in AUTH_STATUSES:
                raise GladiaAuthError(
                    f"Gladia rejected the live session (HTTP {response.status_code}) — "
                    "the API key is invalid or out of credits."
                )
            if not (200 <= response.status_code < 300):
                raise GladiaError(
                    f"Gladia live init failed (HTTP {response.status_code}): {response.text[:300]}"
                )
            ws_url = response.json().get("url")
            if not ws_url:
                raise GladiaError(f"Gladia live init returned no url: {response.text[:300]}")

            self._ws = websocket.create_connection(
                ws_url, timeout=CONNECT_TIMEOUT, enable_multithread=True
            )
            self._receiver = threading.Thread(target=self._recv_loop, daemon=True)
            self._sender = threading.Thread(target=self._send_loop, daemon=True)
            self._receiver.start()
            self._sender.start()   # drains the backlog queue -> flushes buffered audio
            self._connected.set()
            log.info("live session connected")
        except Exception as exc:
            self._error = exc
            self._closed.set()
            self._connected.set()   # unblock any waiter; check `error` to see it failed
            log.warning("live session failed to connect: %s", exc)

    def feed(self, pcm_bytes: bytes) -> None:
        """Queue a raw PCM chunk (called from the audio callback; flushed once connected)."""
        self._send_queue.put(pcm_bytes)

    def _send_loop(self) -> None:
        while True:
            chunk = self._send_queue.get()
            if chunk is _STOP:
                return
            try:
                self._ws.send_binary(chunk)
            except Exception as exc:
                log.debug("live send stopped: %s", exc)
                return

    def _recv_loop(self) -> None:
        while True:
            try:
                raw = self._ws.recv()
            except Exception:
                break
            if not raw:
                continue
            try:
                message = json.loads(raw)
            except (ValueError, TypeError):
                continue
            if message.get("type") == "transcript":
                data = message.get("data", {})
                text = data.get("utterance", {}).get("text", "")
                if data.get("is_final") and text:
                    self._finals.append(text)
        self._closed.set()

    def stop(self, timeout: float = 15.0) -> str:
        """Flush audio, tell Gladia we're done, wait for finals, and return the transcript.

        Returns "" if the session never connected (the caller falls back to a batch upload).
        """
        self._connected.wait(timeout=CONNECT_WAIT)   # let an in-flight connection settle
        self._send_queue.put(_STOP)
        if self._ws is None or self._error is not None:
            self._close_socket()
            return ""   # never got a live socket — caller will batch-transcribe the WAV
        if self._sender is not None:
            self._sender.join(timeout=3.0)
        try:
            self._ws.send(json.dumps({"type": "stop_recording"}))
        except Exception as exc:
            log.debug("could not send stop_recording: %s", exc)
        self._closed.wait(timeout=timeout)
        self._close_socket()
        return " ".join(piece.strip() for piece in self._finals if piece.strip()).strip()

    def cancel(self) -> None:
        """Abort the session and discard everything."""
        self._send_queue.put(_STOP)
        self._finals.clear()
        self._close_socket()

    def _close_socket(self) -> None:
        if self._ws is not None:
            try:
                self._ws.close()
            except Exception:
                pass
            self._ws = None
