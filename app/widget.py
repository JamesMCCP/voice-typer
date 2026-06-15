"""The floating voice-typer bar: a small rounded "pancake" pill above the taskbar.

Rounded ends are faked with Tk's `-transparentcolor`: the pill is drawn on a canvas and
the window's corner pixels (a key colour) are made transparent, so only the stadium pill
shows. State machine:

    idle  --click-->  rec_compact (records immediately, waveform)
          rec_compact --space/click--> rec_expanded (taller; ✕ + red dot revealed)
          rec_expanded --space / red dot--> transcribing --> paste --> idle
          ✕ cancels;  a key-error state shows an inline field to paste a fresh Gladia key.

Tk runs on the main thread; the Gladia call runs on a worker thread and marshals its
result back with `self.after`. The remembered "target window" (where text gets pasted) is
tracked by polling the Windows foreground window so it survives clicking the bar.
"""

import logging
import math
import random
import threading
import tkinter as tk
from collections import deque
from pathlib import Path

import win32api
import win32gui

from app import keystore, output
from app.recorder import Recorder, RecorderError
from app.transcriber import GladiaAuthError, GladiaError, transcribe

log = logging.getLogger(__name__)

# --- states -----------------------------------------------------------------
IDLE = "idle"
REC_COMPACT = "rec_compact"
REC_EXPANDED = "rec_expanded"
TRANSCRIBING = "transcribing"
KEY_ERROR = "key_error"
ERROR = "error"

# --- palette ----------------------------------------------------------------
TRANSPARENT_KEY = "#000001"  # near-black key colour -> transparent window pixels
BG = "#1b1b1f"               # pill fill
FG = "#e6e6e6"
MUTED = "#9a9aa2"
ACCENT = "#e5484d"           # red record/stop dot
WAVE = "#8a8aff"             # waveform bars
FIELD_BG = "#2a2a30"

# --- geometry (width, height) per state -------------------------------------
SIZES = {
    IDLE: (78, 18),
    REC_COMPACT: (140, 24),
    REC_EXPANDED: (188, 48),
    TRANSCRIBING: (150, 24),
    KEY_ERROR: (330, 48),
    ERROR: (230, 28),
}
TINY_FONT = ("Segoe UI", 8)
SMALL_FONT = ("Segoe UI", 9)
FONT = ("Segoe UI", 10)

# --- animation --------------------------------------------------------------
NUM_BARS = 18
WAVE_TICK_MS = 40
SPINNER_TICK_MS = 280
TARGET_POLL_MS = 250
ERROR_HOLD_MS = 2500
WORK_DIRNAME = "_work"
RECORDING_FILENAME = "last_recording.wav"


class VoiceBar(tk.Tk):
    """The floating rounded bar and its state machine."""

    def __init__(self, config: dict, config_path: Path, tool_root: Path) -> None:
        super().__init__()
        self._config = config
        self._config_path = config_path
        self._wav_path = tool_root / WORK_DIRNAME / RECORDING_FILENAME
        self._output_mode = str(config.get("output_mode", "auto_paste"))
        self._mode = str(config.get("transcription_mode", "live"))   # live | batch
        self._language = str(config.get("language", "") or "")
        self._gap = int(config.get("bar_gap_px", 8))
        self._idle_opacity = float(config.get("idle_opacity", 0.25))
        self._api_key = keystore.resolve_key(config)

        self._recorder = Recorder()
        self._state = IDLE
        self._target_hwnd: int | None = None
        self._own_hwnd: int | None = None
        self._wave_levels: deque[float] = deque([0.0] * NUM_BARS, maxlen=NUM_BARS)
        self._spinner_phase = 0
        self._glow_phase = 0
        self._hover = False
        self._fade_target = 1.0
        self._tray = None           # lazily created TrayController when hidden to the tray
        self._live_session = None   # active LiveSession while streaming (live mode)
        self._error_msg = ""
        self._run_token = 0   # bumps on cancel so stale worker results are ignored

        self._build_window()
        self._render()
        self.after(TARGET_POLL_MS, self._poll_target_window)

    # --- window plumbing ----------------------------------------------------
    def _build_window(self) -> None:
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(bg=TRANSPARENT_KEY)
        self.attributes("-transparentcolor", TRANSPARENT_KEY)
        self._canvas = tk.Canvas(self, bg=TRANSPARENT_KEY, highlightthickness=0, bd=0)
        self._canvas.pack(fill="both", expand=True)
        self._canvas.bind("<Button-1>", self._on_click)
        self._canvas.bind("<Button-3>", self._show_context_menu)
        self._canvas.bind("<Enter>", self._on_enter)
        self._canvas.bind("<Leave>", self._on_leave)
        self.bind("<space>", self._on_space)
        self.bind("<Escape>", lambda _e: self._cancel())

    def _position(self, width: int, height: int) -> None:
        """Centre the pill horizontally and sit it `gap` px above the taskbar."""
        try:
            monitor = win32api.MonitorFromPoint((0, 0))
            left, top, right, bottom = win32api.GetMonitorInfo(monitor)["Work"]
        except Exception:
            left, top = 0, 0
            right = self.winfo_screenwidth()
            bottom = self.winfo_screenheight()
        x = (left + right) // 2 - width // 2
        y = bottom - height - self._gap
        self.geometry(f"{width}x{height}+{x}+{y}")

    def _own_window_handle(self) -> int:
        """Our top-level HWND (climb past Tk's wrapper windows)."""
        hwnd = self.winfo_id()
        parent = win32gui.GetParent(hwnd)
        while parent:
            hwnd = parent
            parent = win32gui.GetParent(hwnd)
        return hwnd

    def _poll_target_window(self) -> None:
        """Remember the last real foreground window so we can paste back into it."""
        try:
            if self._own_hwnd is None:
                self._own_hwnd = self._own_window_handle()
            foreground = win32gui.GetForegroundWindow()
            if foreground and foreground != self._own_hwnd:
                self._target_hwnd = foreground
        except Exception as exc:
            log.debug("target poll failed: %s", exc)
        self.after(TARGET_POLL_MS, self._poll_target_window)

    # --- drawing primitives -------------------------------------------------
    def _draw_pill(self, width: int, height: int, fill: str = BG) -> None:
        """Draw a stadium (fully rounded ends) filling the canvas."""
        radius = height / 2
        canvas = self._canvas
        canvas.create_oval(0, 0, height, height, fill=fill, outline=fill, tags="pill")
        canvas.create_oval(width - height, 0, width, height, fill=fill, outline=fill, tags="pill")
        canvas.create_rectangle(radius, 0, width - radius, height, fill=fill, outline=fill, tags="pill")

    def _draw_wave(self, x0: float, x1: float, ymid: float, max_h: float) -> None:
        """Draw the scrolling waveform meter between x0 and x1."""
        slot = (x1 - x0) / NUM_BARS
        for index, value in enumerate(self._wave_levels):
            jitter = random.uniform(0.0, 0.12) if value > 0.02 else 0.0
            bar_h = max(2.0, min(1.0, value + jitter) * max_h)
            cx = x0 + index * slot + slot / 2
            self._canvas.create_line(
                cx, ymid - bar_h / 2, cx, ymid + bar_h / 2,
                fill=WAVE, width=2, capstyle="round",
            )

    # --- rendering ----------------------------------------------------------
    def _render(self) -> None:
        """Resize, reposition, and redraw the pill for the current state."""
        width, height = SIZES[self._state]
        self._position(width, height)
        # Dim the pill when idle and not hovered; full opacity on hover or while in use.
        target = self._idle_opacity if (self._state == IDLE and not self._hover) else 1.0
        self._fade_target = target
        self.attributes("-alpha", target)
        self._canvas.configure(width=width, height=height)
        self._canvas.delete("all")
        self._draw_pill(width, height)
        {
            IDLE: self._draw_idle,
            REC_COMPACT: self._draw_recording,
            REC_EXPANDED: self._draw_recording,
            TRANSCRIBING: self._draw_transcribing,
            KEY_ERROR: self._draw_key_error,
            ERROR: self._draw_error,
        }[self._state](width, height)

    def _draw_idle(self, width: int, height: int) -> None:
        self._canvas.create_text(
            width / 2, height / 2 - 1, text="• • •", fill=MUTED, font=SMALL_FONT, tags="pill"
        )

    def _draw_recording(self, width: int, height: int) -> None:
        if self._state == REC_EXPANDED:
            # ✕ cancels on the left; the red dot is a glowing recording indicator (not a
            # button — click anywhere on the pill, or press space, to stop & transcribe).
            self._canvas.create_text(
                14, height / 2, text="✕", fill=MUTED, font=FONT, tags="btnx"
            )
            self._draw_glow_dot(width - 16, height / 2, 5)
            self._draw_wave(28, width - 30, height / 2, height - 14)
        else:
            self._draw_wave(10, width - 10, height / 2, height - 8)

    def _draw_glow_dot(self, cx: float, cy: float, base_r: float) -> None:
        """Draw the red recording dot with a soft pulsing halo (opaque rings simulate glow)."""
        pulse = (math.sin(self._glow_phase * 0.25) + 1) / 2   # 0..1, ~1s period
        halo_r = base_r + 2 + pulse * 4
        mid_r = base_r + 1 + pulse * 1.5
        self._canvas.create_oval(
            cx - halo_r, cy - halo_r, cx + halo_r, cy + halo_r,
            fill=self._blend(BG, ACCENT, 0.35), outline="",
        )
        self._canvas.create_oval(
            cx - mid_r, cy - mid_r, cx + mid_r, cy + mid_r,
            fill=self._blend(BG, ACCENT, 0.7), outline="",
        )
        self._canvas.create_oval(
            cx - base_r, cy - base_r, cx + base_r, cy + base_r,
            fill=ACCENT, outline="",
        )

    def _blend(self, color_a: str, color_b: str, ratio: float) -> str:
        """Blend two #rrggbb colours; ratio 0 = color_a, 1 = color_b."""
        a = self.winfo_rgb(color_a)
        b = self.winfo_rgb(color_b)
        mixed = tuple(int((a[i] + (b[i] - a[i]) * ratio) / 256) for i in range(3))
        return f"#{mixed[0]:02x}{mixed[1]:02x}{mixed[2]:02x}"

    def _draw_transcribing(self, width: int, height: int) -> None:
        dots = "." * (self._spinner_phase + 1)
        self._canvas.create_text(
            width / 2, height / 2, text="transcribing" + dots,
            fill=MUTED, font=TINY_FONT, anchor="center", tags="pill",
        )

    def _draw_error(self, width: int, height: int) -> None:
        self._canvas.create_text(
            width / 2, height / 2, text=self._error_msg, fill=ACCENT, font=TINY_FONT, tags="pill"
        )

    def _draw_key_error(self, width: int, height: int) -> None:
        self._canvas.create_text(
            12, height / 2, text="key:", fill=ACCENT, font=SMALL_FONT, anchor="w", tags="pill"
        )
        self._key_entry = tk.Entry(
            self._canvas, bg=FIELD_BG, fg=FG, insertbackground=FG,
            relief="flat", font=SMALL_FONT,
        )
        self._key_entry.bind("<Return>", lambda _e: self._save_key())
        self._canvas.create_window(
            44, height / 2, window=self._key_entry, anchor="w", width=width - 100, height=24
        )
        self._canvas.create_text(
            width - 28, height / 2, text="Save", fill=WAVE, font=SMALL_FONT, tags="btnsave"
        )
        self.after(60, lambda: (self._key_entry.focus_set(), self._key_entry.focus_force()))

    # --- animations ---------------------------------------------------------
    def _animate_wave(self) -> None:
        if self._state not in (REC_COMPACT, REC_EXPANDED):
            return
        self._wave_levels.append(self._recorder.level)
        self._glow_phase += 1
        self._render()
        self.after(WAVE_TICK_MS, self._animate_wave)

    def _animate_spinner(self) -> None:
        if self._state != TRANSCRIBING:
            return
        self._spinner_phase = (self._spinner_phase + 1) % 4
        self._render()
        self.after(SPINNER_TICK_MS, self._animate_spinner)

    # --- input dispatch -----------------------------------------------------
    def _on_click(self, _event) -> None:
        item = self._canvas.find_withtag("current")
        tags = self._canvas.gettags(item) if item else ()
        if "btnx" in tags:
            self._cancel()
        elif "btnsave" in tags:
            self._save_key()
        else:
            self._on_pill_click()

    def _on_pill_click(self) -> None:
        if self._state == IDLE:
            self._start_recording()
        elif self._state in (REC_COMPACT, REC_EXPANDED):
            self._stop_and_transcribe()   # a second click stops & submits

    def _on_enter(self, _event) -> None:
        self._hover = True
        if self._state == IDLE:
            self._start_fade(1.0)

    def _on_leave(self, _event) -> None:
        self._hover = False
        if self._state == IDLE:
            self._start_fade(self._idle_opacity)

    def _start_fade(self, target: float) -> None:
        self._fade_target = target
        self._fade_step()

    def _fade_step(self) -> None:
        """Step the window opacity toward `self._fade_target` (a newer target aborts this)."""
        target = self._fade_target
        try:
            current = float(self.attributes("-alpha"))
        except Exception:
            current = target
        if abs(current - target) <= 0.12:
            self.attributes("-alpha", target)
            return
        self.attributes("-alpha", current + (0.12 if target > current else -0.12))
        self.after(16, self._fade_step)

    # --- tray / window toggle ----------------------------------------------
    def _show_context_menu(self, event) -> None:
        """Right-click menu on the bar: hide to tray, or quit."""
        menu = tk.Menu(self, tearoff=0)
        menu.add_command(label="Place in tray", command=self._place_in_tray)
        menu.add_separator()
        menu.add_command(label="Quit", command=self._quit)
        menu.tk_popup(event.x_root, event.y_root)

    def _place_in_tray(self) -> None:
        """Hide the floating bar and show the tray icon instead."""
        from app.tray import TrayController   # lazy: pystray/Pillow only needed here

        if self._tray is None:
            self._tray = TrayController(
                on_restore=lambda: self.after(0, self._show_window),
                on_quit=lambda: self.after(0, self._quit),
            )
        self.withdraw()
        self._tray.show()

    def _show_window(self) -> None:
        """Restore the floating bar from the tray ('Play in window')."""
        if self._tray is not None:
            self._tray.hide()
        self.deiconify()
        self.attributes("-topmost", True)
        self._set_state(IDLE)

    def _quit(self) -> None:
        """Exit the app cleanly from either the window or the tray menu."""
        if self._tray is not None:
            self._tray.hide()
        self._end_live_session()
        try:
            self._recorder.cancel()
        except Exception:
            pass
        self.destroy()

    def _on_space(self, _event) -> None:
        if self._state == REC_COMPACT:
            self._set_state(REC_EXPANDED)
        elif self._state == REC_EXPANDED:
            self._stop_and_transcribe()

    # --- state transitions --------------------------------------------------
    def _set_state(self, state: str) -> None:
        self._state = state
        self._render()
        if state in (REC_COMPACT, REC_EXPANDED):
            self._animate_wave()
        elif state == TRANSCRIBING:
            self._spinner_phase = 0
            self._animate_spinner()

    def _to_idle(self) -> None:
        self._set_state(IDLE)

    # --- actions ------------------------------------------------------------
    def _start_recording(self) -> None:
        on_chunk = None
        if self._mode == "live":
            from app import live_transcriber   # lazy: websocket only needed for live mode
            # Connect in the background so the mic opens instantly; audio is buffered and
            # flushed to the socket once connected. A failed connect falls back to batch on
            # stop (the WAV is always kept), so no audio is lost and the key prompt still
            # appears if there's no valid key.
            self._live_session = live_transcriber.LiveSession(
                self._api_key, language=self._language
            )
            self._live_session.start()
            on_chunk = self._live_session.feed
        try:
            self._recorder.start(on_chunk=on_chunk)
        except Exception as exc:
            log.exception("could not start recording")
            self._end_live_session()
            self._flash_error(f"Mic error: {exc}")
            return
        self.focus_force()   # so spacebar reaches us, not the target window
        self._set_state(REC_COMPACT)

    def _stop_and_transcribe(self) -> None:
        try:
            self._recorder.stop(self._wav_path)
        except RecorderError as exc:
            log.warning("nothing recorded: %s", exc)
            self._end_live_session()
            self._to_idle()
            return
        except Exception as exc:
            log.exception("recording stop failed")
            self._end_live_session()
            self._flash_error(f"Recording error: {exc}")
            return
        self._set_state(TRANSCRIBING)
        if self._live_session is not None:
            self._finish_live()
        else:
            self._run_transcription(self._batch_transcribe)

    def _cancel(self) -> None:
        self._run_token += 1   # invalidate any in-flight worker result
        self._end_live_session()
        try:
            self._recorder.cancel()
        except Exception:
            pass
        self._to_idle()

    def _end_live_session(self) -> None:
        """Cancel and drop any active live session (used on cancel/error paths)."""
        if self._live_session is not None:
            try:
                self._live_session.cancel()
            except Exception:
                pass
            self._live_session = None

    # --- transcription worker ----------------------------------------------
    def _batch_transcribe(self) -> str:
        """Upload the kept WAV and return its transcript (batch path / live fallback)."""
        return transcribe(self._wav_path, self._api_key, self._language)

    def _finish_live(self) -> None:
        """Finish the live session on a worker thread; fall back to batch if it yields nothing."""
        session = self._live_session
        self._live_session = None

        def produce() -> str:
            text = session.stop()
            if not text:
                log.info("live transcript empty; falling back to batch upload")
                text = self._batch_transcribe()
            return text

        self._run_transcription(produce)

    def _run_transcription(self, produce_text) -> None:
        """Run `produce_text()` off the UI thread; marshal the result back via `after`.

        Note the `e=exc` default-arg capture: an `except ... as exc` name is cleared at the
        end of the block, so a deferred lambda must bind the value now, not read it later.
        """
        self._run_token += 1
        token = self._run_token

        def worker() -> None:
            try:
                text = produce_text()
                self.after(0, lambda t=text: self._on_transcribed(token, t))
            except GladiaAuthError as exc:
                self.after(0, lambda e=exc: self._on_auth_error(token, e))
            except GladiaError as exc:
                self.after(0, lambda e=exc: self._on_transcribe_error(token, e))
            except Exception as exc:   # never let the worker die silently
                self.after(0, lambda e=exc: self._on_transcribe_error(token, e))

        threading.Thread(target=worker, daemon=True).start()

    def _on_transcribed(self, token: int, text: str) -> None:
        if token != self._run_token:
            return   # cancelled or superseded
        if not text:
            self._flash_error("Empty transcript")
            return
        try:
            output.deliver(text, self._target_hwnd, self._output_mode)
        except Exception as exc:
            log.exception("delivery failed")
            self._flash_error(f"Paste failed: {exc}")
            return
        self._to_idle()

    def _on_auth_error(self, token: int, exc: Exception) -> None:
        if token != self._run_token:
            return
        log.warning("gladia auth/credit error: %s", exc)
        self._set_state(KEY_ERROR)

    def _on_transcribe_error(self, token: int, exc: Exception) -> None:
        if token != self._run_token:
            return
        log.error("transcription failed: %s", exc)
        self._flash_error("Transcription failed")

    # --- key renewal --------------------------------------------------------
    def _save_key(self) -> None:
        key = self._key_entry.get().strip()
        if not key:
            return
        keystore.write_key(self._config_path, key)
        self._api_key = key
        log.info("new Gladia key saved; retrying the kept recording")
        if self._wav_path.exists():
            self._set_state(TRANSCRIBING)
            self._run_transcription(self._batch_transcribe)
        else:
            self._to_idle()

    # --- transient error feedback ------------------------------------------
    def _flash_error(self, message: str) -> None:
        """Briefly show an error in the pill, then return to idle."""
        self._error_msg = message
        self._set_state(ERROR)
        self.after(ERROR_HOLD_MS, self._to_idle)
