import sys

import pytest

from mimic import cli


def test_serve_defaults_to_loopback_without_api_key(monkeypatch):
    calls = []
    monkeypatch.delenv("MIMIC_API_KEY", raising=False)
    monkeypatch.setattr(sys, "argv", ["mimic", "serve"])
    monkeypatch.setattr(cli.uvicorn, "run", lambda *args, **kwargs: calls.append((args, kwargs)))

    cli.main()

    assert calls == [
        (("mimic.api:app",), {"host": "127.0.0.1", "port": 8000})
    ]


@pytest.mark.parametrize("host", ["0.0.0.0", "::", "192.0.2.10", "mimic.example.com"])
def test_serve_refuses_non_loopback_host_without_api_key(monkeypatch, host):
    monkeypatch.delenv("MIMIC_API_KEY", raising=False)
    monkeypatch.setattr(sys, "argv", ["mimic", "serve", "--host", host])

    with pytest.raises(SystemExit) as exc_info:
        cli.main()

    assert exc_info.value.code == 2


def test_serve_refuses_short_api_key_for_non_loopback_host(monkeypatch):
    monkeypatch.setenv("MIMIC_API_KEY", "short")
    monkeypatch.setattr(sys, "argv", ["mimic", "serve", "--host", "0.0.0.0"])

    with pytest.raises(SystemExit) as exc_info:
        cli.main()

    assert exc_info.value.code == 2


@pytest.mark.parametrize("host", ["127.0.0.1", "::1", "localhost"])
def test_serve_accepts_loopback_hosts_without_api_key(monkeypatch, host):
    calls = []
    monkeypatch.delenv("MIMIC_API_KEY", raising=False)
    monkeypatch.setattr(sys, "argv", ["mimic", "serve", "--host", host])
    monkeypatch.setattr(cli.uvicorn, "run", lambda *args, **kwargs: calls.append(kwargs))

    cli.main()

    assert calls == [{"host": host, "port": 8000}]


def test_serve_accepts_non_loopback_host_with_strong_api_key(monkeypatch):
    calls = []
    monkeypatch.setenv("MIMIC_API_KEY", "a" * 48)
    monkeypatch.setattr(sys, "argv", ["mimic", "serve", "--host", "0.0.0.0", "--port", "9000"])
    monkeypatch.setattr(cli.uvicorn, "run", lambda *args, **kwargs: calls.append(kwargs))

    cli.main()

    assert calls == [{"host": "0.0.0.0", "port": 9000}]


def test_serve_refuses_whitespace_padded_short_api_key(monkeypatch):
    monkeypatch.setenv("MIMIC_API_KEY", " " * 20 + "x" * 12)
    monkeypatch.setattr(sys, "argv", ["mimic", "serve", "--host", "0.0.0.0"])

    with pytest.raises(SystemExit) as exc_info:
        cli.main()

    assert exc_info.value.code == 2
