import os
import subprocess  # nosec B404 # runs sync CLI script in tests
import sys
import time
from pathlib import Path

import pytest

import sync
from fake_tickets_api import FakeApi, load_fixture, serve
from sync import ConfigError, get_token, load_config

HERE = Path(__file__).resolve().parent.parent
GOOD = """
[api]
base_url = "http://127.0.0.1:8765/api/v1"
token_env = "TICKETS_API_TOKEN"

[output]
workbook = "out/tickets.xlsx"
state_file = "out/state.json"
"""


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "config.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_example_config_loads_with_paths_next_to_the_config() -> None:
    cfg = load_config(HERE / "config.example.toml")
    assert cfg.token_env == "TICKETS_API_TOKEN"  # nosec B105 # environment variable name constant
    assert (cfg.page_size, cfg.timeout, cfg.max_retries, cfg.max_wait) == (50, 20, 4, 60)
    assert cfg.workbook == HERE / "output" / "tickets.xlsx"


@pytest.mark.parametrize(
    "extra",
    [
        'token = "abc123abc123"',
        'api_key = "abc123abc123"',
        'password = "hunter2hunter2"',
        'client_secret = "abc123abc123"',
        'Authorization = "Bearer abc123abc123"',
    ],
)
def test_config_refuses_inline_credentials(tmp_path: Path, extra: str) -> None:
    text = GOOD.replace('token_env = "TICKETS_API_TOKEN"', f'token_env = "X"\n{extra}')
    with pytest.raises(ConfigError, match="looks like a credential"):
        load_config(write(tmp_path, text))


def test_token_pasted_into_token_env_is_refused(tmp_path: Path) -> None:
    text = GOOD.replace('"TICKETS_API_TOKEN"', '"sk_live_9f8e7d6c5b4a"')
    with pytest.raises(ConfigError, match="NAME of an environment variable"):
        load_config(write(tmp_path, text))


def test_real_token_value_found_in_config_text_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    token = "Zx81-local-demo-value"  # nosec B105 # synthetic test token value
    cfg = load_config(write(tmp_path, GOOD + f"# {token}\n"))
    monkeypatch.setenv("TICKETS_API_TOKEN", token)
    with pytest.raises(ConfigError, match="inside the config file"):
        get_token(cfg)


def test_token_comes_from_the_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = load_config(write(tmp_path, GOOD))
    monkeypatch.delenv("TICKETS_API_TOKEN", raising=False)
    with pytest.raises(ConfigError, match="TICKETS_API_TOKEN is not set"):
        get_token(cfg)
    monkeypatch.setenv("TICKETS_API_TOKEN", "  from-env-123  ")
    assert get_token(cfg) == "from-env-123"


@pytest.mark.parametrize(
    "text",
    [
        "not = [valid toml",
        GOOD.replace('base_url = "http://127.0.0.1:8765/api/v1"\n', ""),
        GOOD.replace("[api]", "[api]\npage_size = 0"),
        GOOD.replace("[api]", '[api]\ntimeout_seconds = "soon"'),
    ],
)
def test_bad_configs_are_rejected(tmp_path: Path, text: str) -> None:
    with pytest.raises(ConfigError):
        load_config(write(tmp_path, text))


@pytest.mark.parametrize(
    ("url", "ok"),
    [
        ("https://helpdesk.example.com/api/v1", True),
        ("http://127.0.0.1:8765/api/v1", True),
        ("http://localhost:8765/api/v1", True),
        ("http://helpdesk.example.com/api/v1", False),
        ("ftp://helpdesk.example.com/api", False),
    ],
)
def test_plain_http_only_for_localhost(tmp_path: Path, url: str, ok: bool) -> None:
    path = write(tmp_path, GOOD.replace("http://127.0.0.1:8765/api/v1", url))
    if ok:
        assert load_config(path).base_url == url
    else:
        with pytest.raises(ConfigError, match="https"):
            load_config(path)


def test_missing_config_file(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="cannot read"):
        load_config(tmp_path / "nope.toml")


def test_exit_codes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg_path = write(tmp_path, GOOD.replace("8765", "9"))  # nothing listens on port 9
    monkeypatch.delenv("TICKETS_API_TOKEN", raising=False)
    assert sync.main(["--config", str(cfg_path)]) == 2  # token missing
    monkeypatch.setenv("TICKETS_API_TOKEN", "local-demo-token")
    monkeypatch.setattr(time, "sleep", lambda s: None)
    assert sync.main(["--config", str(cfg_path)]) == 1  # connection refused, after retries


def test_exit_code_0_on_success(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    server = serve(FakeApi(load_fixture("tickets_day1.json")))
    try:
        cfg_path = write(tmp_path, GOOD.replace("8765", str(server.server_port)))
        monkeypatch.setenv("TICKETS_API_TOKEN", "local-demo-token")
        assert sync.main(["--config", str(cfg_path)]) == 0
    finally:
        server.shutdown()
        server.server_close()
    assert (tmp_path / "out" / "tickets.xlsx").exists()


def test_cli_runs_as_a_script(tmp_path: Path) -> None:
    env = {"PATH": "", "PYTHONPATH": os.pathsep.join(p for p in sys.path if p)}
    result = subprocess.run(  # nosec B603 # fixed python CLI script, no shell
        [sys.executable, str(HERE / "sync.py"), "--config", str(write(tmp_path, GOOD))],
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
    )
    assert result.returncode == 2
    assert "TICKETS_API_TOKEN is not set" in result.stderr
