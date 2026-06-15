"""Transcribe a WAV file with Gladia's pre-recorded (batch) API.

Three calls: upload the file, create a pre-recorded job, poll until done. A 401/402/403
(bad key or out of credits) raises GladiaAuthError so the UI can show the inline
'paste a new key' field; anything else raises GladiaError. Network/HTTP only — no audio
or GUI imports, so this module is unit-testable offline by mocking `requests`.
"""

import logging
import time
from pathlib import Path

import requests

log = logging.getLogger(__name__)

BASE_URL = "https://api.gladia.io/v2"
UPLOAD_URL = f"{BASE_URL}/upload"
PRERECORDED_URL = f"{BASE_URL}/pre-recorded"

# HTTP statuses that mean "your key/credit is the problem", not a transient fault.
AUTH_STATUSES = (401, 402, 403)

DEFAULT_POLL_INTERVAL = 0.3   # seconds between status polls (kept low to cut perceived lag)
DEFAULT_TIMEOUT = 120.0       # seconds before we give up waiting for a result
REQUEST_TIMEOUT = 60.0        # per-HTTP-call socket timeout


class GladiaError(Exception):
    """Any failure talking to Gladia that isn't a key/credit problem."""


class GladiaAuthError(GladiaError):
    """Gladia rejected the request for key or credit reasons (401/402/403)."""


def _check_auth(response: requests.Response, where: str) -> None:
    """Raise GladiaAuthError on a key/credit status, GladiaError on any other non-2xx."""
    if response.status_code in AUTH_STATUSES:
        raise GladiaAuthError(
            f"Gladia rejected the {where} request (HTTP {response.status_code}) — "
            "the API key is invalid or out of credits."
        )
    if not (200 <= response.status_code < 300):
        raise GladiaError(
            f"Gladia {where} failed (HTTP {response.status_code}): {response.text[:300]}"
        )


def _upload(wav_path: Path, headers: dict) -> str:
    """Upload the WAV and return the audio_url Gladia assigns it."""
    with open(wav_path, "rb") as handle:
        files = {"audio": (wav_path.name, handle, "audio/wav")}
        response = requests.post(
            UPLOAD_URL, headers=headers, files=files, timeout=REQUEST_TIMEOUT
        )
    _check_auth(response, "upload")
    audio_url = response.json().get("audio_url")
    if not audio_url:
        raise GladiaError(f"Gladia upload returned no audio_url: {response.text[:300]}")
    return audio_url


def _create_job(audio_url: str, language: str, headers: dict) -> str:
    """Create a pre-recorded transcription job and return the URL to poll for its result."""
    payload: dict = {"audio_url": audio_url}
    if language:
        payload["language_config"] = {"languages": [language]}
    response = requests.post(
        PRERECORDED_URL,
        headers={**headers, "Content-Type": "application/json"},
        json=payload,
        timeout=REQUEST_TIMEOUT,
    )
    _check_auth(response, "create-job")
    body = response.json()
    result_url = body.get("result_url")
    job_id = body.get("id")
    if not result_url and not job_id:
        raise GladiaError(f"Gladia create-job returned no id: {response.text[:300]}")
    return result_url or f"{PRERECORDED_URL}/{job_id}"


def _poll(result_url: str, headers: dict, poll_interval: float, timeout: float) -> str:
    """Poll the job until it is done and return the full transcript text."""
    deadline = time.monotonic() + timeout
    while True:
        response = requests.get(result_url, headers=headers, timeout=REQUEST_TIMEOUT)
        _check_auth(response, "poll")
        body = response.json()
        status = body.get("status")

        if status == "done":
            try:
                return body["result"]["transcription"]["full_transcript"]
            except (KeyError, TypeError) as exc:
                raise GladiaError(f"Gladia result missing transcript: {exc}") from exc
        if status == "error":
            detail = body.get("error") or body.get("error_code") or "unknown error"
            raise GladiaError(f"Gladia could not transcribe the audio: {detail}")

        if time.monotonic() >= deadline:
            raise GladiaError(
                f"Gladia did not finish within {timeout:.0f}s (last status: {status})."
            )
        time.sleep(poll_interval)


def transcribe(
    wav_path: Path,
    api_key: str,
    language: str = "",
    *,
    poll_interval: float = DEFAULT_POLL_INTERVAL,
    timeout: float = DEFAULT_TIMEOUT,
) -> str:
    """Transcribe `wav_path` and return the transcript text.

    Raises GladiaAuthError if the key is missing/invalid/out of credits (so the UI can
    prompt for a new key and retry the same WAV), or GladiaError on any other failure.
    """
    if not api_key:
        raise GladiaAuthError("No Gladia API key is set.")
    if not wav_path.exists():
        raise GladiaError(f"Recording not found: {wav_path}")

    headers = {"x-gladia-key": api_key}
    log.info("Uploading %s to Gladia", wav_path.name)
    audio_url = _upload(wav_path, headers)
    log.info("Creating transcription job")
    result_url = _create_job(audio_url, language, headers)
    log.info("Polling for transcript")
    transcript = _poll(result_url, headers, poll_interval, timeout)
    log.info("Transcript received (%d chars)", len(transcript))
    return transcript.strip()
