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
