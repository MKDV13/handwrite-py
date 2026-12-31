"""Testes isolados para verificacao de atualizacoes do canal itch.io."""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import handwrite.bridge as bridge_module
from handwrite import __version__
from handwrite.bridge import (
    ITCH_API_HOST,
    ITCH_LATEST_URL,
    STORE_PAGE_URL,
    HandwriteBridge,
    _RestrictedStoreRedirectHandler,
)


class _FakeHTTPResponse:
    def __init__(self, payload: dict | str) -> None:
        raw = payload if isinstance(payload, str) else json.dumps(payload)
        self._data = raw.encode("utf-8")

    def read(self, amt: int | None = None) -> bytes:
        return self._data if amt is None else self._data[:amt]

    def __enter__(self) -> _FakeHTTPResponse:
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        return False


class _FakeOpener:
    def __init__(self, response_factory) -> None:
        self._response_factory = response_factory

    def open(self, req: urllib.request.Request, timeout: float = 0.0):
        return self._response_factory(req, timeout)


def _use_channel(monkeypatch: pytest.MonkeyPatch, channel: str) -> None:
    monkeypatch.setattr(bridge_module, "get_channel", lambda: channel)


@pytest.mark.parametrize(
    ("latest", "has_update"),
    [
        (f"{int(__version__.split('.', 1)[0]) + 1}.0.0", True),
        (__version__, False),
        ("20260401", False),
    ],
)
def test_itch_update_check_parses_latest(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    latest: str,
    has_update: bool,
) -> None:
    _use_channel(monkeypatch, "itch")
    seen: dict[str, object] = {}

    def response(req: urllib.request.Request, timeout: float):
        seen["url"] = req.full_url
        seen["timeout"] = timeout
        return _FakeHTTPResponse({"latest": latest})

    monkeypatch.setattr(
        bridge_module.urllib.request,
        "build_opener",
        lambda *handlers: _FakeOpener(response),
    )
    result = HandwriteBridge(base_dir=tmp_path).check_for_updates()

    assert result == {
        "ok": True,
        "has_update": has_update,
        "current_version": __version__,
        "latest_version": latest,
        "release_url": STORE_PAGE_URL,
        "error": None,
        "channel": "itch",
    }
    assert seen["url"] == ITCH_LATEST_URL
    assert seen["timeout"] == bridge_module.UPDATE_CHECK_TIMEOUT_S


@pytest.mark.parametrize(
    ("manual", "expected_error"),
    [(False, None), (True, "offline")],
)
def test_itch_update_check_handles_offline(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    manual: bool,
    expected_error: str | None,
) -> None:
    _use_channel(monkeypatch, "itch")

    def raise_offline(req: urllib.request.Request, timeout: float):
        raise urllib.error.URLError("offline")

    monkeypatch.setattr(
        bridge_module.urllib.request,
        "build_opener",
        lambda *handlers: _FakeOpener(raise_offline),
    )
    result = HandwriteBridge(base_dir=tmp_path).check_for_updates(manual=manual)

    assert result["ok"] is False
    assert result["error"] == expected_error
    assert result["channel"] == "itch"


@pytest.mark.parametrize(
    ("payload", "manual", "has_error"),
    [("{invalid json", False, False), ("{}", True, True)],
)
def test_itch_update_check_handles_invalid_response(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    payload: str,
    manual: bool,
    has_error: bool,
) -> None:
    _use_channel(monkeypatch, "itch")
    monkeypatch.setattr(
        bridge_module.urllib.request,
        "build_opener",
        lambda *handlers: _FakeOpener(
            lambda req, timeout: _FakeHTTPResponse(payload)
        ),
    )
    result = HandwriteBridge(base_dir=tmp_path).check_for_updates(manual=manual)

    assert result["ok"] is False
    assert bool(result["error"]) is has_error
    assert result["channel"] == "itch"


def test_itch_update_check_blocks_external_redirect(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _use_channel(monkeypatch, "itch")

    class _RedirectingOpener:
        def open(self, req: urllib.request.Request, timeout: float = 0.0):
            handler = _RestrictedStoreRedirectHandler()
            handler.redirect_request(
                req,
                None,
                302,
                "Found",
                {},
                "https://evil.example/latest",
            )
            raise AssertionError("redirect should have been blocked")

    monkeypatch.setattr(
        bridge_module.urllib.request,
        "build_opener",
        lambda *handlers: _RedirectingOpener(),
    )
    result = HandwriteBridge(base_dir=tmp_path).check_for_updates(manual=True)

    assert result["ok"] is False
    assert result["error"]
    assert result["channel"] == "itch"

    request = urllib.request.Request(ITCH_LATEST_URL)
    handler = _RestrictedStoreRedirectHandler()
    allowed = handler.redirect_request(
        request,
        None,
        302,
        "Found",
        {},
        f"https://{ITCH_API_HOST}/wharf/latest",
    )
    assert allowed is not None


def test_open_release_page_uses_store_allowlist(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _use_channel(monkeypatch, "itch")
    opened: list[str] = []
    monkeypatch.setattr(bridge_module.webbrowser, "open", opened.append)
    bridge = HandwriteBridge(base_dir=tmp_path)

    assert bridge.open_release_page()["url"] == STORE_PAGE_URL
    assert bridge.open_release_page(STORE_PAGE_URL)["ok"] is True
    assert bridge.open_release_page(f"{STORE_PAGE_URL}/")["ok"] is True
    for url in (
        "https://evil.example/handwritepy",
        "http://mkdv.itch.io/handwritepy",
        "https://mkdv.itch.io/other",
        "https://mkdv.itch.io/handwritepy?redirect=https://evil.example",
    ):
        assert bridge.open_release_page(url)["ok"] is False
    assert opened == [STORE_PAGE_URL, STORE_PAGE_URL, f"{STORE_PAGE_URL}/"]


@pytest.mark.parametrize("channel", ["itch", "source"])
def test_binary_update_operations_are_blocked(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    channel: str,
) -> None:
    _use_channel(monkeypatch, channel)
    bridge = HandwriteBridge(base_dir=tmp_path)

    def unexpected(*args, **kwargs):
        raise AssertionError("binary update must not access disk or network")

    monkeypatch.setattr(bridge_module, "get_update_capabilities", unexpected)
    monkeypatch.setattr(bridge, "_get_update_download_manager", unexpected)
    for result in (
        bridge.start_update_download(),
        bridge.apply_staged_update(),
    ):
        assert result["ok"] is False
        assert result["error_code"] == "not_capable"
        assert result["reason"] == "store_channel"


def test_source_channel_checks_github_read_only(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _use_channel(monkeypatch, "source")

    def response(req: urllib.request.Request, timeout: float):
        return _FakeHTTPResponse(
            {
                "tag_name": "v1.5.0",
                "html_url": "https://github.com/MKDV13/handwrite-py/releases/tag/v1.5.0",
            }
        )

    monkeypatch.setattr(
        bridge_module.urllib.request,
        "build_opener",
        lambda *handlers: _FakeOpener(response),
    )
    result = HandwriteBridge(base_dir=tmp_path).check_for_updates()

    assert result["ok"] is True
    assert result["channel"] == "source"
    assert result["release_url"].startswith("https://github.com/")
