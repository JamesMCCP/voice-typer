"""Deliver transcribed text to the window the user was in before clicking the bar.

`auto_paste` mode copies the text to the clipboard, brings the remembered target window
to the foreground, and sends Ctrl+V. `clipboard_only` mode just copies. The foreground
restore uses the well-known ALT-key nudge to get past Windows' SetForegroundWindow lock;
if it still misbehaves on a given setup, switch `output_mode` to clipboard_only.
"""

import logging
import time

import win32api
import win32clipboard
import win32con
import win32gui

log = logging.getLogger(__name__)

_CLIPBOARD_RETRIES = 5
_CLIPBOARD_RETRY_DELAY = 0.05
_FOCUS_SETTLE = 0.08   # let the target window come forward before pasting


def set_clipboard(text: str) -> None:
    """Put `text` on the Windows clipboard as unicode, retrying if it's briefly locked."""
    last_error: Exception | None = None
    for _ in range(_CLIPBOARD_RETRIES):
        try:
            win32clipboard.OpenClipboard()
            try:
                win32clipboard.EmptyClipboard()
                win32clipboard.SetClipboardData(win32con.CF_UNICODETEXT, text)
            finally:
                win32clipboard.CloseClipboard()
            return
        except Exception as exc:  # clipboard is a shared resource; other apps hold it
            last_error = exc
            time.sleep(_CLIPBOARD_RETRY_DELAY)
    raise RuntimeError(f"Could not set clipboard: {last_error}")


def _force_foreground(hwnd: int) -> None:
    """Bring `hwnd` to the foreground, working around the SetForegroundWindow lock."""
    try:
        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        # A stray ALT press satisfies Windows' "active app initiated this" check.
        win32api.keybd_event(win32con.VK_MENU, 0, 0, 0)
        win32api.keybd_event(win32con.VK_MENU, 0, win32con.KEYEVENTF_KEYUP, 0)
        win32gui.SetForegroundWindow(hwnd)
    except Exception as exc:
        log.warning("could not restore focus to target window: %s", exc)


def _send_ctrl_v() -> None:
    """Send a Ctrl+V keystroke to the foreground window."""
    win32api.keybd_event(win32con.VK_CONTROL, 0, 0, 0)
    win32api.keybd_event(ord("V"), 0, 0, 0)
    win32api.keybd_event(ord("V"), 0, win32con.KEYEVENTF_KEYUP, 0)
    win32api.keybd_event(win32con.VK_CONTROL, 0, win32con.KEYEVENTF_KEYUP, 0)


def deliver(text: str, target_hwnd: int | None, mode: str) -> None:
    """Send `text` to the user: clipboard always, plus auto-paste into `target_hwnd`.

    `mode` is "auto_paste" or "clipboard_only". A missing/zero target_hwnd degrades to
    clipboard-only with a warning rather than pasting into the wrong window.
    """
    if not text:
        return
    set_clipboard(text)

    if mode != "auto_paste":
        return
    if not target_hwnd:
        log.warning("no target window remembered — text left on clipboard only")
        return

    _force_foreground(target_hwnd)
    time.sleep(_FOCUS_SETTLE)
    _send_ctrl_v()
