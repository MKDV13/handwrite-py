export const STORAGE_LANG_KEY = "handwrite.language";
export const STORAGE_THEME_KEY = "handwrite.theme";
export const STORAGE_SEED_KEY = "handwrite.seed";
export const STORAGE_SPLIT_RATIO_KEY = "handwrite.editorSplitRatio";

export const SPLIT_RATIO_DEFAULT = 0.5;
export const SPLIT_RATIO_MIN = 0.28;
export const SPLIT_RATIO_MAX = 0.72;
export const SPLIT_MIN_EDITOR_PX = 220;
export const SPLIT_MIN_PREVIEW_PX = 240;

export function uiLangToContentLang(uiLang) {
  if (uiLang === "en" || uiLang === "es" || uiLang === "ru" || uiLang === "fr") {
    return uiLang;
  }
  return "pt";
}

export function formatVersion(raw) {
  const cleaned = String(raw ?? "").trim();
  if (!cleaned) return "v1.5.0";
  return /^v/i.test(cleaned) ? `v${cleaned.slice(1)}` : `v${cleaned}`;
}

export function parseSeedValue(raw) {
  const trimmed = String(raw ?? "").trim();
  if (!trimmed) return null;
  if (!/^-?\d+$/.test(trimmed)) return undefined;
  return Number.parseInt(trimmed, 10);
}

export function clampSplitRatio(raw) {
  const parsed = Number.parseFloat(raw);
  if (!Number.isFinite(parsed)) return SPLIT_RATIO_DEFAULT;
  return Math.min(SPLIT_RATIO_MAX, Math.max(SPLIT_RATIO_MIN, parsed));
}

const UPDATE_POLL_INTERVAL_MS = 250;
const ACTIVE_DOWNLOAD_STATES = new Set([
  "starting",
  "downloading",
  "verifying",
  "cancelling",
]);
const SUPPORTED_UPDATE_CHANNELS = new Set(["github", "itch", "source"]);
const STORE_PAGE_URL = "https://mkdv.itch.io/handwritepy";
const ALLOWED_RELEASE_PATH_PREFIX = "/MKDV13/handwrite-py/releases";

export function normalizeUpdateChannel(raw) {
  const cleaned = String(raw ?? "").trim().toLowerCase();
  return SUPPORTED_UPDATE_CHANNELS.has(cleaned) ? cleaned : null;
}

export function isCheckOnlyUpdateChannel(channel) {
  return channel === "itch" || channel === "source";
}

function hasUnsafeUrlChars(text) {
  if (!text || text.includes("\\")) return true;
  for (let i = 0; i < text.length; i += 1) {
    const code = text.charCodeAt(i);
    if (code <= 32 || code === 127) return true;
  }
  return false;
}

export function isAllowedUpdateUrlForChannel(url, channel) {
  if (typeof url !== "string" || !url) return false;
  if (hasUnsafeUrlChars(url)) return false;
  const normChannel = normalizeUpdateChannel(channel);
  if (normChannel === "itch") {
    return url === STORE_PAGE_URL || url === `${STORE_PAGE_URL}/`;
  }
  if (normChannel === "source" || normChannel === "github") {
    let parsed;
    try {
      parsed = new URL(url);
    } catch {
      return false;
    }
    if (
      parsed.protocol !== "https:" ||
      parsed.hostname.toLowerCase() !== "github.com" ||
      parsed.username !== "" ||
      parsed.password !== "" ||
      parsed.port !== ""
    ) {
      return false;
    }
    const rawPath = parsed.pathname;
    let decodedOnce;
    let decodedTwice;
    try {
      decodedOnce = decodeURIComponent(rawPath);
      decodedTwice = decodeURIComponent(decodedOnce);
    } catch {
      return false;
    }
    const candidates = [rawPath, decodedOnce, decodedTwice];
    for (const candidate of candidates) {
      if (hasUnsafeUrlChars(candidate) || candidate.includes(";")) {
        return false;
      }
      const segments = candidate.split("/");
      if (segments.some((seg) => seg === "." || seg === "..")) {
        return false;
      }
    }
    for (const candidate of [rawPath, decodedOnce]) {
      const normalized = candidate.replace(/\/+/g, "/").replace(/\/$/, "") || "/";
      if (
        normalized !== ALLOWED_RELEASE_PATH_PREFIX &&
        !normalized.startsWith(`${ALLOWED_RELEASE_PATH_PREFIX}/`)
      ) {
        return false;
      }
    }
    return true;
  }
  return false;
}

export function formatDownloadBytes(bytes) {
  const val = Number(bytes);
  if (!Number.isFinite(val) || val <= 0) return "0 KB";
  if (val < 1024 * 1024) {
    return `${(val / 1024).toFixed(0)} KB`;
  }
  return `${(val / (1024 * 1024)).toFixed(1)} MB`;
}

export function computeDownloadPercent(downloadState) {
  if (!downloadState) return null;
  if (downloadState.status === "ready") return 100;
  const pct = Number(downloadState.percent);
  if (Number.isFinite(pct) && pct >= 0) {
    return Math.min(100, Math.max(0, pct));
  }
  const downloaded = Number(downloadState.bytes_downloaded);
  const total = Number(downloadState.total_bytes);
  if (Number.isFinite(downloaded) && Number.isFinite(total) && total > 0) {
    return Math.min(100, Math.max(0, (downloaded / total) * 100));
  }
  return null;
}

export function isUpdateDownloadActive(downloadState) {
  if (!downloadState) return false;
  return Boolean(
    downloadState.active || ACTIVE_DOWNLOAD_STATES.has(downloadState.status)
  );
}

export function createUpdatesController({
  state,
  elements,
  api,
  t,
  showToast,
  confirmAction,
  onOpenSettings,
}) {
  const {
    btnUpdateAvailable,
    updateAvailableLabel,
    settingsAppVersion,
    settingsUpdateStatus,
    progressWrap,
    progressBar,
    progressText,
    btnDownloadUpdate,
    btnApplyUpdate,
    btnCancelDownload,
    btnOpenReleasePage,
    btnCheckUpdates,
  } = elements;

  const channelNoteEl =
    elements.channelNote ||
    (typeof document !== "undefined"
      ? document.getElementById("settings-update-channel-note")
      : null);

  let isCheckingUpdates = false;
  let isApplyingUpdate = false;
  let capabilities = null;
  let lastCheckChannel = null;
  let downloadState = {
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
  let pollTimer = null;
  let isPolling = false;
  let lastNotifiedKey = null;

  function getResolvedChannel() {
    return (
      normalizeUpdateChannel(capabilities?.channel) ||
      lastCheckChannel ||
      normalizeUpdateChannel(state.updateInfo?.channel) ||
      (capabilities ? "github" : null)
    );
  }

  function isCheckOnly() {
    return isCheckOnlyUpdateChannel(getResolvedChannel());
  }

  function canSelfUpdate() {
    return !isCheckOnly() && Boolean(capabilities?.can_self_update);
  }

  function hasValidReleaseUrl(channel = getResolvedChannel()) {
    const url = state.updateInfo?.releaseUrl;
    if (channel === "itch" || channel === "source") {
      return isAllowedUpdateUrlForChannel(url, channel);
    }
    return true;
  }

  function extractDownloadState(res) {
    if (!res) return null;
    if (res.download && typeof res.download === "object") {
      return { ...res.download };
    }
    if (typeof res.status === "string") {
      return {
        status: res.status,
        active: Boolean(res.active),
        tag: res.tag ?? null,
        version: res.version ?? null,
        bytes_downloaded: Number(res.bytes_downloaded ?? 0),
        total_bytes: res.total_bytes ?? null,
        percent: res.percent ?? null,
        staged_path: res.staged_path ?? null,
        sha256: res.sha256 ?? null,
        error: res.download_error ?? res.error ?? null,
        error_code: res.error_code ?? null,
        cancelled: Boolean(res.cancelled),
      };
    }
    return null;
  }

  function clearPollTimer() {
    if (pollTimer !== null) {
      clearTimeout(pollTimer);
      pollTimer = null;
    }
  }

  function schedulePoll() {
    clearPollTimer();
    if (!isUpdateDownloadActive(downloadState)) return;
    if (typeof api.get_update_download_status !== "function") return;
    pollTimer = setTimeout(() => {
      pollTimer = null;
      pollDownloadStatus();
    }, UPDATE_POLL_INTERVAL_MS);
  }

  function maybeNotifyTerminalState(nextState) {
    if (!nextState) return;
    const status = nextState.status;
    if (status === "ready") {
      const ver = formatVersion(
        nextState.version || state.updateInfo?.version || nextState.tag
      );
      const notifyKey = `ready:${nextState.tag || ver}:${nextState.sha256 || ""}`;
      if (notifyKey === lastNotifiedKey) return;
      lastNotifiedKey = notifyKey;
      const toastOptions =
        canSelfUpdate() && typeof api.apply_staged_update === "function"
          ? {
              actionLabel: t("settings.applyUpdate"),
              onAction: applyStagedUpdate,
            }
          : undefined;
      showToast(
        t("toast.updateDownloadReady", { version: ver }),
        "success",
        toastOptions
      );
    } else if (status === "cancelled") {
      const notifyKey = `cancelled:${nextState.tag || ""}`;
      if (notifyKey === lastNotifiedKey) return;
      lastNotifiedKey = notifyKey;
      showToast(t("toast.updateDownloadCancelled"), "info");
    } else if (status === "error") {
      const errMsg = String(nextState.error || t("common.error"));
      const notifyKey = `error:${nextState.error_code || ""}:${errMsg}`;
      if (notifyKey === lastNotifiedKey) return;
      lastNotifiedKey = notifyKey;
      showToast(t("toast.updateDownloadError", { error: errMsg }), "error", {
        actionLabel: t("settings.openReleasePage"),
        onAction: openReleasePage,
      });
    }
  }

  function applyDownloadState(nextState, { notify = false } = {}) {
    if (!nextState) return;
    if (isCheckOnly()) {
      clearPollTimer();
      return;
    }
    const wasActive = isUpdateDownloadActive(downloadState);
    downloadState = { ...nextState };
    if (isUpdateDownloadActive(downloadState)) {
      lastNotifiedKey = null;
    }
    refreshUI();
    if (isUpdateDownloadActive(downloadState)) {
      schedulePoll();
    } else {
      clearPollTimer();
      if (notify && wasActive) {
        maybeNotifyTerminalState(downloadState);
      }
    }
  }

  function refreshUI() {
    if (settingsAppVersion) {
      settingsAppVersion.textContent = t("settings.currentVersion", {
        version: formatVersion(state.appVersion),
      });
    }

    const channel = getResolvedChannel();
    const isItch = channel === "itch";
    const isSource = channel === "source";
    const checkOnly = isItch || isSource;
    const hasUpdate = Boolean(state.updateInfo?.version);
    const validReleaseUrl = hasValidReleaseUrl(channel);
    const active = !checkOnly && isUpdateDownloadActive(downloadState);
    const status = downloadState?.status || "idle";
    const selfUpdateAllowed = canSelfUpdate();
    const targetVer = hasUpdate
      ? formatVersion(state.updateInfo.version)
      : formatVersion(downloadState?.version || downloadState?.tag || state.appVersion);

    if (hasUpdate) {
      if (updateAvailableLabel) {
        updateAvailableLabel.textContent = t("topbar.updateBadge", {
          version: targetVer,
        });
      }
      if (btnUpdateAvailable) {
        const titleKey = isItch
          ? "topbar.updateAvailableTitleItch"
          : isSource
            ? "topbar.updateAvailableTitleSource"
            : "topbar.updateAvailableTitle";
        const titleText = t(titleKey, {
          version: targetVer,
        });
        btnUpdateAvailable.title = titleText;
        btnUpdateAvailable.setAttribute("aria-label", titleText);
        btnUpdateAvailable.classList.remove("is-hidden");
      }
      if (settingsUpdateStatus) {
        settingsUpdateStatus.textContent = t("settings.updateAvailableInline", {
          version: targetVer,
        });
      }
    } else {
      if (btnUpdateAvailable) {
        btnUpdateAvailable.classList.add("is-hidden");
      }
      if (settingsUpdateStatus) {
        settingsUpdateStatus.textContent = "";
      }
    }

    if (channelNoteEl) {
      if (isItch) {
        channelNoteEl.textContent = hasUpdate
          ? t("settings.updateItchAvailableNote")
          : t("settings.updateItchManaged");
        channelNoteEl.classList.remove("is-hidden");
      } else if (isSource) {
        channelNoteEl.textContent = hasUpdate
          ? t("settings.updateSourceAvailableNote")
          : t("settings.updateSourceManaged");
        channelNoteEl.classList.remove("is-hidden");
      } else {
        channelNoteEl.textContent = "";
        channelNoteEl.classList.add("is-hidden");
      }
    }

    if (checkOnly) {
      if (progressWrap) {
        progressWrap.classList.add("is-hidden");
      }
      if (progressBar) {
        progressBar.style.width = "0%";
      }
      if (progressText) {
        progressText.textContent = "";
      }
    } else {
      const showProgress =
        isApplyingUpdate ||
        active ||
        status === "ready" ||
        status === "error" ||
        status === "cancelled";
      let statusMessage = "";
      if (isApplyingUpdate) {
        statusMessage = t("settings.applyingUpdate");
      } else if (status === "starting") {
        statusMessage = t("settings.updateDownloadStarting");
      } else if (status === "downloading") {
        const pct = computeDownloadPercent(downloadState);
        const downloadedStr = formatDownloadBytes(downloadState.bytes_downloaded);
        if (pct !== null && downloadState.total_bytes > 0) {
          statusMessage = t("settings.updateDownloadProgress", {
            percent: Math.round(pct),
            downloaded: downloadedStr,
            total: formatDownloadBytes(downloadState.total_bytes),
          });
        } else {
          statusMessage = t("settings.updateDownloadProgressUnknown", {
            downloaded: downloadedStr,
          });
        }
      } else if (status === "verifying") {
        statusMessage = t("settings.updateVerifying");
      } else if (status === "cancelling") {
        statusMessage = t("settings.cancellingDownload");
      } else if (status === "ready") {
        statusMessage = t("settings.updateReadyStaged", {
          version: targetVer,
        });
      } else if (status === "cancelled") {
        statusMessage = t("settings.updateDownloadCancelled");
      } else if (status === "error") {
        statusMessage = t("settings.updateDownloadFailed", {
          error: String(downloadState.error || t("common.error")),
        });
      } else if (hasUpdate && capabilities && !selfUpdateAllowed) {
        statusMessage = t("settings.updateSelfUpdateUnavailable");
      }

      if (progressWrap) {
        progressWrap.classList.toggle("is-hidden", !showProgress && !statusMessage);
      }
      if (progressBar) {
        const pct = computeDownloadPercent(downloadState);
        const barWidth =
          status === "ready"
            ? 100
            : pct !== null
              ? Math.round(pct)
              : active
                ? 15
                : 0;
        progressBar.style.width = `${barWidth}%`;
      }
      if (progressText) {
        progressText.textContent = statusMessage;
      }
    }

    const canStartDownload =
      !checkOnly &&
      selfUpdateAllowed &&
      hasUpdate &&
      !active &&
      !isApplyingUpdate &&
      status !== "ready" &&
      typeof api.start_update_download === "function";
    if (btnDownloadUpdate) {
      btnDownloadUpdate.classList.toggle("is-hidden", !canStartDownload);
      btnDownloadUpdate.disabled = !canStartDownload;
      btnDownloadUpdate.textContent = t("settings.downloadUpdate");
    }

    const hasStagedReady =
      status === "ready" && Boolean(downloadState?.staged_path);
    const canApplyUpdate =
      !checkOnly &&
      selfUpdateAllowed &&
      hasStagedReady &&
      !active &&
      typeof api.apply_staged_update === "function";
    if (btnApplyUpdate) {
      btnApplyUpdate.classList.toggle(
        "is-hidden",
        checkOnly || (!canApplyUpdate && !isApplyingUpdate)
      );
      btnApplyUpdate.disabled = checkOnly || !canApplyUpdate || isApplyingUpdate;
      btnApplyUpdate.textContent = isApplyingUpdate
        ? t("settings.applyingUpdateBtn")
        : t("settings.applyUpdate");
    }

    if (btnCancelDownload) {
      btnCancelDownload.classList.toggle("is-hidden", checkOnly || !active);
      btnCancelDownload.disabled =
        checkOnly || status === "cancelling" || isApplyingUpdate;
      btnCancelDownload.textContent =
        status === "cancelling"
          ? t("settings.cancellingDownload")
          : t("settings.cancelDownload");
    }

    let showFallbackRelease = false;
    let openBtnLabel = t("settings.openReleasePage");
    let usePrimaryStyle = false;
    if (isItch) {
      showFallbackRelease = hasUpdate && validReleaseUrl;
      openBtnLabel = t("settings.openStorePage");
      usePrimaryStyle = showFallbackRelease;
    } else if (isSource) {
      showFallbackRelease = hasUpdate && validReleaseUrl;
      openBtnLabel = t("settings.openReleasePage");
    } else {
      showFallbackRelease = hasUpdate && (!selfUpdateAllowed || status === "error");
      openBtnLabel = t("settings.openReleasePage");
    }
    if (btnOpenReleasePage) {
      btnOpenReleasePage.classList.toggle("is-hidden", !showFallbackRelease);
      btnOpenReleasePage.classList.toggle("btn-primary", usePrimaryStyle);
      btnOpenReleasePage.textContent = openBtnLabel;
    }

    if (btnCheckUpdates) {
      btnCheckUpdates.disabled = isCheckingUpdates || isApplyingUpdate;
      btnCheckUpdates.textContent = isCheckingUpdates
        ? t("settings.checkingUpdates")
        : t("settings.checkUpdates");
    }
  }

  async function openReleasePage() {
    if (typeof api.open_release_page !== "function") return;
    const channel = getResolvedChannel();
    const targetUrl = state.updateInfo?.releaseUrl || null;
    if (isCheckOnlyUpdateChannel(channel)) {
      if (!isAllowedUpdateUrlForChannel(targetUrl, channel)) {
        return;
      }
    }
    try {
      const res = await api.open_release_page(targetUrl);
      if (!res?.ok) {
        showToast(res?.error || t("common.error"), "error");
      }
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
    }
  }

  async function loadCapabilities() {
    if (typeof api.get_update_capabilities !== "function") {
      capabilities = { can_self_update: false, reason: "unavailable" };
      refreshUI();
      return capabilities;
    }
    try {
      const res = await api.get_update_capabilities();
      if (res?.ok) {
        capabilities = res;
      } else {
        capabilities = { can_self_update: false, reason: "error" };
      }
    } catch {
      capabilities = { can_self_update: false, reason: "error" };
    }
    if (isCheckOnly()) {
      clearPollTimer();
    }
    refreshUI();
    return capabilities;
  }

  async function pollDownloadStatus() {
    if (isCheckOnly()) {
      clearPollTimer();
      return;
    }
    if (isPolling || typeof api.get_update_download_status !== "function") return;
    isPolling = true;
    try {
      const res = await api.get_update_download_status();
      if (res?.ok) {
        const nextState = extractDownloadState(res);
        if (nextState) {
          applyDownloadState(nextState, { notify: true });
        }
      }
    } catch {
      schedulePoll();
    } finally {
      isPolling = false;
    }
  }

  async function syncDownloadStatus() {
    if (isCheckOnly()) return;
    if (typeof api.get_update_download_status !== "function") return;
    try {
      const res = await api.get_update_download_status();
      if (res?.ok) {
        const nextState = extractDownloadState(res);
        if (nextState) {
          applyDownloadState(nextState, { notify: false });
        }
      }
    } catch {
      // Ignore transient status sync error on startup.
    }
  }

  async function startDownload() {
    if (isCheckOnly()) return;
    if (!canSelfUpdate() || typeof api.start_update_download !== "function") {
      await openReleasePage();
      return;
    }
    if (isUpdateDownloadActive(downloadState)) return;
    if (btnDownloadUpdate) {
      btnDownloadUpdate.disabled = true;
    }
    try {
      const res = await api.start_update_download(
        state.updateInfo?.tag || state.updateInfo?.version || null
      );
      if (res?.ok) {
        const nextState = extractDownloadState(res);
        if (nextState) {
          applyDownloadState(nextState, { notify: false });
        }
        return;
      }
      if (res?.error_code === "not_capable") {
        await loadCapabilities();
        await openReleasePage();
        return;
      }
      const errMsg = String(res?.error || t("common.error"));
      showToast(t("toast.updateDownloadError", { error: errMsg }), "error", {
        actionLabel: t("settings.openReleasePage"),
        onAction: openReleasePage,
      });
    } catch (err) {
      const errMsg = String(err?.message || t("common.error"));
      showToast(t("toast.updateDownloadError", { error: errMsg }), "error", {
        actionLabel: t("settings.openReleasePage"),
        onAction: openReleasePage,
      });
    } finally {
      refreshUI();
    }
  }

  async function applyStagedUpdate() {
    if (isCheckOnly()) return;
    if (isApplyingUpdate) return;
    if (!canSelfUpdate() || typeof api.apply_staged_update !== "function") {
      await openReleasePage();
      return;
    }
    if (downloadState?.status !== "ready" || !downloadState?.staged_path) {
      showToast(t("toast.updateApplyNotReady"), "warning");
      return;
    }
    if (state.dirty) {
      if (typeof confirmAction !== "function") return;
      const confirmed = await confirmAction(
        t("modals.unsavedTitle"),
        t("modals.unsavedApplyUpdateMessage")
      );
      if (!confirmed) return;
    }
    isApplyingUpdate = true;
    refreshUI();
    try {
      const res = await api.apply_staged_update(downloadState.tag || null);
      if (res?.ok) {
        showToast(t("toast.updateApplying"), "info");
        return;
      }
      isApplyingUpdate = false;
      if (res?.error_code === "not_capable") {
        await loadCapabilities();
        await openReleasePage();
        return;
      }
      const errMsg = String(res?.error || t("common.error"));
      showToast(t("toast.updateApplyError", { error: errMsg }), "error", {
        actionLabel: t("settings.openReleasePage"),
        onAction: openReleasePage,
      });
    } catch (err) {
      isApplyingUpdate = false;
      const errMsg = String(err?.message || t("common.error"));
      showToast(t("toast.updateApplyError", { error: errMsg }), "error", {
        actionLabel: t("settings.openReleasePage"),
        onAction: openReleasePage,
      });
    } finally {
      refreshUI();
    }
  }

  async function cancelDownload() {
    if (isCheckOnly()) return;
    if (typeof api.cancel_update_download !== "function") return;
    if (btnCancelDownload) {
      btnCancelDownload.disabled = true;
    }
    try {
      const res = await api.cancel_update_download();
      if (res?.ok) {
        const nextState = extractDownloadState(res);
        if (nextState) {
          applyDownloadState(nextState, { notify: true });
        }
      }
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
    } finally {
      refreshUI();
    }
  }

  async function runUpdateCheck(manual = false) {
    if (isCheckingUpdates || typeof api.check_for_updates !== "function") return;
    isCheckingUpdates = true;
    if (manual && btnCheckUpdates) {
      btnCheckUpdates.disabled = true;
      btnCheckUpdates.textContent = t("settings.checkingUpdates");
    }
    try {
      const res = await api.check_for_updates(Boolean(manual));
      const resChannel = normalizeUpdateChannel(res?.channel);
      if (resChannel) {
        lastCheckChannel = resChannel;
      }
      if (res?.ok && res.has_update) {
        state.updateInfo = {
          version: res.latest_version,
          releaseUrl: res.release_url,
          channel: resChannel || getResolvedChannel(),
        };
        refreshUI();
        if (manual) {
          const channel = getResolvedChannel();
          const isItch = channel === "itch";
          const isSource = channel === "source";
          const validUrl = hasValidReleaseUrl(channel);
          let toastOptions;
          if (canSelfUpdate()) {
            toastOptions = {
              actionLabel: t("toast.updateOpenRelease"),
              onAction: () => {
                onOpenSettings?.();
                startDownload();
              },
            };
          } else if (isItch) {
            toastOptions = validUrl
              ? {
                  actionLabel: t("settings.openStorePage"),
                  onAction: openReleasePage,
                }
              : undefined;
          } else if (isSource) {
            toastOptions = validUrl
              ? {
                  actionLabel: t("settings.openReleasePage"),
                  onAction: openReleasePage,
                }
              : undefined;
          } else {
            toastOptions = {
              actionLabel: t("settings.openReleasePage"),
              onAction: openReleasePage,
            };
          }
          showToast(
            t("toast.updateAvailable", {
              version: formatVersion(res.latest_version),
            }),
            "info",
            toastOptions
          );
        }
      } else if (res?.ok) {
        state.updateInfo = null;
        refreshUI();
        if (manual) {
          showToast(
            t("toast.upToDate", {
              version: formatVersion(res.current_version || state.appVersion),
            }),
            "success"
          );
        }
      } else if (manual) {
        showToast(t("toast.updateCheckError"), "warning");
      }
    } catch {
      if (manual) {
        showToast(t("toast.updateCheckError"), "warning");
      }
    } finally {
      isCheckingUpdates = false;
      if (btnCheckUpdates) {
        btnCheckUpdates.disabled = false;
      }
      refreshUI();
    }
  }

  function handleTopbarUpdateClick() {
    if (canSelfUpdate()) {
      onOpenSettings?.();
    } else if (isCheckOnly()) {
      if (hasValidReleaseUrl(getResolvedChannel())) {
        openReleasePage();
      } else {
        onOpenSettings?.();
      }
    } else {
      openReleasePage();
    }
  }

  return {
    loadCapabilities,
    syncDownloadStatus,
    runUpdateCheck,
    startDownload,
    applyStagedUpdate,
    cancelDownload,
    openReleasePage,
    handleTopbarUpdateClick,
    refreshUI,
  };
}
