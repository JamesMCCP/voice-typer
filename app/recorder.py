"""Microphone capture for voice-typer.

Records 16 kHz mono int16 audio (what Gladia wants) into memory while the user speaks,
exposes a live 0..1 level for the waveform animation, and writes a WAV on stop. Audio
data never leaves memory until written to the tool's `_work` dir.
"""

import logging
import wave
from pathlib import Path

import numpy as np
import sounddevice as sd

log = logging.getLogger(__name__)

SAMPLE_RATE = 16_000   # Gladia handles 16 kHz mono fine; keeps files small
CHANNELS = 1
SAMPLE_WIDTH = 2       # int16 = 2 bytes
# Divisor turning int16 RMS into a roughly 0..1 meter. Normal speech RMS sits a few
# thousand; this maps that to most of the bar without clipping quiet rooms to zero.
_LEVEL_DIVISOR = 3000.0


class RecorderError(Exception):
    """Raised when capture fails or produced no audio."""


class Recorder:
    """Captures mic audio into memory and writes it out as a WAV file."""

    def __init__(self) -> None:
        self._frames: list[np.ndarray] = []
        self._stream: sd.InputStream | None = None
        self._level: float = 0.0
        self._on_chunk = None   # optional callback(pcm_bytes) for live streaming

    def _callback(self, indata: np.ndarray, frames: int, time_info, status) -> None:
        """sounddevice callback: stash the chunk, stream it (if live), update the level."""
        if status:
            log.debug("audio status: %s", status)
        self._frames.append(indata.copy())
        if self._on_chunk is not None:
            try:
                self._on_chunk(indata.tobytes())   # raw little-endian int16 PCM
            except Exception as exc:
                log.debug("on_chunk failed: %s", exc)
        if indata.size:
            rms = float(np.sqrt(np.mean(indata.astype(np.float32) ** 2)))
            self._level = min(1.0, rms / _LEVEL_DIVISOR)

    def start(self, on_chunk=None) -> None:
        """Open the mic and begin capturing. Safe to call after a previous stop/cancel.

        If `on_chunk` is given, each captured PCM chunk is also passed to it (used to stream
        audio to Gladia's live API). We still keep the frames in memory so a WAV can be
        written for the batch fallback.
        """
        self._frames = []
        self._level = 0.0
        self._on_chunk = on_chunk
        self._stream = sd.InputStream(
            samplerate=SAMPLE_RATE,
            channels=CHANNELS,
            dtype="int16",
            callback=self._callback,
        )
        self._stream.start()
        log.info("recording started")

    def stop(self, out_path: Path) -> Path:
        """Stop capturing, write the WAV to `out_path`, and return it.

        Raises RecorderError if nothing was captured.
        """
        self._close()
        if not self._frames:
            raise RecorderError("No audio was captured.")
        audio = np.concatenate(self._frames, axis=0)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(out_path), "wb") as wav:
            wav.setnchannels(CHANNELS)
            wav.setsampwidth(SAMPLE_WIDTH)
            wav.setframerate(SAMPLE_RATE)
            wav.writeframes(audio.tobytes())
        log.info("recording written to %s (%.1fs)", out_path.name, len(audio) / SAMPLE_RATE)
        return out_path

    def cancel(self) -> None:
        """Stop capturing and discard the audio."""
        self._close()
        self._frames = []
        self._level = 0.0
        log.info("recording cancelled")

    def _close(self) -> None:
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None

    @property
    def level(self) -> float:
        """Latest mic level, 0.0 (silence) .. 1.0 (loud), for the waveform meter."""
        return self._level
