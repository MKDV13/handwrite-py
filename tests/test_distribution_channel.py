"""Testes isolados do canal de distribuicao e das capacidades de atualizacao."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from handwrite import distribution, updater  # noqa: E402


def _write_channel(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_reads_channel_from_frozen_resource_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_channel(tmp_path / "handwrite" / "_channel.json", {"channel": "github"})
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(distribution, "resolve_resource_dir", lambda: tmp_path)

    assert distribution.get_channel() == "github"


@pytest.mark.parametrize(
    "payload",
    [None, {"channel": "unknown"}, {"channel": 42}, ["github"]],
)
def test_invalid_channel_configuration_falls_back_to_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, payload: object
) -> None:
    channel_file = tmp_path / "_channel.json"
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    monkeypatch.setattr(distribution, "resolve_resource_dir", lambda: tmp_path)
    monkeypatch.delenv(distribution.CHANNEL_ENV_VAR, raising=False)
    _write_channel(channel_file, payload)

    assert distribution.get_channel() == "source"


def test_missing_or_corrupt_channel_file_falls_back_to_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    monkeypatch.setattr(distribution, "resolve_resource_dir", lambda: tmp_path)
    monkeypatch.delenv(distribution.CHANNEL_ENV_VAR, raising=False)

    assert distribution.get_channel() == "source"
    (tmp_path / "_channel.json").write_text("{invalid", encoding="utf-8")
    assert distribution.get_channel() == "source"


def test_environment_override_only_applies_when_not_frozen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_channel(tmp_path / "handwrite" / "_channel.json", {"channel": "github"})
    monkeypatch.setattr(distribution, "resolve_resource_dir", lambda: tmp_path)
    monkeypatch.setenv(distribution.CHANNEL_ENV_VAR, "itch")
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    assert distribution.get_channel() == "itch"

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert distribution.get_channel() == "github"


def test_github_capabilities_preserve_legacy_behavior(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(updater, "get_channel", lambda: "github")
    monkeypatch.setattr(sys, "frozen", False, raising=False)

    caps = updater.get_update_capabilities(base_dir=tmp_path)

    assert set(caps) == {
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
    assert caps["channel"] == "github"
    assert caps["is_frozen"] is False
    assert caps["can_self_update"] is False
    assert caps["reason"] == "not_frozen"
    assert not (tmp_path / "updates").exists()


@pytest.mark.parametrize("channel", ["itch", "source"])
def test_store_channel_disables_self_update(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, channel: str
) -> None:
    monkeypatch.setattr(updater, "get_channel", lambda: channel)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "platform", "win32")

    caps = updater.get_update_capabilities(base_dir=tmp_path)

    assert caps["channel"] == channel
    assert caps["can_self_update"] is False
    assert caps["reason"] == "store_channel"
