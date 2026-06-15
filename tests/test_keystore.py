"""Offline tests for key resolution and persistence."""

from app import keystore

EXAMPLE = (
    "# comment line\n"
    'gladia_api_key: ""              # paste your Gladia key\n'
    'language: ""\n'
)


def test_env_wins_over_config(monkeypatch):
    monkeypatch.setenv("GLADIA_API_KEY", "from-env")
    assert keystore.resolve_key({"gladia_api_key": "from-config"}) == "from-env"


def test_config_used_when_env_absent(monkeypatch):
    monkeypatch.delenv("GLADIA_API_KEY", raising=False)
    assert keystore.resolve_key({"gladia_api_key": "  from-config  "}) == "from-config"


def test_empty_when_nothing_set(monkeypatch):
    monkeypatch.delenv("GLADIA_API_KEY", raising=False)
    assert keystore.resolve_key({}) == ""


def test_write_key_replaces_line_and_keeps_comments(tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text(EXAMPLE, encoding="utf-8")
    keystore.write_key(config, "new-secret-key")
    text = config.read_text(encoding="utf-8")
    assert 'gladia_api_key: "new-secret-key"' in text
    assert "# comment line" in text          # comments preserved
    assert 'language: ""' in text            # other keys untouched
    assert text.count("gladia_api_key") == 1  # not duplicated


def test_write_key_appends_when_absent(tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text("language: \"\"\n", encoding="utf-8")
    keystore.write_key(config, "appended-key")
    text = config.read_text(encoding="utf-8")
    assert 'gladia_api_key: "appended-key"' in text
