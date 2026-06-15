"""Resolve and persist the Gladia API key.

Precedence on read: the GLADIA_API_KEY environment variable wins; otherwise the
`gladia_api_key` value from config.yaml is used. Writing a key (after the user pastes a
fresh one into the bar) edits config.yaml line-by-line so the file's comments survive.
"""

import os
import re
from pathlib import Path

ENV_VAR = "GLADIA_API_KEY"
CONFIG_KEY = "gladia_api_key"

# Matches the `gladia_api_key: ...` line (with optional leading spaces and inline comment).
_KEY_LINE = re.compile(r"^(\s*)" + re.escape(CONFIG_KEY) + r"\s*:.*$", re.MULTILINE)


def resolve_key(config: dict) -> str:
    """Return the Gladia API key, env var first, then config.yaml.

    Returns an empty string if no key is set anywhere (the caller surfaces the
    inline 'paste a key' field on the first failed transcription).
    """
    env_key = os.environ.get(ENV_VAR, "").strip()
    if env_key:
        return env_key
    return str(config.get(CONFIG_KEY, "") or "").strip()


def write_key(config_path: Path, key: str) -> None:
    """Persist `key` to the `gladia_api_key` line of config.yaml, preserving comments.

    Replaces the existing line if present, otherwise appends one. Does nothing fancy
    with quoting — Gladia keys are plain tokens.
    """
    key = key.strip()
    new_line = f'{CONFIG_KEY}: "{key}"'

    text = config_path.read_text(encoding="utf-8") if config_path.exists() else ""
    if _KEY_LINE.search(text):
        # Keep the original indentation of the matched line.
        text = _KEY_LINE.sub(lambda match: f"{match.group(1)}{new_line}", text, count=1)
    else:
        if text and not text.endswith("\n"):
            text += "\n"
        text += new_line + "\n"

    config_path.write_text(text, encoding="utf-8")
