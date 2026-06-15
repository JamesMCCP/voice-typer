"""voice-typer entrypoint.

Ensures config.yaml exists, sets up logging, self-registers (or removes) the Startup
shortcut per the `autostart` flag, then runs the floating bar's Tk mainloop. Launched
windowless at login via voice-typer.vbs; can also be run directly with `python run.py`.
"""

import logging
import shutil
from pathlib import Path

import yaml

TOOL_ROOT = Path(__file__).resolve().parent
CONFIG_PATH = TOOL_ROOT / "config.yaml"
EXAMPLE_CONFIG_PATH = TOOL_ROOT / "config.example.yaml"
LAUNCHER_VBS = TOOL_ROOT / "voice-typer.vbs"
WORK_DIR = TOOL_ROOT / "_work"
LOG_PATH = WORK_DIR / "voice-typer.log"

log = logging.getLogger("voice-typer")


def setup_logging() -> None:
    """Log to a rolling file in _work (pythonw has no console to print to)."""
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[
            logging.FileHandler(LOG_PATH, encoding="utf-8"),
            logging.StreamHandler(),  # harmless under pythonw, useful under python
        ],
    )


def load_config() -> dict:
    """Load config.yaml, creating it from the committed example on first run."""
    if not CONFIG_PATH.exists():
        if not EXAMPLE_CONFIG_PATH.exists():
            raise FileNotFoundError(
                f"Neither config.yaml nor config.example.yaml found in {TOOL_ROOT}."
            )
        shutil.copyfile(EXAMPLE_CONFIG_PATH, CONFIG_PATH)
        log.info("created config.yaml from config.example.yaml")
    with open(CONFIG_PATH, encoding="utf-8") as handle:
        return yaml.safe_load(handle) or {}


def apply_autostart(config: dict) -> None:
    """Register or remove the Startup shortcut based on the `autostart` flag."""
    from app import autostart  # imported here so tests/CLI don't need pywin32 COM

    if config.get("autostart", True):
        autostart.ensure_startup_shortcut(LAUNCHER_VBS, TOOL_ROOT)
    else:
        autostart.remove_startup_shortcut()


def main() -> None:
    """Set everything up and run the bar."""
    setup_logging()
    try:
        config = load_config()
        try:
            apply_autostart(config)
        except Exception:
            log.exception("autostart registration failed (non-fatal)")

        from app.widget import VoiceBar  # imported late so logging is configured first

        VoiceBar(config, CONFIG_PATH, TOOL_ROOT).mainloop()
    except Exception:
        log.exception("voice-typer crashed")
        raise


if __name__ == "__main__":
    main()
