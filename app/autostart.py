"""Self-register voice-typer to launch at Windows login.

Creates a shortcut in the user's Startup folder pointing at the windowless launcher
(`voice-typer.vbs`). Idempotent: checked every launch, created once. Disable by setting
`autostart: false` in config.yaml (which removes the shortcut).
"""

import logging
import os
from pathlib import Path

import win32com.client

log = logging.getLogger(__name__)

SHORTCUT_NAME = "voice-typer.lnk"
_WINDOW_STYLE_MINIMIZED = 7   # WScript shortcut: run minimized (the .vbs is hidden anyway)


def _startup_dir() -> Path:
    """Return the current user's Startup folder."""
    return (
        Path(os.environ["APPDATA"])
        / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
    )


def ensure_startup_shortcut(launcher_vbs: Path, working_dir: Path) -> Path | None:
    """Create the Startup shortcut if it's missing; return its path (or None if it exists).

    Returns the created shortcut path on first run, None if it was already present.
    """
    link_path = _startup_dir() / SHORTCUT_NAME
    if link_path.exists():
        return None
    shell = win32com.client.Dispatch("WScript.Shell")
    shortcut = shell.CreateShortcut(str(link_path))
    shortcut.TargetPath = str(launcher_vbs)
    shortcut.WorkingDirectory = str(working_dir)
    shortcut.WindowStyle = _WINDOW_STYLE_MINIMIZED
    shortcut.Description = "voice-typer — floating voice-to-text bar"
    shortcut.Save()
    log.info("registered Startup shortcut at %s", link_path)
    return link_path


def remove_startup_shortcut() -> None:
    """Remove the Startup shortcut if present (used when autostart is turned off)."""
    link_path = _startup_dir() / SHORTCUT_NAME
    if link_path.exists():
        link_path.unlink()
        log.info("removed Startup shortcut at %s", link_path)
