"""Testes isolados do modulo src/handwrite/updater.py e exposicao na bridge."""

from __future__ import annotations

import hashlib
import os
import sys
import time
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

from handwrite import bridge as bridge_mod  # noqa: E402
from handwrite import updater  # noqa: E402
from handwrite.bridge import HandwriteBridge  # noqa: E402

CAPABILITY_KEYS = {
    "is_frozen",
    "platform",
    "exe_path",
    "exe_dir_writable",
    "is_portable",
    "staging_dir",
    "can_self_update",
    "reason",
    "channel",
}


@pytest.fixture(autouse=True)
def _github_distribution_channel():
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(updater, "get_channel", lambda: "github")
        mp.setattr(bridge_mod, "get_channel", lambda: "github")
        yield


def test_get_update_capabilities_not_frozen_does_not_create_staging(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    caps = updater.get_update_capabilities(base_dir=tmp_path)

    assert set(caps.keys()) == CAPABILITY_KEYS
    assert caps["is_frozen"] is False
    assert caps["exe_path"] is None
    assert caps["exe_dir_writable"] is False
    assert caps["is_portable"] is False
    assert caps["staging_dir"] == str((tmp_path / "updates").resolve())
    assert caps["can_self_update"] is False
    assert caps["reason"] == "not_frozen"
    assert not (tmp_path / "updates").exists()


def test_get_update_capabilities_frozen_non_win32(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    exe_file = tmp_path / "app" / "HandwritePy"
    exe_file.parent.mkdir(parents=True)
    exe_file.write_bytes(b"MZstub")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(sys, "executable", str(exe_file))

    caps = updater.get_update_capabilities(base_dir=tmp_path / "data")
    assert set(caps.keys()) == CAPABILITY_KEYS
    assert caps["is_frozen"] is True
    assert caps["platform"] == "linux"
    assert caps["exe_path"] == str(exe_file.resolve())
    assert caps["can_self_update"] is False
    assert caps["reason"] == "unsupported_platform"


@pytest.mark.parametrize("portable", [False, True])
def test_get_update_capabilities_frozen_win32_writable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, portable: bool
) -> None:
    exe_dir = tmp_path / "bin"
    exe_dir.mkdir()
    if portable:
        (exe_dir / "portable.flag").write_text("", encoding="utf-8")
    exe_file = exe_dir / "HandwritePy.exe"
    exe_file.write_bytes(b"MZ" + b"\x00" * 16)
    base_dir = exe_dir if portable else tmp_path / "userdata"
    base_dir.mkdir(exist_ok=True)

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(sys, "executable", str(exe_file))

    caps = updater.get_update_capabilities(base_dir=base_dir)
    assert set(caps.keys()) == CAPABILITY_KEYS
    assert caps["is_frozen"] is True
    assert caps["platform"] == "win32"
    assert caps["exe_path"] == str(exe_file.resolve())
    assert caps["exe_dir_writable"] is True
    assert caps["is_portable"] is portable
    assert caps["staging_dir"] == str((base_dir / "updates").resolve())
    assert caps["can_self_update"] is True
    assert caps["reason"] is None
    assert not (base_dir / "updates").exists()


def test_get_update_capabilities_exe_dir_not_writable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    exe_dir = tmp_path / "ro_bin"
    exe_dir.mkdir()
    exe_file = exe_dir / "HandwritePy.exe"
    exe_file.write_bytes(b"MZ")
    base_dir = tmp_path / "data"
    base_dir.mkdir()

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(sys, "executable", str(exe_file))
    monkeypatch.setattr(
        updater,
        "_is_dir_writable",
        lambda path: Path(path).resolve() == base_dir.resolve(),
    )

    caps = updater.get_update_capabilities(base_dir=base_dir)
    assert caps["exe_dir_writable"] is False
    assert caps["can_self_update"] is False
    assert caps["reason"] == "exe_dir_not_writable"


def test_get_update_capabilities_staging_dir_not_writable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    exe_dir = tmp_path / "bin"
    exe_dir.mkdir()
    exe_file = exe_dir / "HandwritePy.exe"
    exe_file.write_bytes(b"MZ")
    base_dir = tmp_path / "ro_data"
    base_dir.mkdir()

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(sys, "executable", str(exe_file))
    monkeypatch.setattr(
        updater,
        "_is_dir_writable",
        lambda path: Path(path).resolve() == exe_dir.resolve(),
    )

    caps = updater.get_update_capabilities(base_dir=base_dir)
    assert caps["exe_dir_writable"] is True
    assert caps["can_self_update"] is False
    assert caps["reason"] == "staging_dir_not_writable"


def test_bridge_get_update_capabilities_no_network(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _forbid_network(*args, **kwargs):
        raise AssertionError("Network call is forbidden in get_update_capabilities")

    monkeypatch.setattr(urllib.request, "build_opener", _forbid_network)
    monkeypatch.setattr(urllib.request, "urlopen", _forbid_network)

    bridge = HandwriteBridge(base_dir=tmp_path)
    res = bridge.get_update_capabilities()
    assert res["ok"] is True
    assert res["error"] is None
    assert CAPABILITY_KEYS.issubset(res.keys())
    assert res["staging_dir"] == str((tmp_path / "updates").resolve())
    assert bridge_mod.get_update_capabilities is updater.get_update_capabilities


def test_parse_sha256sums_valid_and_invalid() -> None:
    d1 = "a" * 64
    d2 = "B" * 64
    manifest = (
        "\ufeff# comentario\n"
        "\n"
        f"{d1}  HandwritePy.exe\n"
        f"{d2} *./dist/HandwritePy-alt.exe\n"
        f"{d1}  HandwritePy.exe\n"
    )
    parsed = updater.parse_sha256sums(manifest)
    assert parsed == {
        "HandwritePy.exe": d1,
        "dist/HandwritePy-alt.exe": d2.lower(),
    }

    bad_manifests = [
        "not-a-hash  HandwritePy.exe\n",
        f"{'a' * 63}  HandwritePy.exe\n",
        f"{'g' * 64}  HandwritePy.exe\n",
        f"{d1}  ../HandwritePy.exe\n",
        f"{d1}  /abs/HandwritePy.exe\n",
        f"{d1}  C:/HandwritePy.exe\n",
        f"{d1}  sub\\HandwritePy.exe\n",
        f"{d1}  HandwritePy.exe\n{d2}  HandwritePy.exe\n",
    ]
    for bad in bad_manifests:
        with pytest.raises(ValueError):
            updater.parse_sha256sums(bad)


def test_sha256_streaming_and_manifest_verification(tmp_path: Path) -> None:
    payload = b"MZ" + (b"0123456789abcdef" * 1024)
    exe_file = tmp_path / "HandwritePy.exe"
    exe_file.write_bytes(payload)
    expected = hashlib.sha256(payload).hexdigest()

    assert updater.compute_file_sha256(exe_file, chunk_size=128) == expected
    assert updater.verify_file_sha256(exe_file, expected) is True
    assert updater.verify_file_sha256(exe_file, expected.upper()) is True
    assert updater.verify_file_sha256(exe_file, "0" * 64) is False
    assert updater.verify_file_sha256(exe_file, "invalid-hex") is False
    assert updater.verify_file_sha256(tmp_path / "missing.exe", expected) is False

    manifest_ok = f"{expected}  HandwritePy.exe\n"
    res_ok = updater.verify_file_against_manifest(exe_file, manifest_ok)
    assert res_ok == {
        "ok": True,
        "reason": None,
        "expected": expected,
        "actual": expected,
    }

    manifest_bad = f"{'0' * 64}  HandwritePy.exe\n"
    res_bad = updater.verify_file_against_manifest(exe_file, manifest_bad)
    assert res_bad["ok"] is False
    assert res_bad["reason"] == "sha256_mismatch"
    assert res_bad["actual"] == expected

    manifest_missing = f"{expected}  Other.exe\n"
    res_missing = updater.verify_file_against_manifest(exe_file, manifest_missing)
    assert res_missing == {
        "ok": False,
        "reason": "asset_missing_in_manifest",
        "expected": None,
        "actual": None,
    }

    res_no_file = updater.verify_file_against_manifest(
        tmp_path / "HandwritePy.exe.absent",
        manifest_ok,
        asset_name="HandwritePy.exe",
    )
    assert res_no_file == {
        "ok": False,
        "reason": "file_not_found",
        "expected": expected,
        "actual": None,
    }


def test_is_valid_pe_executable(tmp_path: Path) -> None:
    valid_pe = tmp_path / "valid.exe"
    valid_pe.write_bytes(b"MZ\x90\x00")
    assert updater.is_valid_pe_executable(valid_pe) is True

    for name, content in (
        ("zip.exe", b"PK\x03\x04"),
        ("html.exe", b"<!doctype html>"),
        ("short.exe", b"M"),
        ("empty.exe", b""),
    ):
        sample = tmp_path / name
        sample.write_bytes(content)
        assert updater.is_valid_pe_executable(sample) is False

    assert updater.is_valid_pe_executable(tmp_path / "nonexistent.exe") is False
    assert updater.is_valid_pe_executable(tmp_path) is False


def test_asset_redirect_allowlist_and_api_handler_isolation() -> None:
    allowed_urls = (
        "https://github.com/MKDV13/handwrite-py/releases/download/v1.2.0/HandwritePy.exe",
        "https://objects.githubusercontent.com/github-production-release-asset/123/abc",
        "https://release-assets.githubusercontent.com/github-production-release-asset/123/abc",
    )
    blocked_urls = (
        "http://github.com/MKDV13/handwrite-py/releases/download/v1.2.0/HandwritePy.exe",
        "http://objects.githubusercontent.com/asset",
        "https://githubusercontent.com/asset",
        "https://evilgithubusercontent.com/asset",
        "https://objects.githubusercontent.com.evil.com/asset",
        "https://api.github.com/repos/MKDV13/handwrite-py/releases/latest",
        "https://github.com:8443/MKDV13/handwrite-py/releases/latest",
        "https://user:pass@github.com/MKDV13/handwrite-py/releases/latest",
        "https://github.com/MKDV13/handwrite-py/releases/%2e%2e/evil",
        "https://github.com/MKDV13/handwrite-py/releases/a;b",
        "https://github.com/MKDV13/handwrite-py/releases/a\\b",
        "https://github.com/MKDV13/handwrite-py/releases/\r\n",
        "file:///etc/passwd",
        "",
    )

    req = urllib.request.Request(
        "https://github.com/MKDV13/handwrite-py/releases/download/v1.2.0/HandwritePy.exe"
    )
    asset_handler = updater._RestrictedAssetRedirectHandler()
    for url in allowed_urls:
        assert updater.is_allowed_asset_url(url) is True
        redirected = asset_handler.redirect_request(req, None, 302, "Found", {}, url)
        assert redirected is not None and redirected.full_url == url

    for url in blocked_urls:
        assert updater.is_allowed_asset_url(url) is False
        with pytest.raises(urllib.error.HTTPError):
            asset_handler.redirect_request(req, None, 302, "Found", {}, url)

    # Garante que o handler da API continua restrito apenas a api.github.com
    api_handler = bridge_mod._RestrictedUpdateRedirectHandler()
    api_req = urllib.request.Request(bridge_mod.GITHUB_RELEASES_API_URL)
    for asset_only_url in allowed_urls:
        with pytest.raises(urllib.error.HTTPError):
            api_handler.redirect_request(api_req, None, 302, "Found", {}, asset_only_url)


def test_cleanup_orphaned_update_artifacts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Diretorio inexistente: no-op sem criar pasta
    missing_res = updater.cleanup_orphaned_update_artifacts(base_dir=tmp_path)
    assert missing_res["removed"] == []
    assert missing_res["errors"] == []
    assert not (tmp_path / "updates").exists()

    outside_file = tmp_path / "keep_outside.bak"
    outside_file.write_bytes(b"keep")

    updates_dir = tmp_path / "updates"
    updates_dir.mkdir()
    old_bak = updates_dir / "HandwritePy.exe.bak"
    old_bak.write_bytes(b"old-bak")
    old_tmp = updates_dir / "download.tmp"
    old_tmp.write_bytes(b"old-tmp")
    old_part = updates_dir / "asset.part"
    old_part.write_bytes(b"old-part")
    old_exe = updates_dir / "HandwritePy.exe"
    old_exe.write_bytes(b"MZold")
    old_sums = updates_dir / "SHA256SUMS.txt"
    old_sums.write_text("x", encoding="utf-8")
    orphan_subdir = updates_dir / "staging_123"
    orphan_subdir.mkdir()
    (orphan_subdir / "nested.bin").write_bytes(b"nested")
    notes_file = updates_dir / "notes.txt"
    notes_file.write_text("keep", encoding="utf-8")
    fresh_bak = updates_dir / "fresh.bak"
    fresh_bak.write_bytes(b"fresh")

    old_ts = time.time() - 7200.0
    for target in (old_bak, old_tmp, old_part, old_exe, old_sums, orphan_subdir):
        os.utime(target, (old_ts, old_ts))

    res = updater.cleanup_orphaned_update_artifacts(base_dir=tmp_path, max_age_s=60.0)
    assert res["errors"] == []
    for target in (old_bak, old_tmp, old_part, old_exe, old_sums, orphan_subdir):
        assert not target.exists()
    assert fresh_bak.exists()
    assert notes_file.exists()
    assert outside_file.exists()

    # Falha de remocao (OSError) deve ser registrada passivamente sem interromper demais itens
    locked_bak = updates_dir / "locked.bak"
    locked_bak.write_bytes(b"locked")
    removable_bak = updates_dir / "removable.bak"
    removable_bak.write_bytes(b"removable")
    orig_unlink = Path.unlink

    def _flaky_unlink(self: Path, missing_ok: bool = False) -> None:
        if self == locked_bak:
            raise PermissionError("file in use")
        return orig_unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", _flaky_unlink)
    err_res = updater.cleanup_orphaned_update_artifacts(base_dir=tmp_path, max_age_s=0.0)
    assert locked_bak.exists()
    assert not removable_bak.exists()
    assert not fresh_bak.exists()
    assert any(item["path"] == str(locked_bak) for item in err_res["errors"])


def test_build_exe_bat_generates_sha256sums_manifest() -> None:
    bat_text = (ROOT_DIR / "build_exe.bat").read_text(encoding="utf-8")
    assert "HandwritePy.spec" in bat_text
    assert "dist\\SHA256SUMS.txt" in bat_text
    assert "SHA256" in bat_text


# ------------------------------------------------------------------
# Lote U2: download em staging, SHA-256/PE, worker e contratos bridge
# ------------------------------------------------------------------


class _FakeDiskUsage:
    def __init__(self, total: int, used: int, free: int) -> None:
        self.total = total
        self.used = used
        self.free = free


class _FakeStreamResponse:
    def __init__(
        self,
        data: bytes,
        *,
        url: str,
        content_length: int | None = None,
        on_read=None,
    ) -> None:
        self._data = data
        self._pos = 0
        self._url = url
        self._on_read = on_read
        self.headers = {}
        if content_length is not None:
            self.headers["Content-Length"] = str(content_length)

    def geturl(self) -> str:
        return self._url

    def read(self, amt: int = -1) -> bytes:
        if self._on_read is not None:
            self._on_read(self._pos)
        if self._pos >= len(self._data):
            return b""
        if amt is None or amt < 0:
            chunk = self._data[self._pos :]
            self._pos = len(self._data)
            return chunk
        chunk = self._data[self._pos : self._pos + amt]
        self._pos += len(chunk)
        return chunk

    def __enter__(self) -> _FakeStreamResponse:
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        return False


class _FakeAssetOpener:
    def __init__(self, handler, *redirect_handlers) -> None:
        self._handler = handler
        self._redirect_handlers = redirect_handlers

    def open(self, req: urllib.request.Request, timeout: float = 0.0):
        return self._handler(req, timeout, self._redirect_handlers)


_TEST_ASSET_URL = (
    "https://github.com/MKDV13/handwrite-py/releases/download/v1.3.0/HandwritePy.exe"
)
_TEST_SUMS_URL = (
    "https://github.com/MKDV13/handwrite-py/releases/download/v1.3.0/SHA256SUMS.txt"
)
_TEST_CDN_URL = "https://objects.githubusercontent.com/github-production-release-asset/1/exe"


def _patch_generous_disk(monkeypatch: pytest.MonkeyPatch) -> None:
    gb = 1024 * 1024 * 1024
    monkeypatch.setattr(
        updater.shutil,
        "disk_usage",
        lambda _p: _FakeDiskUsage(total=50 * gb, used=10 * gb, free=40 * gb),
    )


def test_sanitize_release_tag_and_extract_release_assets() -> None:
    assert updater.sanitize_release_tag("v1.3.0") == "v1.3.0"
    assert updater.sanitize_release_tag("1.3.0-beta.1") == "1.3.0-beta.1"
    for bad in ("", "..", "../v1", "v1/2", "v1\\2", " v1", "v1 ", "v1\n", "a..b"):
        with pytest.raises(ValueError):
            updater.sanitize_release_tag(bad)

    extracted = updater.extract_release_assets(
        {
            "tag_name": "v1.3.0",
            "assets": [
                {
                    "name": "HandwritePy.exe",
                    "browser_download_url": _TEST_ASSET_URL,
                    "size": 1234,
                },
                {
                    "name": "SHA256SUMS.txt",
                    "browser_download_url": _TEST_SUMS_URL,
                    "size": 90,
                },
            ],
        }
    )
    assert extracted["tag"] == "v1.3.0"
    assert extracted["asset_url"] == _TEST_ASSET_URL
    assert extracted["asset_size"] == 1234
    assert extracted["checksums_url"] == _TEST_SUMS_URL

    untrusted = updater.extract_release_assets(
        {
            "tag_name": "../bad",
            "assets": [
                {
                    "name": "HandwritePy.exe",
                    "browser_download_url": "https://evil.example.com/HandwritePy.exe",
                    "size": True,
                },
                {
                    "name": "SHA256SUMS.txt",
                    "browser_download_url": "http://github.com/MKDV13/handwrite-py/SHA256SUMS.txt",
                },
            ],
        }
    )
    assert untrusted["tag"] is None
    assert untrusted["asset_url"] is None
    assert untrusted["asset_size"] is None
    assert untrusted["checksums_url"] is None


def test_download_and_verify_update_streaming_success_and_exe_untouched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_generous_disk(monkeypatch)
    fake_current_exe = tmp_path / "app" / "HandwritePy.exe"
    fake_current_exe.parent.mkdir(parents=True)
    fake_current_exe.write_bytes(b"MZ-CURRENT-RUNNING")
    monkeypatch.setattr(sys, "executable", str(fake_current_exe))

    payload = b"MZ" + (b"ABCDEFGH" * 256)
    digest = hashlib.sha256(payload).hexdigest()
    manifest = f"{digest}  HandwritePy.exe\n".encode("utf-8")

    def _handler(req, _timeout, _redirects):
        if req.full_url == _TEST_SUMS_URL:
            return _FakeStreamResponse(manifest, url=_TEST_SUMS_URL)
        return _FakeStreamResponse(
            payload,
            url=_TEST_CDN_URL,
            content_length=len(payload),
        )

    monkeypatch.setattr(
        updater.urllib.request,
        "build_opener",
        lambda *handlers: _FakeAssetOpener(_handler, *handlers),
    )

    progress_events: list[dict] = []
    res = updater.download_and_verify_update(
        base_dir=tmp_path / "data",
        tag="v1.3.0",
        asset_url=_TEST_ASSET_URL,
        checksums_url=_TEST_SUMS_URL,
        expected_size=len(payload),
        chunk_size=512,
        progress_callback=progress_events.append,
    )

    expected_staged = (
        tmp_path / "data" / "updates" / "staging" / "v1.3.0" / "HandwritePy.exe"
    ).resolve()
    assert res["ok"] is True
    assert res["tag"] == "v1.3.0"
    assert res["sha256"] == digest
    assert res["bytes_downloaded"] == len(payload)
    assert Path(res["staged_path"]).resolve() == expected_staged
    assert expected_staged.read_bytes() == payload
    assert not expected_staged.with_name("HandwritePy.exe.part").exists()
    assert fake_current_exe.read_bytes() == b"MZ-CURRENT-RUNNING"

    dl_events = [e for e in progress_events if e["status"] == "downloading"]
    assert len(dl_events) >= 4
    assert dl_events[-1]["bytes_downloaded"] == len(payload)
    assert dl_events[-1]["percent"] == 100.0
    assert any(e["status"] == "verifying" for e in progress_events)


def test_download_and_verify_update_cancel_cleans_part(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import threading

    _patch_generous_disk(monkeypatch)
    payload = b"MZ" + (b"12345678" * 512)
    digest = hashlib.sha256(payload).hexdigest()
    manifest = f"{digest}  HandwritePy.exe\n".encode("utf-8")
    cancel_ev = threading.Event()

    def _handler(req, _timeout, _redirects):
        if req.full_url == _TEST_SUMS_URL:
            return _FakeStreamResponse(manifest, url=_TEST_SUMS_URL)
        return _FakeStreamResponse(payload, url=_TEST_CDN_URL, content_length=len(payload))

    monkeypatch.setattr(
        updater.urllib.request,
        "build_opener",
        lambda *handlers: _FakeAssetOpener(_handler, *handlers),
    )

    def _on_progress(event: dict) -> None:
        if event.get("bytes_downloaded", 0) >= 512:
            cancel_ev.set()

    with pytest.raises(updater.UpdateDownloadCancelled):
        updater.download_and_verify_update(
            base_dir=tmp_path,
            tag="v1.3.0",
            asset_url=_TEST_ASSET_URL,
            checksums_url=_TEST_SUMS_URL,
            chunk_size=512,
            cancel_event=cancel_ev,
            progress_callback=_on_progress,
        )

    tag_dir = tmp_path / "updates" / "staging" / "v1.3.0"
    assert not (tag_dir / "HandwritePy.exe.part").exists()
    assert not (tag_dir / "HandwritePy.exe").exists()


def test_download_and_verify_update_fail_closed_manifest_hash_and_pe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import io

    _patch_generous_disk(monkeypatch)
    pe_payload = b"MZ" + b"0" * 1024
    pe_digest = hashlib.sha256(pe_payload).hexdigest()
    non_pe_payload = b"PK\x03\x04" + b"0" * 1024
    non_pe_digest = hashlib.sha256(non_pe_payload).hexdigest()

    # 1. Sem checksums_url -> fail-closed
    with pytest.raises(updater.UpdateDownloadError) as exc_none:
        updater.download_and_verify_update(
            base_dir=tmp_path,
            tag="v1.3.0",
            asset_url=_TEST_ASSET_URL,
            checksums_url=None,
        )
    assert exc_none.value.code == "checksums_missing"

    cases = [
        ("404", b"ignored", "checksums_missing"),
        ("invalid", b"corrupt-manifest-line\n", "checksums_invalid"),
        ("missing_entry", f"{pe_digest}  OtherApp.exe\n".encode("utf-8"), "checksums_missing"),
        ("mismatch", f"{'0' * 64}  HandwritePy.exe\n".encode("utf-8"), "sha256_mismatch"),
        ("bad_pe", f"{non_pe_digest}  HandwritePy.exe\n".encode("utf-8"), "invalid_pe"),
    ]
    for case_name, manifest_bytes, expected_code in cases:
        case_dir = tmp_path / case_name
        body = non_pe_payload if case_name == "bad_pe" else pe_payload

        def _handler(req, _timeout, _redirects, _case=case_name, _m=manifest_bytes, _b=body):
            if req.full_url == _TEST_SUMS_URL:
                if _case == "404":
                    raise urllib.error.HTTPError(
                        _TEST_SUMS_URL, 404, "Not Found", {}, io.BytesIO(b"")
                    )
                return _FakeStreamResponse(_m, url=_TEST_SUMS_URL)
            return _FakeStreamResponse(_b, url=_TEST_CDN_URL, content_length=len(_b))

        monkeypatch.setattr(
            updater.urllib.request,
            "build_opener",
            lambda *handlers, _h=_handler: _FakeAssetOpener(_h, *handlers),
        )
        with pytest.raises(updater.UpdateDownloadError) as exc_info:
            updater.download_and_verify_update(
                base_dir=case_dir,
                tag="v1.3.0",
                asset_url=_TEST_ASSET_URL,
                checksums_url=_TEST_SUMS_URL,
            )
        assert exc_info.value.code == expected_code
        tag_dir = case_dir / "updates" / "staging" / "v1.3.0"
        assert not (tag_dir / "HandwritePy.exe.part").exists()
        assert not (tag_dir / "HandwritePy.exe").exists()


def test_download_and_verify_update_redirects_limits_and_disk_space(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_generous_disk(monkeypatch)
    payload = b"MZ" + b"Z" * 1024
    digest = hashlib.sha256(payload).hexdigest()
    manifest = f"{digest}  HandwritePy.exe\n".encode("utf-8")

    # 1. Redirect fora da allowlist bloqueado via _RestrictedAssetRedirectHandler real
    def _evil_redirect_handler(req, _timeout, redirect_handlers):
        if req.full_url == _TEST_SUMS_URL:
            return _FakeStreamResponse(manifest, url=_TEST_SUMS_URL)
        redirect_handlers[0].redirect_request(
            req, None, 302, "Found", {}, "https://evil.example.com/HandwritePy.exe"
        )
        raise AssertionError("Should have raised redirect error")

    monkeypatch.setattr(
        updater.urllib.request,
        "build_opener",
        lambda *handlers: _FakeAssetOpener(_evil_redirect_handler, *handlers),
    )
    with pytest.raises(updater.UpdateDownloadError) as exc_redir:
        updater.download_and_verify_update(
            base_dir=tmp_path / "evil_redir",
            tag="v1.3.0",
            asset_url=_TEST_ASSET_URL,
            checksums_url=_TEST_SUMS_URL,
        )
    assert exc_redir.value.code == "redirect_not_allowed"

    # 2. Redirect permitido para objects.githubusercontent.com funciona
    def _ok_redirect_handler(req, _timeout, redirect_handlers):
        if req.full_url == _TEST_SUMS_URL:
            return _FakeStreamResponse(manifest, url=_TEST_SUMS_URL)
        redirected = redirect_handlers[0].redirect_request(
            req, None, 302, "Found", {}, _TEST_CDN_URL
        )
        assert redirected is not None and redirected.full_url == _TEST_CDN_URL
        return _FakeStreamResponse(
            payload, url=redirected.full_url, content_length=len(payload)
        )

    monkeypatch.setattr(
        updater.urllib.request,
        "build_opener",
        lambda *handlers: _FakeAssetOpener(_ok_redirect_handler, *handlers),
    )
    ok_res = updater.download_and_verify_update(
        base_dir=tmp_path / "ok_redir",
        tag="v1.3.0",
        asset_url=_TEST_ASSET_URL,
        checksums_url=_TEST_SUMS_URL,
    )
    assert ok_res["ok"] is True

    # 3. Oversized via Content-Length e via streaming sem Content-Length
    def _oversized_cl_handler(req, _timeout, _redirects):
        if req.full_url == _TEST_SUMS_URL:
            return _FakeStreamResponse(manifest, url=_TEST_SUMS_URL)
        return _FakeStreamResponse(payload, url=_TEST_CDN_URL, content_length=5000)

    monkeypatch.setattr(
        updater.urllib.request,
        "build_opener",
        lambda *handlers: _FakeAssetOpener(_oversized_cl_handler, *handlers),
    )
    with pytest.raises(updater.UpdateDownloadError) as exc_cl:
        updater.download_and_verify_update(
            base_dir=tmp_path / "over_cl",
            tag="v1.3.0",
            asset_url=_TEST_ASSET_URL,
            checksums_url=_TEST_SUMS_URL,
            max_bytes=2000,
        )
    assert exc_cl.value.code == "file_too_large"

    def _oversized_stream_handler(req, _timeout, _redirects):
        if req.full_url == _TEST_SUMS_URL:
            return _FakeStreamResponse(manifest, url=_TEST_SUMS_URL)
        return _FakeStreamResponse(payload, url=_TEST_CDN_URL, content_length=None)

    monkeypatch.setattr(
        updater.urllib.request,
        "build_opener",
        lambda *handlers: _FakeAssetOpener(_oversized_stream_handler, *handlers),
    )
    with pytest.raises(updater.UpdateDownloadError) as exc_st:
        updater.download_and_verify_update(
            base_dir=tmp_path / "over_stream",
            tag="v1.3.0",
            asset_url=_TEST_ASSET_URL,
            checksums_url=_TEST_SUMS_URL,
            max_bytes=128,
            chunk_size=64,
        )
    assert exc_st.value.code == "file_too_large"
    assert not (
        tmp_path / "over_stream" / "updates" / "staging" / "v1.3.0" / "HandwritePy.exe.part"
    ).exists()

    # 4. Falta de espaco livre em disco
    monkeypatch.setattr(
        updater.shutil,
        "disk_usage",
        lambda _p: _FakeDiskUsage(total=1024 * 1024, used=1000 * 1024, free=1024),
    )
    with pytest.raises(updater.UpdateDownloadError) as exc_disk:
        updater.download_and_verify_update(
            base_dir=tmp_path / "low_disk",
            tag="v1.3.0",
            asset_url=_TEST_ASSET_URL,
            checksums_url=_TEST_SUMS_URL,
        )
    assert exc_disk.value.code == "insufficient_disk_space"


def test_bridge_update_download_lifecycle_and_constraints(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json
    import threading

    # Reexports esperados na bridge
    for name in (
        "UPDATE_ASSET_FILENAME",
        "UPDATE_CHECKSUMS_FILENAME",
        "UPDATE_MAX_DOWNLOAD_BYTES",
        "UpdateDownloadCancelled",
        "UpdateDownloadError",
        "UpdateDownloadManager",
        "download_and_verify_update",
        "extract_release_assets",
        "sanitize_release_tag",
    ):
        assert hasattr(bridge_mod, name)

    # __init__ NAO faz chamadas de rede
    def _forbid_network(*args, **kwargs):
        raise AssertionError("Network call forbidden during HandwriteBridge.__init__")

    monkeypatch.setattr(urllib.request, "build_opener", _forbid_network)
    monkeypatch.setattr(urllib.request, "urlopen", _forbid_network)
    bridge = HandwriteBridge(base_dir=tmp_path)
    monkeypatch.undo()

    # Bloqueado quando can_self_update=False
    monkeypatch.setattr(
        bridge_mod,
        "get_update_capabilities",
        lambda base_dir=None: {"can_self_update": False, "reason": "not_frozen"},
    )
    blocked = bridge.start_update_download(tag="v1.3.0")
    assert blocked["ok"] is False
    assert blocked["error_code"] == "not_capable"

    # Fluxo completo com can_self_update=True
    _patch_generous_disk(monkeypatch)
    monkeypatch.setattr(
        bridge_mod,
        "get_update_capabilities",
        lambda base_dir=None: {"can_self_update": True, "reason": None},
    )

    payload = b"MZ" + b"Q" * 1024
    digest = hashlib.sha256(payload).hexdigest()
    manifest = f"{digest}  HandwritePy.exe\n".encode("utf-8")
    api_json = json.dumps(
        {
            "tag_name": "v9.9.0",
            "html_url": "https://github.com/MKDV13/handwrite-py/releases/tag/v9.9.0",
            "assets": [
                {
                    "name": "HandwritePy.exe",
                    "browser_download_url": _TEST_ASSET_URL,
                    "size": len(payload),
                },
                {
                    "name": "SHA256SUMS.txt",
                    "browser_download_url": _TEST_SUMS_URL,
                    "size": len(manifest),
                },
            ],
        }
    ).encode("utf-8")

    def _api_handler(req, _timeout, _redirects):
        return _FakeStreamResponse(api_json, url=bridge_mod.GITHUB_RELEASES_API_URL)

    monkeypatch.setattr(
        bridge_mod.urllib.request,
        "build_opener",
        lambda *handlers: _FakeAssetOpener(_api_handler, *handlers),
    )
    check_res = bridge.check_for_updates(manual=False)
    assert set(check_res.keys()) == {
        "ok",
        "has_update",
        "current_version",
        "latest_version",
        "release_url",
        "error",
        "channel",
    }
    assert check_res["ok"] is True
    assert check_res["has_update"] is True

    def _asset_handler(req, _timeout, _redirects):
        if req.full_url == _TEST_SUMS_URL:
            return _FakeStreamResponse(manifest, url=_TEST_SUMS_URL)
        return _FakeStreamResponse(payload, url=_TEST_CDN_URL, content_length=len(payload))

    monkeypatch.setattr(
        updater.urllib.request,
        "build_opener",
        lambda *handlers: _FakeAssetOpener(_asset_handler, *handlers),
    )
    start_res = bridge.start_update_download()
    assert start_res["ok"] is True
    assert bridge._get_update_download_manager().wait(timeout=5.0) is True
    final_status = bridge.get_update_download_status()
    assert final_status["ok"] is True
    assert final_status["status"] == "ready"
    assert final_status["sha256"] == digest
    assert Path(final_status["staged_path"]).read_bytes() == payload

    # Conflito download_in_progress e cancelamento via bridge
    gate = threading.Event()
    entered = threading.Event()

    def _slow_handler(req, _timeout, _redirects):
        if req.full_url == _TEST_SUMS_URL:
            return _FakeStreamResponse(manifest, url=_TEST_SUMS_URL)

        def _pause(_pos: int) -> None:
            entered.set()
            gate.wait(timeout=5.0)

        return _FakeStreamResponse(
            payload,
            url=_TEST_CDN_URL,
            content_length=len(payload),
            on_read=_pause,
        )

    monkeypatch.setattr(
        updater.urllib.request,
        "build_opener",
        lambda *handlers: _FakeAssetOpener(_slow_handler, *handlers),
    )
    res1 = bridge.start_update_download(
        tag="v9.9.1",
        asset_url=_TEST_ASSET_URL,
        checksums_url=_TEST_SUMS_URL,
    )
    assert res1["ok"] is True
    assert entered.wait(timeout=5.0) is True

    conflict = bridge.start_update_download(
        tag="v9.9.2",
        asset_url=_TEST_ASSET_URL,
        checksums_url=_TEST_SUMS_URL,
    )
    assert conflict["ok"] is False
    assert conflict["error_code"] == "download_in_progress"

    cancel_res = bridge.cancel_update_download()
    assert cancel_res["ok"] is True
    gate.set()
    assert bridge._get_update_download_manager().wait(timeout=5.0) is True
    after_cancel = bridge.get_update_download_status()
    assert after_cancel["status"] == "cancelled"
    assert after_cancel["cancelled"] is True
    assert not (
        tmp_path / "updates" / "staging" / "v9.9.1" / "HandwritePy.exe.part"
    ).exists()


# ------------------------------------------------------------------
# Lote U3: helper externo, swap/rollback, pos-boot e encerramento
# ------------------------------------------------------------------


def _stage_fake_exe(base_dir: Path, tag: str, payload: bytes) -> tuple[Path, str]:
    staged = base_dir / "updates" / "staging" / tag / "HandwritePy.exe"
    staged.parent.mkdir(parents=True, exist_ok=True)
    staged.write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()
    return staged.resolve(), digest


def test_apply_update_blocked_when_not_capable_and_dev(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base_dir = tmp_path / "data"
    base_dir.mkdir()
    staged, digest = _stage_fake_exe(base_dir, "v1.4.0", b"MZ-NEW-BUILD")

    # Modo dev (nao-frozen): bloqueia tanto helper direto quanto bridge
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    with pytest.raises(updater.UpdateApplyError) as exc_info:
        updater.launch_apply_update_helper(
            base_dir=base_dir,
            tag="v1.4.0",
            staged_path=staged,
            expected_sha256=digest,
        )
    assert exc_info.value.code == "not_capable"
    assert not list((base_dir / "updates").glob("apply_*.ps1"))

    bridge = HandwriteBridge(base_dir=base_dir)
    release_url = "https://github.com/MKDV13/handwrite-py/releases/tag/v1.4.0"
    bridge._store_last_release_metadata(
        {"tag_name": "v1.4.0", "assets": []},
        tag_name="v1.4.0",
        latest_version="1.4.0",
        release_url=release_url,
    )
    res_dev = bridge.apply_staged_update(tag="v1.4.0")
    assert res_dev["ok"] is False
    assert res_dev["error_code"] == "not_capable"
    assert res_dev["reason"] == "not_frozen"
    assert res_dev["release_url"] == release_url

    # Diretorio do executavel nao gravavel: bloqueia mantendo fallback
    exe_dir = tmp_path / "ro_bin"
    exe_dir.mkdir()
    exe_file = exe_dir / "HandwritePy.exe"
    exe_file.write_bytes(b"MZ-OLD-BUILD")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(sys, "executable", str(exe_file))
    monkeypatch.setattr(
        updater,
        "_is_dir_writable",
        lambda path: Path(path).resolve() == base_dir.resolve(),
    )
    res_ro = bridge.apply_staged_update(tag="v1.4.0")
    assert res_ro["ok"] is False
    assert res_ro["error_code"] == "not_capable"
    assert res_ro["reason"] == "exe_dir_not_writable"
    assert res_ro["release_url"] == release_url
    assert not list((base_dir / "updates").glob("apply_*.ps1"))


def test_apply_update_env_script_and_detached_popen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import subprocess

    exe_dir = tmp_path / "app with spaces & chars"
    exe_dir.mkdir()
    target_exe = exe_dir / "HandwritePy.exe"
    target_exe.write_bytes(b"MZ-CURRENT")

    base_dir = tmp_path / "data dir"
    base_dir.mkdir()
    new_payload = b"MZ-NEXT-RELEASE-12345"
    staged, digest = _stage_fake_exe(base_dir, "v1.4.0", new_payload)

    # Rejeicoes fail-closed: path traversal, invalid_pe, sha256_mismatch
    outside_exe = tmp_path / "outside.exe"
    outside_exe.write_bytes(b"MZ-OUTSIDE")
    with pytest.raises(updater.UpdateApplyError) as exc_trav:
        updater.resolve_staged_update(base_dir=base_dir, staged_path=outside_exe)
    assert exc_trav.value.code == "invalid_staging_path"

    bad_pe_file = base_dir / "updates" / "staging" / "v1.4.1" / "HandwritePy.exe"
    bad_pe_file.parent.mkdir(parents=True)
    bad_pe_file.write_bytes(b"NOT-A-PE")
    with pytest.raises(updater.UpdateApplyError) as exc_pe:
        updater.resolve_staged_update(base_dir=base_dir, tag="v1.4.1")
    assert exc_pe.value.code == "invalid_pe"

    with pytest.raises(updater.UpdateApplyError) as exc_sha:
        updater.resolve_staged_update(
            base_dir=base_dir,
            tag="v1.4.0",
            expected_sha256="0" * 64,
        )
    assert exc_sha.value.code == "sha256_mismatch"

    # Mock de ambiente frozen win32 gravavel e captura do Popen
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(sys, "executable", str(target_exe))
    monkeypatch.setattr(
        updater,
        "resolve_powershell_executable",
        lambda: r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe",
    )

    captured: dict[str, object] = {}

    class _FakeProc:
        pid = 42424

    def _fake_popen(cmd, **kwargs):
        captured["cmd"] = cmd
        captured["kwargs"] = kwargs
        return _FakeProc()

    monkeypatch.setattr(updater.subprocess, "Popen", _fake_popen)

    res = updater.launch_apply_update_helper(
        base_dir=base_dir,
        tag="v1.4.0",
        staged_path=staged,
        expected_sha256=digest,
        child_pid=1111,
        parent_pid=2222,
        relaunch=True,
        apply_id="unit1234",
    )

    assert res["ok"] is True
    assert res["helper_pid"] == 42424
    script_path = Path(res["script_path"])
    assert script_path.is_file()
    assert script_path.name == "apply_unit1234.ps1"
    script_body = script_path.read_text(encoding="ascii")

    # Nenhum caminho ou PID interpolado no corpo do script
    assert str(target_exe) not in script_body
    assert str(staged) not in script_body
    assert "1111" not in script_body
    assert "2222" not in script_body
    assert "$env:HW_UPDATE_TARGET_EXE" in script_body
    assert "$env:HW_UPDATE_STAGED_EXE" in script_body
    assert "$env:HW_UPDATE_CHILD_PID" in script_body
    assert "$env:HW_UPDATE_PARENT_PID" in script_body

    cmd = captured["cmd"]
    kwargs = captured["kwargs"]
    assert isinstance(cmd, list)
    assert "-File" in cmd and str(script_path) in cmd
    assert str(target_exe) not in " ".join(cmd)

    detached_flag = getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
    new_group_flag = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
    no_window_flag = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    expected_flags = new_group_flag | no_window_flag
    assert kwargs["creationflags"] == expected_flags
    assert (kwargs["creationflags"] & new_group_flag) == new_group_flag
    assert (kwargs["creationflags"] & no_window_flag) == no_window_flag
    assert (kwargs["creationflags"] & detached_flag) == 0
    assert kwargs["close_fds"] is True
    assert kwargs["stdin"] is subprocess.DEVNULL
    assert kwargs["stdout"] is subprocess.DEVNULL
    assert kwargs["stderr"] is subprocess.DEVNULL

    env = kwargs["env"]
    assert env["HW_UPDATE_TARGET_EXE"] == str(target_exe.resolve())
    assert env["HW_UPDATE_STAGED_EXE"] == str(staged.resolve())
    assert env["HW_UPDATE_BACKUP_EXE"] == str(
        target_exe.with_name("HandwritePy.exe.bak").resolve()
    )
    assert env["HW_UPDATE_LOG_PATH"] == str(
        (base_dir / "updates" / updater.UPDATE_LAST_LOG_FILENAME).resolve()
    )
    assert env["HW_UPDATE_SCRIPT_PATH"] == str(script_path.resolve())
    assert env["HW_UPDATE_CHILD_PID"] == "1111"
    assert env["HW_UPDATE_PARENT_PID"] == "2222"
    assert env["HW_UPDATE_EXPECTED_SHA256"] == digest
    assert env["HW_UPDATE_RELAUNCH"] == "1"

    # Reexports esperados na bridge
    for name in (
        "UPDATE_LAST_LOG_FILENAME",
        "UpdateApplyError",
        "build_apply_update_env",
        "cleanup_post_update_backup",
        "create_apply_update_script",
        "detect_bootloader_pid",
        "get_detached_creationflags",
        "launch_apply_update_helper",
        "render_apply_update_script",
        "resolve_staged_update",
    ):
        assert hasattr(bridge_mod, name)


@pytest.mark.skipif(sys.platform != "win32", reason="Helper PowerShell especifico do Windows")
def test_apply_helper_script_swap_and_rollback_simulation(tmp_path: Path) -> None:
    import subprocess

    ps_exe = updater.resolve_powershell_executable()

    # PID garantidamente encerrado para nao esperar processos reais
    finished = subprocess.Popen([sys.executable, "-c", "pass"])
    finished.wait(timeout=10)
    dead_pid = finished.pid

    # 1. Cenario de sucesso: move atual -> .bak, promove staged, grava log, remove script
    ok_dir = tmp_path / "case_ok"
    ok_bin = ok_dir / "bin"
    ok_bin.mkdir(parents=True)
    ok_target = ok_bin / "HandwritePy.exe"
    ok_target.write_bytes(b"MZ-OLD-V1")
    ok_bak = ok_bin / "HandwritePy.exe.bak"
    ok_base = ok_dir / "data"
    ok_staged, ok_digest = _stage_fake_exe(ok_base, "v2.0.0", b"MZ-NEW-V2")
    ok_log = ok_base / "updates" / updater.UPDATE_LAST_LOG_FILENAME
    ok_script = updater.create_apply_update_script(ok_base, apply_id="okcase01")
    ok_env = updater.build_apply_update_env(
        target_exe=ok_target,
        staged_exe=ok_staged,
        backup_exe=ok_bak,
        log_path=ok_log,
        script_path=ok_script,
        child_pid=dead_pid,
        parent_pid=0,
        expected_sha256=ok_digest,
        wait_timeout_s=5,
        lock_retries=5,
        lock_delay_ms=50,
        relaunch=False,
    )
    proc_ok = subprocess.run(
        [ps_exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(ok_script)],
        env=ok_env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc_ok.returncode == 0, proc_ok.stderr or proc_ok.stdout
    assert ok_target.read_bytes() == b"MZ-NEW-V2"
    assert ok_bak.read_bytes() == b"MZ-OLD-V1"
    assert not ok_staged.exists()
    assert not ok_script.exists()
    ok_log_text = ok_log.read_text(encoding="utf-8")
    assert "Promoted staged executable" in ok_log_text

    # 2. Cenario de rollback: lock de leitura no staged impede move -> restaura .bak
    rb_dir = tmp_path / "case_rollback"
    rb_bin = rb_dir / "bin"
    rb_bin.mkdir(parents=True)
    rb_target = rb_bin / "HandwritePy.exe"
    rb_target.write_bytes(b"MZ-ORIGINAL-SAFE")
    rb_bak = rb_bin / "HandwritePy.exe.bak"
    rb_base = rb_dir / "data"
    rb_staged, rb_digest = _stage_fake_exe(rb_base, "v2.0.1", b"MZ-LOCKED-NEW")
    rb_log = rb_base / "updates" / updater.UPDATE_LAST_LOG_FILENAME
    rb_script = updater.create_apply_update_script(rb_base, apply_id="rbcase01")
    rb_env = updater.build_apply_update_env(
        target_exe=rb_target,
        staged_exe=rb_staged,
        backup_exe=rb_bak,
        log_path=rb_log,
        script_path=rb_script,
        child_pid=dead_pid,
        parent_pid=0,
        expected_sha256=rb_digest,
        wait_timeout_s=5,
        lock_retries=2,
        lock_delay_ms=50,
        relaunch=False,
    )
    with rb_staged.open("rb"):
        proc_rb = subprocess.run(
            [ps_exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(rb_script)],
            env=rb_env,
            capture_output=True,
            text=True,
            timeout=30,
        )
    assert proc_rb.returncode == 1
    assert rb_target.read_bytes() == b"MZ-ORIGINAL-SAFE"
    assert not rb_bak.exists()
    assert not rb_script.exists()
    rb_log_text = rb_log.read_text(encoding="utf-8")
    assert "Update apply failed" in rb_log_text
    assert "Rollback succeeded" in rb_log_text

    # 3. Cenario de SHA-256 invalido: aborta sem tocar no executavel atual
    bad_dir = tmp_path / "case_badsha"
    bad_bin = bad_dir / "bin"
    bad_bin.mkdir(parents=True)
    bad_target = bad_bin / "HandwritePy.exe"
    bad_target.write_bytes(b"MZ-KEEP-ME")
    bad_bak = bad_bin / "HandwritePy.exe.bak"
    bad_base = bad_dir / "data"
    bad_staged, _ = _stage_fake_exe(bad_base, "v2.0.2", b"MZ-TAMPERED")
    bad_log = bad_base / "updates" / updater.UPDATE_LAST_LOG_FILENAME
    bad_script = updater.create_apply_update_script(bad_base, apply_id="badsha01")
    bad_env = updater.build_apply_update_env(
        target_exe=bad_target,
        staged_exe=bad_staged,
        backup_exe=bad_bak,
        log_path=bad_log,
        script_path=bad_script,
        child_pid=dead_pid,
        parent_pid=0,
        expected_sha256="f" * 64,
        wait_timeout_s=5,
        lock_retries=2,
        lock_delay_ms=50,
        relaunch=False,
    )
    proc_bad = subprocess.run(
        [ps_exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(bad_script)],
        env=bad_env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc_bad.returncode == 1
    assert bad_target.read_bytes() == b"MZ-KEEP-ME"
    assert not bad_bak.exists()
    assert not bad_script.exists()
    assert "SHA-256 mismatch" in bad_log.read_text(encoding="utf-8")


def test_cleanup_post_update_backup_and_boot_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Modo dev: no-op sem criar ou remover nada
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    dev_res = updater.cleanup_post_update_backup(base_dir=tmp_path, cleanup_updates_dir=True)
    assert dev_res["removed_backup"] is False
    assert dev_res["errors"] == []

    # Modo frozen: remove HandwritePy.exe.bak, staging e scripts, preservando last_update.log
    exe_dir = tmp_path / "app"
    exe_dir.mkdir()
    exe_file = exe_dir / "HandwritePy.exe"
    exe_file.write_bytes(b"MZ-NEW")
    bak_file = exe_dir / "HandwritePy.exe.bak"
    bak_file.write_bytes(b"MZ-OLD")

    base_dir = tmp_path / "data"
    staged_file, _ = _stage_fake_exe(base_dir, "v2.0.0", b"MZ-NEW")
    leftover_script = updater.create_apply_update_script(base_dir, apply_id="stale01")
    last_log = base_dir / "updates" / updater.UPDATE_LAST_LOG_FILENAME
    last_log.write_text("previous update ok\n", encoding="utf-8")

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe_file))

    boot_res = updater.cleanup_post_update_backup(base_dir=base_dir, cleanup_updates_dir=True)
    assert boot_res["removed_backup"] is True
    assert boot_res["errors"] == []
    assert not bak_file.exists()
    assert exe_file.exists()
    assert not staged_file.exists()
    assert not leftover_script.exists()
    assert last_log.is_file()
    assert last_log.read_text(encoding="utf-8") == "previous update ok\n"

    # PermissionError deve ser tratado passivamente
    bak_file.write_bytes(b"MZ-LOCKED")
    orig_unlink = Path.unlink

    def _deny_bak(self: Path, missing_ok: bool = False) -> None:
        if self == bak_file:
            raise PermissionError("locked")
        return orig_unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", _deny_bak)
    err_res = updater.cleanup_post_update_backup(exe_path=exe_file, base_dir=base_dir)
    assert err_res["removed_backup"] is False
    assert any(item["path"] == str(bak_file.resolve()) for item in err_res["errors"])
    assert bak_file.exists()


def test_bridge_apply_staged_update_cleans_drops_and_destroys_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import base64

    events: list[str] = []

    class _FakeWindow:
        def destroy(self) -> None:
            events.append("destroy")

    base_dir = tmp_path / "data"
    base_dir.mkdir()
    staged, digest = _stage_fake_exe(base_dir, "v2.5.0", b"MZ-STAGED-OK")

    bridge = HandwriteBridge(base_dir=base_dir, window=_FakeWindow())

    # Cria diretorio temporario real de drop
    drop_res = bridge.receive_dropped_files(
        [
            {
                "name": "scan.png",
                "data_b64": base64.b64encode(b"\x89PNG\r\n\x1a\n").decode("ascii"),
            }
        ],
        kind="scan",
    )
    assert drop_res["ok"] is True
    drop_temp_dir = bridge._drop_temp_dir
    assert drop_temp_dir is not None and drop_temp_dir.is_dir()

    orig_cleanup = bridge._cleanup_dropped_temp_files

    def _tracked_cleanup(*args, **kwargs):
        events.append("cleanup_drops")
        return orig_cleanup(*args, **kwargs)

    monkeypatch.setattr(bridge, "_cleanup_dropped_temp_files", _tracked_cleanup)
    monkeypatch.setattr(
        bridge_mod,
        "get_update_capabilities",
        lambda base_dir=None: {
            "can_self_update": True,
            "reason": None,
            "exe_path": str((tmp_path / "HandwritePy.exe").resolve()),
        },
    )

    # Sem download pronto e sem tag -> not_ready
    not_ready = bridge.apply_staged_update()
    assert not_ready["ok"] is False
    assert not_ready["error_code"] == "not_ready"

    # Simula estado ready no manager
    manager = bridge._get_update_download_manager()
    with manager._lock:
        manager._status = "ready"
        manager._tag = "v2.5.0"
        manager._version = "2.5.0"
        manager._staged_path = str(staged)
        manager._sha256 = digest

    monkeypatch.setattr(
        bridge_mod,
        "launch_apply_update_helper",
        lambda **kwargs: {
            "ok": True,
            "tag": kwargs["tag"],
            "helper_pid": 9999,
            "script_path": str(base_dir / "updates" / "apply_fake.ps1"),
            "target_exe": str(tmp_path / "HandwritePy.exe"),
            "backup_exe": str(tmp_path / "HandwritePy.exe.bak"),
            "staged_path": str(staged),
            "log_path": str(base_dir / "updates" / updater.UPDATE_LAST_LOG_FILENAME),
            "sha256": digest,
        },
    )

    apply_res = bridge.apply_staged_update(close_delay_s=0.0)
    assert apply_res["ok"] is True
    assert apply_res["applying"] is True
    assert apply_res["helper_pid"] == 9999
    assert apply_res["tag"] == "v2.5.0"
    assert not drop_temp_dir.exists()
    assert events.index("cleanup_drops") < events.index("destroy")

    # Segunda invocacao simultanea deve ser bloqueada
    second_res = bridge.apply_staged_update(close_delay_s=0.0)
    assert second_res["ok"] is False
    assert second_res["error_code"] == "apply_in_progress"


def test_build_apply_update_env_cleans_pyinstaller_vars_and_meipass_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target_exe = tmp_path / "app" / "HandwritePy.exe"
    staged_exe = tmp_path / "staging" / "HandwritePy.exe"
    backup_exe = tmp_path / "app" / "HandwritePy.exe.bak"
    log_path = tmp_path / "updates" / updater.UPDATE_LAST_LOG_FILENAME
    script_path = tmp_path / "updates" / "apply_envtest.ps1"

    meipass_dir = tmp_path / "Temp" / "_MEI12345"
    nested_dir = meipass_dir / "nested"
    win_sys32 = r"C:\Windows\System32"
    tools_bin = r"C:\Tools\Bin"
    meipass_str = str(meipass_dir)
    path_entries = [
        win_sys32,
        meipass_str,
        meipass_str.lower() + "\\",
        meipass_str.replace("\\", "/").upper(),
        f'"{meipass_str}"',
        str(nested_dir),
        tools_bin,
    ]
    base_env = {
        "_PYI_ARCHIVE_FILE": r"C:\old\HandwritePy.exe",
        "_PYI_APPLICATION_HOME_DIR": str(meipass_dir),
        "_PYI_PARENT_PROCESS_LEVEL": "1",
        "_PYI_SPLASH_IPC": "12345",
        "_pyi_extra": "should_be_removed",
        "_MEIPASS2": str(meipass_dir),
        "_meipass2": "lowercase_should_be_removed",
        "PYINSTALLER_RESET_ENVIRONMENT": "0",
        "KEEP_ME": "yes",
        "Path": ";".join(path_entries),
    }
    original_snapshot = dict(base_env)

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(sys, "_MEIPASS", meipass_str, raising=False)

    env = updater.build_apply_update_env(
        target_exe=target_exe,
        staged_exe=staged_exe,
        backup_exe=backup_exe,
        log_path=log_path,
        script_path=script_path,
        child_pid=1234,
        parent_pid=5678,
        relaunch=True,
        base_env=base_env,
    )

    assert base_env == original_snapshot
    assert not any(k.upper().startswith("_PYI_") for k in env)
    assert not any(k.upper() == "_MEIPASS2" for k in env)
    assert env["PYINSTALLER_RESET_ENVIRONMENT"] == "1"
    assert env["KEEP_ME"] == "yes"
    assert env["Path"] == ";".join([win_sys32, str(nested_dir), tools_bin])

    # Sem sys._MEIPASS: PATH deve permanecer intacto, mas _PYI_*/_MEIPASS2 removidos
    monkeypatch.delattr(sys, "_MEIPASS", raising=False)
    env_no_meipass = updater.build_apply_update_env(
        target_exe=target_exe,
        staged_exe=staged_exe,
        backup_exe=backup_exe,
        log_path=log_path,
        script_path=script_path,
        child_pid=1234,
        parent_pid=0,
        relaunch=True,
        base_env=base_env,
    )
    assert not any(k.upper().startswith("_PYI_") for k in env_no_meipass)
    assert not any(k.upper() == "_MEIPASS2" for k in env_no_meipass)
    assert env_no_meipass["PYINSTALLER_RESET_ENVIRONMENT"] == "1"
    assert env_no_meipass["Path"] == base_env["Path"]


def test_render_apply_update_script_cleans_relaunch_env_static() -> None:
    script = updater.render_apply_update_script()
    # Script deve ser estatico e estritamente ASCII
    script.encode("ascii")

    assert "function Clear-RelaunchEnvironment" in script
    assert "StartsWith('_PYI_'" in script
    assert "Equals('_MEIPASS2'" in script
    assert "StartsWith('HW_UPDATE_'" in script
    assert "$env:PYINSTALLER_RESET_ENVIRONMENT = '1'" in script

    read_pos = script.index("$relaunchFlag = $env:HW_UPDATE_RELAUNCH")
    fn_def_pos = script.index("function Clear-RelaunchEnvironment")
    assert read_pos < fn_def_pos

    relaunch_start = script.index("function Start-RelaunchTarget")
    relaunch_body = script[relaunch_start:]
    clear_call_pos = relaunch_body.index("Clear-RelaunchEnvironment")
    start_proc_pos = relaunch_body.index(
        "Start-Process -FilePath $ExePath -WorkingDirectory $workDir"
    )
    assert clear_call_pos < start_proc_pos


@pytest.mark.skipif(sys.platform != "win32", reason="Helper PowerShell especifico do Windows")
def test_apply_helper_script_relaunch_strips_pyi_and_hw_update_env(
    tmp_path: Path,
) -> None:
    import subprocess

    csc_candidates = [
        Path(r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"),
        Path(r"C:\Windows\Microsoft.NET\Framework\v4.0.30319\csc.exe"),
    ]
    csc_exe = next((p for p in csc_candidates if p.is_file()), None)
    assert csc_exe is not None, "csc.exe (.NET Framework 4.x) nao encontrado"

    case_dir = tmp_path / "relaunch_case"
    bin_dir = case_dir / "bin"
    bin_dir.mkdir(parents=True)
    target_exe = bin_dir / "HandwritePy.exe"
    target_exe.write_bytes(b"MZ-OLD-V1")
    backup_exe = bin_dir / "HandwritePy.exe.bak"

    base_dir = case_dir / "data"
    staged_dir = base_dir / "updates" / "staging" / "v2.1.0"
    staged_dir.mkdir(parents=True)
    staged_exe = staged_dir / "HandwritePy.exe"
    dump_path = case_dir / "relaunch_env_dump.txt"

    cs_source = case_dir / "EnvDumper.cs"
    cs_source.write_text(
        "\n".join(
            [
                "using System;",
                "using System.Collections;",
                "using System.IO;",
                "using System.Text;",
                "class Program {",
                "    static void Main() {",
                '        string outPath = Environment.GetEnvironmentVariable("HW_TEST_ENV_DUMP_PATH");',
                "        if (string.IsNullOrEmpty(outPath)) { return; }",
                "        StringBuilder sb = new StringBuilder();",
                "        foreach (DictionaryEntry entry in Environment.GetEnvironmentVariables()) {",
                '            sb.Append(entry.Key).Append("=").Append(entry.Value).Append("\\n");',
                "        }",
                '        string tmpPath = outPath + ".tmp";',
                "        File.WriteAllText(tmpPath, sb.ToString(), new UTF8Encoding(false));",
                "        if (File.Exists(outPath)) { File.Delete(outPath); }",
                "        File.Move(tmpPath, outPath);",
                "    }",
                "}",
            ]
        ),
        encoding="ascii",
    )
    compile_res = subprocess.run(
        [str(csc_exe), "/nologo", "/target:winexe", f"/out:{staged_exe}", str(cs_source)],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert compile_res.returncode == 0, compile_res.stderr or compile_res.stdout
    expected_sha = updater.compute_file_sha256(staged_exe)

    finished = subprocess.Popen([sys.executable, "-c", "pass"])
    finished.wait(timeout=10)
    dead_pid = finished.pid

    log_path = base_dir / "updates" / updater.UPDATE_LAST_LOG_FILENAME
    script_path = updater.create_apply_update_script(base_dir, apply_id="relaunch01")
    ps_env = updater.build_apply_update_env(
        target_exe=target_exe,
        staged_exe=staged_exe,
        backup_exe=backup_exe,
        log_path=log_path,
        script_path=script_path,
        child_pid=dead_pid,
        parent_pid=0,
        expected_sha256=expected_sha,
        wait_timeout_s=5,
        lock_retries=5,
        lock_delay_ms=50,
        relaunch=True,
    )
    # Reinjeta deliberadamente variaveis contaminadas para validar a defesa em profundidade do .ps1
    ps_env["_PYI_ARCHIVE_FILE"] = r"C:\old\HandwritePy.exe"
    ps_env["_PYI_APPLICATION_HOME_DIR"] = r"C:\Temp\_MEI99999"
    ps_env["_PYI_PARENT_PROCESS_LEVEL"] = "1"
    ps_env["_PYI_SPLASH_IPC"] = "99999"
    ps_env["_MEIPASS2"] = r"C:\Temp\_MEI99999"
    ps_env["PYINSTALLER_RESET_ENVIRONMENT"] = "0"
    ps_env["HW_TEST_ENV_DUMP_PATH"] = str(dump_path)
    ps_env["HW_TEST_KEEP_ME"] = "clean-relaunch"

    ps_exe = updater.resolve_powershell_executable()
    proc = subprocess.run(
        [ps_exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script_path)],
        env=ps_env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout

    deadline = time.monotonic() + 10.0
    while not dump_path.is_file() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert dump_path.is_file(), f"Arquivo de dump nao gerado; log:\n{log_path.read_text(encoding='utf-8') if log_path.exists() else '<sem log>'}"

    dumped: dict[str, str] = {}
    for line in dump_path.read_text(encoding="utf-8").splitlines():
        if "=" in line:
            key, val = line.split("=", 1)
            dumped[key.upper()] = val

    assert not any(k.startswith("_PYI_") for k in dumped)
    assert "_MEIPASS2" not in dumped
    assert not any(k.startswith("HW_UPDATE_") for k in dumped)
    assert dumped.get("PYINSTALLER_RESET_ENVIRONMENT") == "1"
    assert dumped.get("HW_TEST_KEEP_ME") == "clean-relaunch"

    assert updater.compute_file_sha256(target_exe) == expected_sha
    assert backup_exe.read_bytes() == b"MZ-OLD-V1"
    assert not staged_exe.exists()
    assert not script_path.exists()
    assert "Relaunched executable:" in log_path.read_text(encoding="utf-8")


def test_get_detached_creationflags_excludes_detached_process(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import subprocess

    monkeypatch.setattr(sys, "platform", "linux")
    assert updater.get_detached_creationflags() == 0

    detached_flag = getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
    new_group_flag = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
    no_window_flag = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

    monkeypatch.setattr(sys, "platform", "win32")
    flags = updater.get_detached_creationflags()
    assert flags == (new_group_flag | no_window_flag)
    assert (flags & new_group_flag) == new_group_flag
    assert (flags & no_window_flag) == no_window_flag
    assert (flags & detached_flag) == 0


@pytest.mark.skipif(sys.platform != "win32", reason="Helper PowerShell especifico do Windows")
def test_powershell_executes_script_with_detached_creationflags_and_devnull(
    tmp_path: Path,
) -> None:
    import subprocess

    script_file = tmp_path / "probe.ps1"
    output_file = tmp_path / "probe_output.txt"
    script_file.write_text(
        "[System.IO.File]::WriteAllText($env:HW_TEST_PS_OUT, 'executed-ok', (New-Object System.Text.UTF8Encoding($false)))\n",
        encoding="ascii",
    )

    ps_exe = updater.resolve_powershell_executable()
    env = dict(os.environ)
    env["HW_TEST_PS_OUT"] = str(output_file)

    proc = subprocess.Popen(
        [
            ps_exe,
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(script_file),
        ],
        env=env,
        creationflags=updater.get_detached_creationflags(),
        close_fds=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    exit_code = proc.wait(timeout=30)

    assert exit_code == 0
    assert output_file.is_file()
    assert output_file.read_text(encoding="utf-8") == "executed-ok"
