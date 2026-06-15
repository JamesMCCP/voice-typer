# voice-typer

A tiny **floating voice-to-text bar** for Windows. It sits just above your taskbar — click
it, speak your brain-dump, click it again, and the transcript is pasted straight into
whatever window your cursor is in (Claude, ChatGPT, a browser, Word, anywhere).

Talking is ~3× faster than typing, so this is great for dumping thoughts into an AI chat,
drafting, or capturing ideas hands-free. Transcription is done by [Gladia.io](https://www.gladia.io/),
**streaming in real time as you talk** so the wait after you stop is minimal.

> Inspired by Nate Herk's "brain dump into your AI" workflow. Bring your own Gladia API key.

> 📹 **Demo:** record a short clip of the bar in action, save it as `docs/demo.gif`, and
> uncomment the next line to show it here.
> <!-- ![demo](docs/demo.gif) -->

---

## Features

- **Floating pill** above the taskbar — a flat "pancake" of three dots, dimmed when idle and
  fading to full on hover/use. Rounded ends, dark theme.
- **Click to record, click to stop** — text pastes where your cursor was.
- **Glowing red dot + live waveform** while recording.
- **Real-time streaming** transcription (near-instant), with an automatic **batch fallback**
  if the live connection hiccups — so you never lose a recording.
- **Hide to the system tray** (right-click → *Place in tray*) and bring it back any time.
- **Launches on login** (windowless) — set it and forget it.
- **Inline key entry** — if your Gladia key is missing/expired, the bar shows a small field
  to paste a new one (no pop-ups).

## Requirements

- **Windows 10/11**
- **Python 3.11+** ([python.org](https://www.python.org/downloads/) — tick "Add to PATH")
- A **Gladia API key** — sign up free at [app.gladia.io](https://app.gladia.io/)

## Setup

1. Download/clone this repo.
2. Double-click **`setup.bat`** (or run it from a terminal). It creates a local virtual
   environment and installs the dependencies.
3. Provide your Gladia key either way:
   - Set a `GLADIA_API_KEY` environment variable, **or**
   - Just launch the app and paste the key into the bar the first time it asks (it's saved
     to `config.yaml` for next time).
4. Launch:
   - **`voice-typer.vbs`** — silent, no console window (this is what runs at login).
   - **`start-debug.bat`** — runs with a console so you can see logs/errors while testing.

On first launch it copies `config.example.yaml` → `config.yaml` and (if `autostart: true`)
adds a shortcut to your Startup folder so it opens on every login.

## Using it

| Action | What happens |
|--------|--------------|
| **Click** the pill | Starts recording immediately (live waveform). |
| **Click** again | Stops and transcribes; text pastes where your cursor was. |
| **Spacebar** | Expands the pill (✕ + glowing record dot); spacebar again also stops. |
| **✕** | Cancels — discards the recording. |
| **Right-click** the pill | *Place in tray* (hide) or *Quit*. |
| **Right-click / double-click** the tray icon | *Play in window* (restore) or *Quit*. |

## Configuration (`config.yaml`)

| Key | Meaning |
|-----|---------|
| `gladia_api_key` | Your Gladia key. The `GLADIA_API_KEY` env var overrides it. |
| `language` | `""` = auto-detect, or an ISO code like `"en"`. |
| `transcription_mode` | `live` (stream while you talk; default) or `batch` (record-then-send). |
| `output_mode` | `auto_paste` (paste into the previous window) or `clipboard_only` (just copy). |
| `bar_gap_px` | Gap in pixels between the bar and the taskbar. |
| `idle_opacity` | `0.0`–`1.0`; pill opacity when idle (default `0.25`). |
| `autostart` | `true` self-registers a Startup shortcut; `false` removes it. |

## How it works

Audio is captured at 16 kHz mono. In **live** mode the app opens a Gladia WebSocket on a
background thread the instant you click (so the mic starts with zero delay), streams raw PCM
as you speak, and collects the final transcript pieces. On stop it pastes the result via the
clipboard (`Ctrl+V`) into the previously-focused window. If streaming fails, it falls back to
uploading the recording to Gladia's batch endpoint.

## Known limitations (honest)

- **Windows only.** It uses Win32 APIs for window focus, the tray, and positioning.
- **Paste-back can be finicky.** Restoring focus + `Ctrl+V` relies on Windows'
  `SetForegroundWindow`, which the OS sometimes blocks. If auto-paste misbehaves, set
  `output_mode: clipboard_only` and press `Ctrl+V` yourself — the text is always on the
  clipboard.
- **No mid-session crash recovery.** It relaunches at login, but won't resurrect itself if
  it crashes while you're logged in. Logs are in `_work/voice-typer.log`.

## Tests

Offline, no network or mic needed:

```
".venv\Scripts\python.exe" -m pytest -v
```

## License

MIT — see [LICENSE](LICENSE).
