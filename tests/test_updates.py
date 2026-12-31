"""Testes unitarios do verificador de atualizacoes via GitHub Releases e paridade i18n."""

from __future__ import annotations

import io
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

import pytest
from _i18n_helper import _extract_i18n_dictionaries

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import handwrite  # noqa: E402
import handwrite.bridge as bridge_module  # noqa: E402
from handwrite.bridge import (  # noqa: E402
    GITHUB_RELEASES_API_URL,
    GITHUB_RELEASES_WEB_URL,
    HandwriteBridge,
    UPDATE_CHECK_MAX_BYTES,
    UPDATE_CHECK_TIMEOUT_S,
    _RestrictedUpdateRedirectHandler,
    _is_allowed_release_url,
    is_newer_version,
    parse_semver,
)


@pytest.fixture(autouse=True)
def _use_github_channel(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bridge_module, "get_channel", lambda: "github")


class _FakeHTTPResponse:
    def __init__(self, payload: dict | list | str) -> None:
        raw = payload if isinstance(payload, str) else json.dumps(payload)
        self._data = raw.encode("utf-8")

    def read(self, amt: int | None = None) -> bytes:
        return self._data if amt is None else self._data[:amt]

    def __enter__(self) -> _FakeHTTPResponse:
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        return False


class _FakeOpener:
    def __init__(self, handler) -> None:
        self._handler = handler

    def open(self, req: urllib.request.Request, timeout: float = 0.0):
        return self._handler(req, timeout=timeout)


def test_version_and_initial_state(tmp_path: Path) -> None:
    assert parse_semver(handwrite.__version__) is not None
    bridge = HandwriteBridge(base_dir=tmp_path)
    state = bridge.get_initial_state()
    assert state["ok"] is True
    assert state["app_version"] == handwrite.__version__
    assert state["app"]["version"] == handwrite.__version__


def test_semver_comparison() -> None:
    assert parse_semver("v1.1.0") > parse_semver("1.0.0")
    assert is_newer_version("v1.1.0", "1.0.0") is True
    assert is_newer_version("v1.10.0", "v1.2.0") is True
    assert is_newer_version("1.0.0", "1.0.0-beta") is True
    assert is_newer_version("1.1.0-beta.2", "1.1.0-beta.1") is True
    assert is_newer_version("1.0.0-beta", "1.0.0") is False
    assert is_newer_version("v1.0.0", "1.0.0") is False
    assert is_newer_version("v0.9.9", "1.0.0") is False
    assert is_newer_version("invalid", "1.0.0") is False
    assert is_newer_version(None, "1.0.0") is False
    assert parse_semver("1.5") == (1, 5, 0, True, ())
    assert parse_semver("20260401") is None
    assert parse_semver("123") is None
    assert is_newer_version("20260401", "1.5.1") is False


def test_check_for_updates_newer_release(tmp_path: Path) -> None:
    bridge = HandwriteBridge(base_dir=tmp_path)
    parsed = parse_semver(handwrite.__version__)
    assert parsed is not None
    newer_ver = f"{parsed[0]}.{parsed[1] + 1}.0"
    newer_tag = f"v{newer_ver}"
    newer_url = f"https://github.com/MKDV13/handwrite-py/releases/tag/{newer_tag}"
    captured: dict[str, object] = {}

    def _fake_urlopen(req: urllib.request.Request, timeout: float = 0.0):
        captured["url"] = req.full_url
        captured["timeout"] = timeout
        captured["headers"] = {k.lower(): v for k, v in req.header_items()}
        return _FakeHTTPResponse(
            {
                "tag_name": newer_tag,
                "html_url": newer_url,
            }
        )

    with patch(
        "handwrite.bridge.urllib.request.build_opener",
        return_value=_FakeOpener(_fake_urlopen),
    ):
        res = bridge.check_for_updates(manual=False)

    assert res == {
        "ok": True,
        "has_update": True,
        "current_version": handwrite.__version__,
        "latest_version": newer_ver,
        "release_url": newer_url,
        "error": None,
        "channel": "github",
    }
    assert captured["url"] == GITHUB_RELEASES_API_URL
    assert captured["timeout"] == UPDATE_CHECK_TIMEOUT_S
    headers = captured["headers"]
    assert headers["user-agent"] == f"HandwritePy/{handwrite.__version__}"
    assert headers["accept"] == "application/vnd.github+json"


@pytest.mark.parametrize(
    "tag_name",
    [
        f"v{handwrite.__version__}",
        handwrite.__version__,
        f"{handwrite.__version__}-beta",
        "v1.0.0",
        "v0.9.0",
    ],
)
def test_check_for_updates_same_or_older_version(tmp_path: Path, tag_name: str) -> None:
    bridge = HandwriteBridge(base_dir=tmp_path)

    def _fake_urlopen(req, timeout: float = 0.0):
        return _FakeHTTPResponse(
            {
                "tag_name": tag_name,
                "html_url": "https://evil.example.com/phishing",
            }
        )

    with patch(
        "handwrite.bridge.urllib.request.build_opener",
        return_value=_FakeOpener(_fake_urlopen),
    ):
        res = bridge.check_for_updates(manual=True)

    assert res["ok"] is True
    assert res["has_update"] is False
    assert res["current_version"] == handwrite.__version__
    assert res["latest_version"] == tag_name.lstrip("vV")
    assert res["release_url"] == GITHUB_RELEASES_WEB_URL
    assert res["error"] is None


@pytest.mark.parametrize(
    "exc_factory",
    [
        lambda: urllib.error.URLError("offline"),
        lambda: TimeoutError("timed out"),
        lambda: urllib.error.HTTPError(
            GITHUB_RELEASES_API_URL, 404, "Not Found", hdrs=None, fp=io.BytesIO(b"")
        ),
        lambda: urllib.error.HTTPError(
            GITHUB_RELEASES_API_URL, 403, "Rate limit exceeded", hdrs=None, fp=io.BytesIO(b"")
        ),
    ],
)
def test_check_for_updates_handles_network_and_http_errors(
    tmp_path: Path, exc_factory
) -> None:
    bridge = HandwriteBridge(base_dir=tmp_path)

    def _raise_exc(req, timeout: float = 0.0):
        raise exc_factory()

    with patch(
        "handwrite.bridge.urllib.request.build_opener",
        return_value=_FakeOpener(_raise_exc),
    ):
        silent = bridge.check_for_updates(manual=False)
    assert silent == {
        "ok": False,
        "has_update": False,
        "current_version": handwrite.__version__,
        "latest_version": None,
        "release_url": GITHUB_RELEASES_WEB_URL,
        "error": None,
        "channel": "github",
    }

    with patch(
        "handwrite.bridge.urllib.request.build_opener",
        return_value=_FakeOpener(_raise_exc),
    ):
        manual = bridge.check_for_updates(manual=True)
    assert manual["ok"] is False
    assert manual["has_update"] is False
    assert manual["current_version"] == handwrite.__version__
    assert manual["latest_version"] is None
    assert manual["release_url"] == GITHUB_RELEASES_WEB_URL
    assert isinstance(manual["error"], str) and len(manual["error"]) > 0


def test_open_release_page_validates_url(tmp_path: Path) -> None:
    bridge = HandwriteBridge(base_dir=tmp_path)

    with patch("handwrite.bridge.webbrowser.open") as mock_open:
        ok_default = bridge.open_release_page()
        assert ok_default["ok"] is True
        assert ok_default["url"] == GITHUB_RELEASES_WEB_URL

        tag_url = f"https://github.com/MKDV13/handwrite-py/releases/tag/v{handwrite.__version__}"
        ok_tag = bridge.open_release_page(tag_url)
        assert ok_tag["ok"] is True
        assert ok_tag["url"] == tag_url
        assert mock_open.call_count == 2

    invalid_urls = [
        "https://evil.com/releases",
        "https://github.com/other/handwrite-py",
        "https://github.com/MKDV13/handwrite-py.evil.com/releases",
        "https://github.com/MKDV13/handwrite-py-fork/releases",
        "http://github.com/MKDV13/handwrite-py/releases/latest",
        "javascript:alert(1)",
        "https://github.com/MKDV13/handwrite-py/releases\nhttps://evil.com",
        "https://github.com/MKDV13/handwrite-py",
        "https://github.com/MKDV13/handwrite-py/issues",
        "https://github.com/MKDV13/handwrite-py/releases-fake",
        "https://github.com/MKDV13/handwrite-py/releases/../../other/repo",
        "https://github.com/MKDV13/handwrite-py/releases/./latest",
        "https://github.com/MKDV13/handwrite-py/releases/%2e%2e/%2e%2e/other",
        "https://github.com/MKDV13/handwrite-py/releases/%252e%252e/other",
        "https://github.com/MKDV13/handwrite-py/releases\\..\\other",
        "https://github.com/MKDV13/handwrite-py/releases/%5c../other",
        "https://github.com/MKDV13/handwrite-py/releases;param=1",
        "https://github.com/MKDV13/handwrite-py/releases;x/latest",
        "https://github.com/MKDV13/handwrite-py/releases/%0d%0a",
        "https://github.com/MKDV13/handwrite-py/releases/\x00",
    ]
    assert _is_allowed_release_url("https://github.com/MKDV13/handwrite-py/releases") is True
    assert _is_allowed_release_url("https://github.com/MKDV13/handwrite-py/releases/latest") is True
    assert _is_allowed_release_url("https://github.com/MKDV13/handwrite-py/releases/tag/v1.1.0") is True
    for bad_url in invalid_urls:
        assert _is_allowed_release_url(bad_url) is False
    with patch("handwrite.bridge.webbrowser.open") as mock_open:
        for bad_url in invalid_urls:
            res = bridge.open_release_page(bad_url)
            assert res["ok"] is False
            assert res["error"]
        mock_open.assert_not_called()


def test_i18n_update_keys_parity() -> None:
    import re

    dicts = _extract_i18n_dictionaries(ROOT_DIR / "ui" / "js" / "i18n.js")
    expected_langs = ("pt-BR", "en", "es", "ru", "fr")
    assert set(dicts.keys()) == set(expected_langs)

    update_keys = (
        "topbar.updateBadge",
        "topbar.updateAvailableTitle",
        "settings.updatesTitle",
        "settings.currentVersion",
        "settings.updateAvailableInline",
        "settings.checkUpdates",
        "settings.checkingUpdates",
        "settings.downloadUpdate",
        "settings.applyUpdate",
        "settings.applyingUpdateBtn",
        "settings.applyingUpdate",
        "settings.openReleasePage",
        "settings.cancelDownload",
        "settings.cancellingDownload",
        "settings.updateDownloadStarting",
        "settings.updateDownloadProgress",
        "settings.updateDownloadProgressUnknown",
        "settings.updateVerifying",
        "settings.updateReadyStaged",
        "settings.updateDownloadCancelled",
        "settings.updateDownloadFailed",
        "settings.updateSelfUpdateUnavailable",
        "toast.updateAvailable",
        "toast.updateOpenRelease",
        "toast.upToDate",
        "toast.updateCheckError",
        "toast.updateDownloadReady",
        "toast.updateDownloadCancelled",
        "toast.updateDownloadError",
        "toast.updateApplying",
        "toast.updateApplyNotReady",
        "toast.updateApplyError",
        "modals.unsavedApplyUpdateMessage",
    )

    placeholder_re = re.compile(r"\{([A-Za-z0-9_]+)\}")
    base_dict = dicts["pt-BR"]
    base_keys = set(base_dict.keys())
    for lang in expected_langs:
        lang_dict = dicts[lang]
        assert set(lang_dict.keys()) == base_keys
        for key in update_keys:
            val = lang_dict.get(key)
            assert isinstance(val, str) and val.strip() != ""
            assert set(placeholder_re.findall(val)) == set(
                placeholder_re.findall(base_dict[key])
            )


def test_u2_ui_elements_and_static_safety() -> None:
    import re

    html = (ROOT_DIR / "ui" / "index.html").read_text(encoding="utf-8")
    for elem_id in (
        "settings-update-progress-wrap",
        "settings-update-progress-bar",
        "settings-update-progress-text",
        "btn-cancel-update-download",
        "btn-open-release-page",
    ):
        assert f'id="{elem_id}"' in html
    assert re.search(r"\bon[a-z]+\s*=", html, flags=re.IGNORECASE) is None
    assert 'type="file"' not in html.lower()

    forbidden_js = (
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        "document.write",
        "URL.createObjectURL",
        "Promise.all",
        "Promise.allSettled",
        "Promise.race",
    )
    for js_file in sorted((ROOT_DIR / "ui" / "js").rglob("*.js")):
        text = js_file.read_text(encoding="utf-8")
        for pat in forbidden_js:
            assert pat not in text, f"{pat} encontrado em {js_file}"
        assert 'type="file"' not in text.lower(), f'type="file" encontrado em {js_file}'

    settings_js = (ROOT_DIR / "ui" / "js" / "settings.js").read_text(encoding="utf-8")
    assert "createUpdatesController" in settings_js
    assert "start_update_download" in settings_js
    assert "get_update_download_status" in settings_js
    assert "cancel_update_download" in settings_js
    assert "get_update_capabilities" in settings_js

    modals_js = (ROOT_DIR / "ui" / "js" / "modals.js").read_text(encoding="utf-8")
    assert "durationMs" in modals_js

    app_js = (ROOT_DIR / "ui" / "js" / "app.js").read_text(encoding="utf-8")
    assert "createUpdatesController" in app_js
    assert "updates.loadCapabilities()" in app_js
    assert "updates.syncDownloadStatus()" in app_js
    assert "updates.runUpdateCheck(false)" in app_js


def test_u3_ui_elements_wiring_and_spec_invariants() -> None:
    import re

    html = (ROOT_DIR / "ui" / "index.html").read_text(encoding="utf-8")
    assert 'id="btn-apply-update"' in html
    assert 'data-i18n="settings.applyUpdate"' in html
    assert re.search(r"\bon[a-z]+\s*=", html, flags=re.IGNORECASE) is None
    assert 'type="file"' not in html.lower()

    settings_js = (ROOT_DIR / "ui" / "js" / "settings.js").read_text(encoding="utf-8")
    assert "applyStagedUpdate" in settings_js
    assert "apply_staged_update" in settings_js
    assert "confirmAction" in settings_js
    assert "state.dirty" in settings_js
    assert "modals.unsavedApplyUpdateMessage" in settings_js

    app_js = (ROOT_DIR / "ui" / "js" / "app.js").read_text(encoding="utf-8")
    assert 'getElementById("btn-apply-update")' in app_js
    assert "updates.applyStagedUpdate()" in app_js
    assert "confirmAction," in app_js

    modals_js = (ROOT_DIR / "ui" / "js" / "modals.js").read_text(encoding="utf-8")
    assert "confirmLabel" in modals_js
    assert "cancelLabel" in modals_js

    forbidden_js = (
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        "document.write",
        "URL.createObjectURL",
        "Promise.all",
        "Promise.allSettled",
        "Promise.race",
    )
    for js_file in sorted((ROOT_DIR / "ui" / "js").rglob("*.js")):
        text = js_file.read_text(encoding="utf-8")
        for pat in forbidden_js:
            assert pat not in text, f"{pat} encontrado em {js_file}"
        assert 'type="file"' not in text.lower(), f'type="file" encontrado em {js_file}'

    spec_text = (ROOT_DIR / "HandwritePy.spec").read_text(encoding="utf-8")
    assert "upx=False" in spec_text


def test_check_for_updates_blocks_redirects_and_oversized_response(tmp_path: Path) -> None:
    bridge = HandwriteBridge(base_dir=tmp_path)
    handler = _RestrictedUpdateRedirectHandler()
    req = urllib.request.Request(GITHUB_RELEASES_API_URL)

    for bad_target in (
        "https://evil.example.com/latest",
        "http://api.github.com/repos/MKDV13/handwrite-py/releases/latest",
        "file:///etc/passwd",
        "https://api.github.com:8443/repos/MKDV13/handwrite-py/releases/latest",
        "https://user:pass@api.github.com/repos/MKDV13/handwrite-py/releases/latest",
    ):
        with pytest.raises(urllib.error.HTTPError):
            handler.redirect_request(req, None, 302, "Found", {}, bad_target)

    allowed = handler.redirect_request(
        req,
        None,
        302,
        "Found",
        {},
        "https://api.github.com/repos/MKDV13/handwrite-py/releases/latest",
    )
    assert allowed is not None and allowed.full_url.startswith("https://api.github.com/")

    huge_payload = "x" * (UPDATE_CHECK_MAX_BYTES + 10)
    with patch(
        "handwrite.bridge.urllib.request.build_opener",
        return_value=_FakeOpener(lambda r, timeout=0.0: _FakeHTTPResponse(huge_payload)),
    ):
        res = bridge.check_for_updates(manual=True)
    assert res["ok"] is False
    assert res["has_update"] is False
    assert "limite" in str(res["error"]).lower()
