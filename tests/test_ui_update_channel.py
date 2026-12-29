"""Testes de contrato e i18n para a UI de atualizacoes ciente de canal."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from _i18n_helper import _extract_i18n_dictionaries

ROOT_DIR = Path(__file__).resolve().parent.parent
SETTINGS_JS_PATH = ROOT_DIR / "ui" / "js" / "settings.js"
INDEX_HTML_PATH = ROOT_DIR / "ui" / "index.html"
I18N_JS_PATH = ROOT_DIR / "ui" / "js" / "i18n.js"

FORBIDDEN_JS_PATTERNS = (
    "innerHTML",
    "outerHTML",
    "insertAdjacentHTML",
    "document.write",
    "URL.createObjectURL",
    "Promise.all",
    "Promise.allSettled",
    "Promise.race",
)


def _run_node_harness(tmp_path: Path, script_body: str) -> None:
    settings_url = SETTINGS_JS_PATH.resolve().as_uri()
    harness_path = tmp_path / "harness.mjs"
    preamble = f"""
import assert from "node:assert/strict";
import {{
  createUpdatesController,
  isAllowedUpdateUrlForChannel,
  isCheckOnlyUpdateChannel,
  normalizeUpdateChannel,
}} from {settings_url!r};

function makeClassList(initial = []) {{
  const set = new Set(initial);
  return {{
    add: (...names) => names.forEach((n) => set.add(n)),
    remove: (...names) => names.forEach((n) => set.delete(n)),
    toggle: (name, force) => {{
      if (force === undefined) {{
        if (set.has(name)) {{
          set.delete(name);
          return false;
        }}
        set.add(name);
        return true;
      }}
      if (force) {{
        set.add(name);
        return true;
      }}
      set.delete(name);
      return false;
    }},
    contains: (name) => set.has(name),
  }};
}}

function makeElement(hidden = false) {{
  const attrs = new Map();
  return {{
    textContent: "",
    title: "",
    disabled: false,
    style: {{ width: "0%" }},
    classList: makeClassList(hidden ? ["is-hidden"] : []),
    setAttribute: (k, v) => attrs.set(k, String(v)),
    getAttribute: (k) => attrs.get(k) ?? null,
    isHidden() {{
      return this.classList.contains("is-hidden");
    }},
  }};
}}

function makeFixture(apiOverrides = {{}}, initialState = {{}}) {{
  const elements = {{
    btnUpdateAvailable: makeElement(true),
    updateAvailableLabel: makeElement(false),
    settingsAppVersion: makeElement(false),
    settingsUpdateStatus: makeElement(false),
    channelNote: makeElement(true),
    progressWrap: makeElement(true),
    progressBar: makeElement(false),
    progressText: makeElement(false),
    btnDownloadUpdate: makeElement(true),
    btnApplyUpdate: makeElement(true),
    btnCancelDownload: makeElement(true),
    btnOpenReleasePage: makeElement(true),
    btnCheckUpdates: makeElement(false),
  }};
  const calls = [];
  const toasts = [];
  let settingsOpened = 0;
  const api = {{
    get_update_capabilities: async () => {{
      calls.push(["get_update_capabilities"]);
      return {{ ok: true, can_self_update: false, channel: "source", reason: "store_channel" }};
    }},
    get_update_download_status: async () => {{
      calls.push(["get_update_download_status"]);
      return {{ ok: true, status: "idle", active: false }};
    }},
    check_for_updates: async (manual) => {{
      calls.push(["check_for_updates", manual]);
      return {{
        ok: true,
        has_update: false,
        current_version: "1.4.2",
        latest_version: "1.4.2",
        release_url: "https://mkdv.itch.io/handwritepy",
        error: null,
        channel: "itch",
      }};
    }},
    start_update_download: async (tag) => {{
      calls.push(["start_update_download", tag]);
      return {{ ok: false, error_code: "not_capable", reason: "store_channel" }};
    }},
    apply_staged_update: async (tag) => {{
      calls.push(["apply_staged_update", tag]);
      return {{ ok: false, error_code: "not_capable", reason: "store_channel" }};
    }},
    cancel_update_download: async () => {{
      calls.push(["cancel_update_download"]);
      return {{ ok: true, status: "cancelled", active: false }};
    }},
    open_release_page: async (url) => {{
      calls.push(["open_release_page", url]);
      return {{ ok: true, url }};
    }},
    ...apiOverrides,
  }};
  const state = {{
    appVersion: "1.4.2",
    updateInfo: null,
    dirty: false,
    ...initialState,
  }};
  const t = (key, vars = {{}}) => {{
    const entries = Object.entries(vars);
    return entries.length ? `${{key}}:${{JSON.stringify(vars)}}` : key;
  }};
  const controller = createUpdatesController({{
    state,
    elements,
    api,
    t,
    showToast: (message, level, options) => {{
      toasts.push({{ message, level, options }});
    }},
    confirmAction: async () => true,
    onOpenSettings: () => {{
      settingsOpened += 1;
    }},
  }});
  return {{
    controller,
    elements,
    calls,
    toasts,
    state,
    getSettingsOpened: () => settingsOpened,
  }};
}}
"""
    harness_path.write_text(preamble + "\n" + script_body, encoding="utf-8")
    proc = subprocess.run(
        ["node", str(harness_path)],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert proc.returncode == 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"


def test_i18n_update_channel_keys_parity() -> None:
    dicts = _extract_i18n_dictionaries(I18N_JS_PATH)
    expected_langs = ("pt-BR", "en", "es", "ru", "fr")
    assert set(dicts.keys()) == set(expected_langs)

    channel_keys = (
        "topbar.updateAvailableTitleItch",
        "topbar.updateAvailableTitleSource",
        "settings.openStorePage",
        "settings.updateItchManaged",
        "settings.updateItchAvailableNote",
        "settings.updateSourceManaged",
        "settings.updateSourceAvailableNote",
    )
    placeholder_re = re.compile(r"\{([A-Za-z0-9_]+)\}")
    base_dict = dicts["pt-BR"]
    base_keys = set(base_dict.keys())

    for lang in expected_langs:
        lang_dict = dicts[lang]
        assert set(lang_dict.keys()) == base_keys, f"Divergencia de chaves em {lang}"
        for key in channel_keys:
            val = lang_dict.get(key)
            assert isinstance(val, str) and val.strip() != "", f"{lang}: {key} vazio"
            assert set(placeholder_re.findall(val)) == set(
                placeholder_re.findall(base_dict[key])
            ), f"Placeholders divergentes em {lang}: {key}"

    html = INDEX_HTML_PATH.read_text(encoding="utf-8")
    assert 'id="settings-update-channel-note"' in html
    assert re.search(r"\bon[a-z]+\s*=", html, flags=re.IGNORECASE) is None
    assert 'type="file"' not in html.lower()

    settings_js = SETTINGS_JS_PATH.read_text(encoding="utf-8")
    for key in (
        "settings.openStorePage",
        "settings.updateItchManaged",
        "settings.updateItchAvailableNote",
        "settings.updateSourceManaged",
        "settings.updateSourceAvailableNote",
    ):
        assert f'"{key}"' in settings_js
    for pattern in FORBIDDEN_JS_PATTERNS:
        assert pattern not in settings_js, f"{pattern} encontrado em settings.js"


def test_settings_js_itch_channel_check_only_behavior(tmp_path: Path) -> None:
    _run_node_harness(
        tmp_path,
        """
assert.equal(normalizeUpdateChannel(" ITCH "), "itch");
assert.equal(normalizeUpdateChannel("source"), "source");
assert.equal(normalizeUpdateChannel("github"), "github");
assert.equal(normalizeUpdateChannel("invalid"), null);
assert.equal(isCheckOnlyUpdateChannel("itch"), true);
assert.equal(isCheckOnlyUpdateChannel("source"), true);
assert.equal(isCheckOnlyUpdateChannel("github"), false);
assert.equal(isAllowedUpdateUrlForChannel("https://mkdv.itch.io/handwritepy", "itch"), true);
assert.equal(isAllowedUpdateUrlForChannel("https://mkdv.itch.io/handwritepy/", "itch"), true);
assert.equal(isAllowedUpdateUrlForChannel("https://evil.example/handwritepy", "itch"), false);
assert.equal(isAllowedUpdateUrlForChannel("https://mkdv.itch.io/handwritepy?x=1", "itch"), false);

// 1) Up-to-date itch channel: informational message, no error, no binary polling.
const fxUpToDate = makeFixture({
  get_update_capabilities: async () => ({
    ok: true,
    can_self_update: false,
    channel: "itch",
    reason: "store_channel",
  }),
  check_for_updates: async () => ({
    ok: true,
    has_update: false,
    current_version: "1.4.2",
    latest_version: "1.4.2",
    release_url: "https://mkdv.itch.io/handwritepy",
    error: null,
    channel: "itch",
  }),
});
await fxUpToDate.controller.loadCapabilities();
await fxUpToDate.controller.syncDownloadStatus();
await fxUpToDate.controller.runUpdateCheck(true);

assert.equal(
  fxUpToDate.calls.some((c) => c[0] === "get_update_download_status"),
  false
);
assert.equal(fxUpToDate.elements.channelNote.isHidden(), false);
assert.equal(fxUpToDate.elements.channelNote.textContent, "settings.updateItchManaged");
assert.equal(fxUpToDate.elements.progressWrap.isHidden(), true);
assert.equal(fxUpToDate.elements.btnDownloadUpdate.isHidden(), true);
assert.equal(fxUpToDate.elements.btnApplyUpdate.isHidden(), true);
assert.equal(fxUpToDate.elements.btnCancelDownload.isHidden(), true);
assert.equal(fxUpToDate.elements.btnOpenReleasePage.isHidden(), true);
assert.equal(fxUpToDate.elements.btnUpdateAvailable.isHidden(), true);
assert.equal(fxUpToDate.toasts.length, 1);
assert.equal(fxUpToDate.toasts[0].level, "success");
assert.ok(fxUpToDate.toasts[0].message.startsWith("toast.upToDate"));

// 2) Update available on itch (even if can_self_update were wrongly true).
const storeUrl = "https://mkdv.itch.io/handwritepy";
const fxUpdate = makeFixture({
  get_update_capabilities: async () => ({
    ok: true,
    can_self_update: true,
    channel: "itch",
    reason: "store_channel",
  }),
  check_for_updates: async () => ({
    ok: true,
    has_update: true,
    current_version: "1.4.2",
    latest_version: "1.5.0",
    release_url: storeUrl,
    error: null,
    channel: "itch",
  }),
});
await fxUpdate.controller.loadCapabilities();
await fxUpdate.controller.runUpdateCheck(true);

assert.equal(fxUpdate.elements.channelNote.isHidden(), false);
assert.equal(fxUpdate.elements.channelNote.textContent, "settings.updateItchAvailableNote");
assert.equal(fxUpdate.elements.progressWrap.isHidden(), true);
assert.equal(fxUpdate.elements.btnDownloadUpdate.isHidden(), true);
assert.equal(fxUpdate.elements.btnDownloadUpdate.disabled, true);
assert.equal(fxUpdate.elements.btnApplyUpdate.isHidden(), true);
assert.equal(fxUpdate.elements.btnApplyUpdate.disabled, true);
assert.equal(fxUpdate.elements.btnCancelDownload.isHidden(), true);
assert.equal(fxUpdate.elements.btnOpenReleasePage.isHidden(), false);
assert.equal(fxUpdate.elements.btnOpenReleasePage.classList.contains("btn-primary"), true);
assert.equal(fxUpdate.elements.btnOpenReleasePage.textContent, "settings.openStorePage");
assert.ok(fxUpdate.elements.btnUpdateAvailable.title.startsWith("topbar.updateAvailableTitleItch"));
assert.equal(fxUpdate.toasts[0].options.actionLabel, "settings.openStorePage");

// Direct calls to binary methods must be complete no-ops on itch.
await fxUpdate.controller.startDownload();
await fxUpdate.controller.applyStagedUpdate();
await fxUpdate.controller.cancelDownload();
await fxUpdate.controller.syncDownloadStatus();

// Store link flows must open the exact itch.io URL.
await fxUpdate.controller.openReleasePage();
fxUpdate.controller.handleTopbarUpdateClick();
await fxUpdate.toasts[0].options.onAction();
// Allow microtasks from fire-and-forget handlers.
await new Promise((resolve) => setTimeout(resolve, 0));

for (const forbidden of [
  "start_update_download",
  "apply_staged_update",
  "cancel_update_download",
  "get_update_download_status",
]) {{
  assert.equal(
    fxUpdate.calls.some((c) => c[0] === forbidden),
    false,
    `itch channel must never call ${{forbidden}}`
  );
}}
const openCalls = fxUpdate.calls.filter((c) => c[0] === "open_release_page");
assert.equal(openCalls.length, 3);
for (const call of openCalls) {{
  assert.equal(call[1], storeUrl);
}}
assert.equal(fxUpdate.getSettingsOpened(), 0);

// 3) Invalid release_url on itch must hide the open button and refuse opening.
const fxInvalidUrl = makeFixture({
  get_update_capabilities: async () => ({
    ok: true,
    can_self_update: false,
    channel: "itch",
    reason: "store_channel",
  }),
  check_for_updates: async () => ({
    ok: true,
    has_update: true,
    current_version: "1.4.2",
    latest_version: "1.5.0",
    release_url: "https://evil.example/itch",
    error: null,
    channel: "itch",
  }),
});
await fxInvalidUrl.controller.loadCapabilities();
await fxInvalidUrl.controller.runUpdateCheck(true);
assert.equal(fxInvalidUrl.elements.btnOpenReleasePage.isHidden(), true);
assert.equal(fxInvalidUrl.toasts[0].options, undefined);
await fxInvalidUrl.controller.openReleasePage();
assert.equal(fxInvalidUrl.calls.some((c) => c[0] === "open_release_page"), false);
""",
    )


def test_settings_js_source_channel_behavior(tmp_path: Path) -> None:
    _run_node_harness(
        tmp_path,
        """
const validReleaseUrl = "https://github.com/MKDV13/handwrite-py/releases/tag/v1.5.0";
assert.equal(isAllowedUpdateUrlForChannel(validReleaseUrl, "source"), true);
assert.equal(isAllowedUpdateUrlForChannel("https://evil.example/release", "source"), false);

const fxUpToDate = makeFixture({
  get_update_capabilities: async () => ({
    ok: true,
    can_self_update: false,
    channel: "source",
    reason: "store_channel",
  }),
  check_for_updates: async () => ({
    ok: true,
    has_update: false,
    current_version: "1.4.2",
    latest_version: "1.4.2",
    release_url: "https://github.com/MKDV13/handwrite-py/releases/latest",
    error: null,
    channel: "source",
  }),
});
await fxUpToDate.controller.loadCapabilities();
await fxUpToDate.controller.syncDownloadStatus();
await fxUpToDate.controller.runUpdateCheck(false);

assert.equal(fxUpToDate.calls.some((c) => c[0] === "get_update_download_status"), false);
assert.equal(fxUpToDate.elements.channelNote.isHidden(), false);
assert.equal(fxUpToDate.elements.channelNote.textContent, "settings.updateSourceManaged");
assert.equal(fxUpToDate.elements.progressWrap.isHidden(), true);
assert.equal(fxUpToDate.elements.btnDownloadUpdate.isHidden(), true);
assert.equal(fxUpToDate.elements.btnApplyUpdate.isHidden(), true);
assert.equal(fxUpToDate.elements.btnCancelDownload.isHidden(), true);
assert.equal(fxUpToDate.elements.btnOpenReleasePage.isHidden(), true);

const fxUpdate = makeFixture({
  get_update_capabilities: async () => ({
    ok: true,
    can_self_update: false,
    channel: "source",
    reason: "store_channel",
  }),
  check_for_updates: async () => ({
    ok: true,
    has_update: true,
    current_version: "1.4.2",
    latest_version: "1.5.0",
    release_url: validReleaseUrl,
    error: null,
    channel: "source",
  }),
});
await fxUpdate.controller.loadCapabilities();
await fxUpdate.controller.runUpdateCheck(true);

assert.equal(fxUpdate.elements.channelNote.textContent, "settings.updateSourceAvailableNote");
assert.equal(fxUpdate.elements.btnDownloadUpdate.isHidden(), true);
assert.equal(fxUpdate.elements.btnApplyUpdate.isHidden(), true);
assert.equal(fxUpdate.elements.btnCancelDownload.isHidden(), true);
assert.equal(fxUpdate.elements.progressWrap.isHidden(), true);
assert.equal(fxUpdate.elements.btnOpenReleasePage.isHidden(), false);
assert.equal(fxUpdate.elements.btnOpenReleasePage.classList.contains("btn-primary"), false);
assert.equal(fxUpdate.elements.btnOpenReleasePage.textContent, "settings.openReleasePage");
assert.ok(fxUpdate.elements.btnUpdateAvailable.title.startsWith("topbar.updateAvailableTitleSource"));
assert.equal(fxUpdate.toasts[0].options.actionLabel, "settings.openReleasePage");

await fxUpdate.controller.startDownload();
await fxUpdate.controller.applyStagedUpdate();
await fxUpdate.controller.cancelDownload();
await fxUpdate.controller.openReleasePage();

assert.equal(fxUpdate.calls.some((c) => c[0] === "start_update_download"), false);
assert.equal(fxUpdate.calls.some((c) => c[0] === "apply_staged_update"), false);
assert.equal(fxUpdate.calls.some((c) => c[0] === "cancel_update_download"), false);
assert.deepEqual(
  fxUpdate.calls.filter((c) => c[0] === "open_release_page"),
  [["open_release_page", validReleaseUrl]]
);

const fxInvalid = makeFixture({
  get_update_capabilities: async () => ({
    ok: true,
    can_self_update: false,
    channel: "source",
    reason: "store_channel",
  }),
  check_for_updates: async () => ({
    ok: true,
    has_update: true,
    current_version: "1.4.2",
    latest_version: "1.5.0",
    release_url: "https://evil.example/release",
    error: null,
    channel: "source",
  }),
});
await fxInvalid.controller.loadCapabilities();
await fxInvalid.controller.runUpdateCheck(true);
assert.equal(fxInvalid.elements.btnOpenReleasePage.isHidden(), true);
assert.equal(fxInvalid.toasts[0].options, undefined);
await fxInvalid.controller.openReleasePage();
assert.equal(fxInvalid.calls.some((c) => c[0] === "open_release_page"), false);
""",
    )


def test_settings_js_github_channel_preserves_legacy_flow(tmp_path: Path) -> None:
    _run_node_harness(
        tmp_path,
        """
const releaseUrl = "https://github.com/MKDV13/handwrite-py/releases/tag/v1.5.0";
let currentDownloadStatus = {
  ok: true,
  status: "idle",
  active: false,
  tag: null,
  version: null,
  bytes_downloaded: 0,
  total_bytes: null,
  percent: null,
  staged_path: null,
  sha256: null,
  error: null,
  error_code: null,
  cancelled: false,
};

const fx = makeFixture({
  get_update_capabilities: async () => ({
    ok: true,
    can_self_update: true,
    channel: "github",
    reason: null,
  }),
  get_update_download_status: async () => {
    return currentDownloadStatus;
  },
  check_for_updates: async () => ({
    ok: true,
    has_update: true,
    current_version: "1.4.2",
    latest_version: "1.5.0",
    release_url: releaseUrl,
    error: null,
    channel: "github",
  }),
  start_update_download: async (tag) => {
    currentDownloadStatus = {
      ...currentDownloadStatus,
      status: "downloading",
      active: true,
      tag: tag || "1.5.0",
      version: "1.5.0",
      bytes_downloaded: 512 * 1024,
      total_bytes: 1024 * 1024,
      percent: 50,
    };
    return { ok: true, download: currentDownloadStatus };
  },
  cancel_update_download: async () => {
    currentDownloadStatus = {
      ...currentDownloadStatus,
      status: "cancelled",
      active: false,
      cancelled: true,
    };
    return { ok: true, download: currentDownloadStatus };
  },
  apply_staged_update: async () => ({ ok: true, applying: true }),
});

await fx.controller.loadCapabilities();
await fx.controller.syncDownloadStatus();
await fx.controller.runUpdateCheck(true);

assert.equal(fx.elements.channelNote.isHidden(), true);
assert.equal(fx.elements.btnDownloadUpdate.isHidden(), false);
assert.equal(fx.elements.btnDownloadUpdate.disabled, false);
assert.equal(fx.elements.btnOpenReleasePage.isHidden(), true);
assert.ok(fx.elements.btnUpdateAvailable.title.startsWith("topbar.updateAvailableTitle:"));

await fx.controller.startDownload();
assert.equal(fx.elements.progressWrap.isHidden(), false);
assert.equal(fx.elements.progressBar.style.width, "50%");
assert.equal(fx.elements.btnCancelDownload.isHidden(), false);

await fx.controller.cancelDownload();
assert.equal(fx.elements.btnCancelDownload.isHidden(), true);
assert.equal(fx.elements.progressText.textContent, "settings.updateDownloadCancelled");

currentDownloadStatus = {
  ...currentDownloadStatus,
  status: "ready",
  active: false,
  tag: "v1.5.0",
  version: "1.5.0",
  staged_path: "C:\\\\temp\\\\HandwritePy.exe",
  sha256: "abc123",
  percent: 100,
};
await fx.controller.syncDownloadStatus();
assert.equal(fx.elements.btnApplyUpdate.isHidden(), false);
assert.equal(fx.elements.btnApplyUpdate.disabled, false);

await fx.controller.applyStagedUpdate();
assert.ok(fx.toasts.some((item) => item.message === "toast.updateApplying"));

// Legacy github without self-update capability shows manual fallback.
const fxManual = makeFixture({
  get_update_capabilities: async () => ({
    ok: true,
    can_self_update: false,
    channel: "github",
    reason: "not_frozen",
  }),
  check_for_updates: async () => ({
    ok: true,
    has_update: true,
    current_version: "1.4.2",
    latest_version: "1.5.0",
    release_url: releaseUrl,
    error: null,
    channel: "github",
  }),
});
await fxManual.controller.loadCapabilities();
await fxManual.controller.runUpdateCheck(true);

assert.equal(fxManual.elements.channelNote.isHidden(), true);
assert.equal(fxManual.elements.btnDownloadUpdate.isHidden(), true);
assert.equal(fxManual.elements.btnApplyUpdate.isHidden(), true);
assert.equal(fxManual.elements.btnOpenReleasePage.isHidden(), false);
assert.equal(fxManual.elements.btnOpenReleasePage.textContent, "settings.openReleasePage");
assert.equal(fxManual.elements.progressWrap.isHidden(), false);
assert.equal(fxManual.elements.progressText.textContent, "settings.updateSelfUpdateUnavailable");
""",
    )
