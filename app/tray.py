"""System-tray icon for voice-typer — hide the floating bar into the tray.

Uses pystray + Pillow. The icon is a rounded square in the app's purple with three dots on
a diagonal, so it stands out from the monochrome Windows tray glyphs. Right-click (or
double-click) → 'Play in window' restores the bar; 'Quit' exits. The pystray loop runs on
its own daemon thread; menu callbacks marshal back to the Tk thread via the supplied
callbacks (which themselves use `self.after`).
"""

import threading
from typing import Callable

import pystray
from PIL import Image, ImageDraw

ICON_BG = (138, 138, 255, 255)   # WAVE purple — distinct from the mono Windows tray
DOT_COLOR = (27, 27, 31, 255)    # dark dots (matches the pill BG)


def make_icon_image(size: int = 64) -> Image.Image:
    """Draw the tray icon: a rounded purple square with three diagonal dots."""
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    pad = size // 10
    draw.rounded_rectangle(
        [pad, pad, size - pad, size - pad], radius=size // 5, fill=ICON_BG
    )
    dot_r = size // 12
    for fraction in (0.35, 0.5, 0.65):   # top-left → bottom-right diagonal
        cx = cy = size * fraction
        draw.ellipse([cx - dot_r, cy - dot_r, cx + dot_r, cy + dot_r], fill=DOT_COLOR)
    return image


class TrayController:
    """Owns the pystray icon lifecycle on a background thread."""

    def __init__(self, on_restore: Callable[[], None], on_quit: Callable[[], None]) -> None:
        self._on_restore = on_restore
        self._on_quit = on_quit
        self._icon: pystray.Icon | None = None

    def show(self) -> None:
        """Create and run the tray icon (no-op if already shown)."""
        if self._icon is not None:
            return
        menu = pystray.Menu(
            pystray.MenuItem("Play in window", self._restore, default=True),
            pystray.MenuItem("Quit", self._quit),
        )
        self._icon = pystray.Icon("voice-typer", make_icon_image(), "voice-typer", menu)
        threading.Thread(target=self._icon.run, daemon=True).start()

    def hide(self) -> None:
        """Stop and remove the tray icon."""
        if self._icon is not None:
            self._icon.stop()
            self._icon = None

    def _restore(self, _icon, _item) -> None:
        self.hide()
        self._on_restore()

    def _quit(self, _icon, _item) -> None:
        self.hide()
        self._on_quit()
