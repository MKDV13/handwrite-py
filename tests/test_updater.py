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
}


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
