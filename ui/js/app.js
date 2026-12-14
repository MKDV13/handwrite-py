import { createEditor } from "./editor.js";
import {
  getLanguage,
  normalizeLanguage,
  setLanguage,
  t,
  translatePaperPreset,
} from "./i18n.js";
import { createInspector } from "./inspector.js";
import { createPreview } from "./preview.js";
import { createSheets } from "./sheets.js";

const STORAGE_LANG_KEY = "handwrite.language";
const STORAGE_THEME_KEY = "handwrite.theme";
const STORAGE_SEED_KEY = "handwrite.seed";
const PREVIEW_MAX_PAGES = 10;

let activeConfirmResolve = null;

function getApi() {
  return window.pywebview?.api;
}

function showToast(message, kind = "info", options = null) {
  const container = document.getElementById("toast-container");
  const toast = document.createElement("div");
  toast.className = `toast is-${kind}`;
  const span = document.createElement("span");
  span.textContent = message;
  toast.appendChild(span);

  const hasAction = Boolean(
    options?.actionLabel && typeof options?.onAction === "function"
  );
  if (hasAction) {
    const actionBtn = document.createElement("button");
    actionBtn.type = "button";
    actionBtn.className = "btn btn-sm toast-action";
    actionBtn.textContent = options.actionLabel;
    actionBtn.addEventListener("click", () => {
      toast.remove();
      options.onAction();
    });
    toast.appendChild(actionBtn);
  }

  container.appendChild(toast);

  setTimeout(() => {
    toast.remove();
  }, hasAction ? 7000 : 4200);
}

function confirmAction(title, message) {
  if (activeConfirmResolve) {
    return Promise.resolve(false);
  }

  const modal = document.getElementById("modal-confirm");
  const titleEl = document.getElementById("modal-confirm-title");
  const msgEl = document.getElementById("modal-confirm-message");
  const yesBtn = document.getElementById("btn-confirm-yes");
  const noBtn = document.getElementById("btn-confirm-no");

  titleEl.textContent = title;
  msgEl.textContent = message;
  modal.classList.remove("is-hidden");

  return new Promise((resolve) => {
    activeConfirmResolve = resolve;
    const cleanup = (answer) => {
      modal.classList.add("is-hidden");
      yesBtn.removeEventListener("click", onYes);
      noBtn.removeEventListener("click", onNo);
      window.removeEventListener("keydown", onKeyDown);
      activeConfirmResolve = null;
      resolve(answer);
    };
    const onYes = () => cleanup(true);
    const onNo = () => cleanup(false);
    const onKeyDown = (e) => {
      if (e.key === "Escape") {
        e.preventDefault();
        cleanup(false);
      }
    };
    yesBtn.addEventListener("click", onYes);
    noBtn.addEventListener("click", onNo);
    window.addEventListener("keydown", onKeyDown);
  });
}

async function initApp() {
  const api = getApi();
  if (!api) return;

  let initRes;
  try {
    initRes = await api.get_initial_state();
  } catch (err) {
    showToast(err?.message || "Falha ao inicializar.", "error");
    return;
  }
  if (!initRes?.ok) {
    showToast(initRes?.error || "Falha ao inicializar.", "error");
    return;
  }

  const state = {
    appVersion: initRes.app_version || initRes.app?.version || "1.0.0",
    updateInfo: null,
    baseDir: initRes.app?.base_dir || "",
    profiles: initRes.profiles || [],
    paperPresets: initRes.paper_presets || [],
    activeProfile: initRes.default_profile || "",
    customPaperPath: null,
    currentProjectPath: null,
    dirty: false,
    seed: null,
    theme: "system",
    activeView: "write",
    contentLanguage: "pt",
    contentLanguageExplicit: false,
  };
  let isSavingProject = false;
  let isCheckingUpdates = false;
  let previewRequestId = 0;

  // DOM References
  const topbarProfileSelect = document.getElementById("topbar-profile-select");
  const btnUpdateAvailable = document.getElementById("btn-update-available");
  const updateAvailableLabel = document.getElementById("update-available-label");
  const projectBadge = document.getElementById("project-badge");
  const projectNameText = document.getElementById("project-name-text");
  const btnOpenProject = document.getElementById("btn-open-project");
  const btnSaveProject = document.getElementById("btn-save-project");
  const btnExportPdf = document.getElementById("btn-export-pdf");

  const langButtons = Array.from(
    document.querySelectorAll(".segmented-btn[data-lang]")
  );
  const topbarThemeSelect = document.getElementById("topbar-theme-select");
  const editorCleanLangSelect = document.getElementById("editor-clean-lang");

  const selectPaperPreset = document.getElementById("select-paper-preset");
  const btnPickPaper = document.getElementById("btn-pick-paper");
  const paperCustomName = document.getElementById("paper-custom-name");
  const sliderScale = document.getElementById("slider-scale");
  const valScale = document.getElementById("val-scale");
  const sliderSpacing = document.getElementById("slider-spacing");
  const valSpacing = document.getElementById("val-spacing");
  const chkLatex = document.getElementById("chk-latex");
  const chkRitmo = document.getElementById("chk-ritmo");
  const chkEscaneado = document.getElementById("chk-escaneado");
  const chkCentralizar = document.getElementById("chk-centralizar");
  const chkPularPrimeiraLinha = document.getElementById("chk-pular-primeira-linha");

  const settingsLangSelect = document.getElementById("settings-language-select");
  const settingsThemeSelect = document.getElementById("settings-theme-select");
  const settingsSeedInput = document.getElementById("settings-seed-input");
  const btnOpenAppDir = document.getElementById("btn-open-app-dir");
  const btnOpenProfilesDir = document.getElementById("btn-open-profiles-dir");
  const btnCreateDesktopShortcut = document.getElementById("btn-create-desktop-shortcut");
  const settingsAppVersion = document.getElementById("settings-app-version");
  const settingsUpdateStatus = document.getElementById("settings-update-status");
  const btnDownloadUpdate = document.getElementById("btn-download-update");
  const btnCheckUpdates = document.getElementById("btn-check-updates");

  const navButtons = Array.from(document.querySelectorAll(".nav-item[data-nav]"));
  const views = {
    write: document.getElementById("view-write"),
    profiles: document.getElementById("view-profiles"),
    sheets: document.getElementById("view-sheets"),
    settings: document.getElementById("view-settings"),
  };

  function updateProjectBadge() {
    const fileName = state.currentProjectPath
      ? state.currentProjectPath.split(/[\\/]/).pop()
      : t("topbar.noProject");
    projectNameText.textContent = state.dirty ? `${fileName} *` : fileName;
    projectBadge.title = state.currentProjectPath || "";
    projectBadge.classList.toggle("is-dirty", state.dirty);
  }

  function markDirty() {
    if (!state.dirty) {
      state.dirty = true;
      updateProjectBadge();
    }
  }

  function populatePaperPresets() {
    const prev = selectPaperPreset.value;
    selectPaperPreset.replaceChildren();
    for (const preset of state.paperPresets) {
      const opt = document.createElement("option");
      opt.value = preset.label;
      opt.textContent = translatePaperPreset(preset.label);
      selectPaperPreset.appendChild(opt);
    }
    if (prev && state.paperPresets.some((p) => p.label === prev)) {
      selectPaperPreset.value = prev;
    } else if (initRes.defaults?.papel_preset) {
      selectPaperPreset.value = initRes.defaults.papel_preset;
    }
  }

  function updateCustomPaperLabel() {
    if (state.customPaperPath) {
      paperCustomName.textContent = state.customPaperPath.split(/[\\/]/).pop();
      paperCustomName.title = state.customPaperPath;
    } else {
      paperCustomName.textContent = t("write.noCustomPaper");
      paperCustomName.title = "";
    }
  }

  function applyTheme(theme, persistBackend = true) {
    const valid = ["system", "light", "dark"].includes(theme) ? theme : "system";
    state.theme = valid;
    document.documentElement.dataset.theme = valid;
    topbarThemeSelect.value = valid;
    settingsThemeSelect.value = valid;
    localStorage.setItem(STORAGE_THEME_KEY, valid);
    if (persistBackend && typeof api.set_theme === "function") {
      api.set_theme(valid).catch(() => {});
    }
  }

  function setContentLanguage(lang, explicit = true) {
    const valid = ["pt", "en", "es", "ru"].includes(lang) ? lang : "pt";
    state.contentLanguage = valid;
    if (explicit) {
      state.contentLanguageExplicit = true;
    }
    if (editorCleanLangSelect) {
      editorCleanLangSelect.value = valid;
    }
  }

  function uiLangToContentLang(uiLang) {
    if (uiLang === "en" || uiLang === "es" || uiLang === "ru") return uiLang;
    return "pt";
  }

  function formatVersion(raw) {
    const cleaned = String(raw ?? "").trim();
    if (!cleaned) return "v1.0.0";
    return /^v/i.test(cleaned) ? `v${cleaned.slice(1)}` : `v${cleaned}`;
  }

  function updateVersionUI() {
    if (settingsAppVersion) {
      settingsAppVersion.textContent = t("settings.currentVersion", {
        version: formatVersion(state.appVersion),
      });
    }

    if (state.updateInfo?.version) {
      const ver = formatVersion(state.updateInfo.version);
      if (updateAvailableLabel) {
        updateAvailableLabel.textContent = t("topbar.updateBadge", { version: ver });
      }
      if (btnUpdateAvailable) {
        const titleText = t("topbar.updateAvailableTitle", { version: ver });
        btnUpdateAvailable.title = titleText;
        btnUpdateAvailable.setAttribute("aria-label", titleText);
        btnUpdateAvailable.classList.remove("is-hidden");
      }
      if (settingsUpdateStatus) {
        settingsUpdateStatus.textContent = t("settings.updateAvailableInline", {
          version: ver,
        });
      }
      if (btnDownloadUpdate) {
        btnDownloadUpdate.classList.remove("is-hidden");
      }
    } else {
      if (btnUpdateAvailable) {
        btnUpdateAvailable.classList.add("is-hidden");
      }
      if (settingsUpdateStatus) {
        settingsUpdateStatus.textContent = "";
      }
      if (btnDownloadUpdate) {
        btnDownloadUpdate.classList.add("is-hidden");
      }
    }

    if (btnCheckUpdates && isCheckingUpdates) {
      btnCheckUpdates.textContent = t("settings.checkingUpdates");
    }
  }

  async function openReleasePage() {
    if (typeof api.open_release_page !== "function") return;
    try {
      const res = await api.open_release_page(state.updateInfo?.releaseUrl || null);
      if (!res?.ok) {
        showToast(res?.error || t("common.error"), "error");
      }
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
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
      if (res?.ok && res.has_update) {
        state.updateInfo = {
          version: res.latest_version,
          releaseUrl: res.release_url,
        };
        updateVersionUI();
        if (manual) {
          showToast(
            t("toast.updateAvailable", {
              version: formatVersion(res.latest_version),
            }),
            "info",
            {
              actionLabel: t("toast.updateOpenRelease"),
              onAction: openReleasePage,
            }
          );
        }
      } else if (res?.ok) {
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
        btnCheckUpdates.textContent = t("settings.checkUpdates");
      }
    }
  }

  function applyLanguage(lang, persistBackend = true) {
    const norm = setLanguage(lang);
    localStorage.setItem(STORAGE_LANG_KEY, norm);
    langButtons.forEach((btn) => {
      btn.classList.toggle(
        "is-active",
        normalizeLanguage(btn.dataset.lang) === norm
      );
    });
    settingsLangSelect.value = norm;
    if (persistBackend && typeof api.set_language === "function") {
      api.set_language(norm).catch(() => {});
    }
    if (!state.contentLanguageExplicit) {
      setContentLanguage(uiLangToContentLang(norm), false);
    }
    populatePaperPresets();
    updateCustomPaperLabel();
    updateProjectBadge();
    editor.refreshLabels();
    preview.refreshLabels();
    inspector.setProfiles(state.profiles, state.activeProfile);
    inspector.refreshLabels();
    sheets.setProfiles(state.profiles, state.activeProfile);
    sheets.refreshLabels();
    updateVersionUI();
  }

  function parseSeedValue(raw) {
    const trimmed = String(raw ?? "").trim();
    if (!trimmed) return null;
    if (!/^-?\d+$/.test(trimmed)) return undefined;
    return Number.parseInt(trimmed, 10);
  }

  // Submodules
  const preview = createPreview({
    viewportEl: document.getElementById("preview-viewport"),
    stageEl: document.getElementById("preview-stage"),
    imgEl: document.getElementById("preview-img"),
    emptyEl: document.getElementById("preview-empty"),
    loadingEl: document.getElementById("preview-loading"),
    pageLabelEl: document.getElementById("preview-page-label"),
    prevBtn: document.getElementById("btn-prev-page"),
    nextBtn: document.getElementById("btn-next-page"),
    zoomOutBtn: document.getElementById("btn-zoom-out"),
    zoomInBtn: document.getElementById("btn-zoom-in"),
    zoomLabelEl: document.getElementById("preview-zoom-label"),
    fitBtn: document.getElementById("btn-zoom-fit"),
    refreshBtn: document.getElementById("btn-refresh-preview"),
    statusTimeEl: document.getElementById("preview-status-time"),
    missingBadgeEl: document.getElementById("preview-missing-badge"),
    onRefresh: () => runPreview(),
  });

  const editor = createEditor({
    surfaceEl: document.getElementById("editor-surface"),
    colorButtons: Array.from(document.querySelectorAll(".color-btn[data-color]")),
    hexInput: document.getElementById("input-hex"),
    hexSwatch: document.getElementById("hex-swatch"),
    applyColorBtn: document.getElementById("btn-apply-hex"),
    clearColorsBtn: document.getElementById("btn-clear-colors"),
    latexButtons: Array.from(document.querySelectorAll(".latex-chip[data-latex]")),
    cleanAiBtn: document.getElementById("btn-clean-ai"),
    statsEl: document.getElementById("editor-stats"),
    onInvalidHex: () => showToast(t("toast.invalidHex"), "warning"),
    onChange: () => markDirty(),
    onCleanAi: async (plainText) => {
      try {
        const cleanLang = editorCleanLangSelect?.value || state.contentLanguage || "pt";
        const res = await api.clean_ai_text(
          plainText,
          Boolean(chkLatex.checked),
          cleanLang
        );
        if (!res?.ok) {
          showToast(res?.error || t("common.error"), "error");
          return;
        }
        if (res.changed) {
          editor.replacePlainText(res.texto);
          showToast(t("toast.cleanedAi"), "success");
        } else {
          showToast(t("toast.cleanedAiNoChange"), "info");
        }
      } catch (err) {
        showToast(err?.message || t("common.error"), "error");
      }
    },
  });

  const inspector = createInspector({
    elements: {
      profileSelect: document.getElementById("inspector-profile-select"),
      readonlyBadge: document.getElementById("inspector-readonly-badge"),
      newProfileBtn: document.getElementById("btn-new-profile"),
      covTextStats: document.getElementById("cov-text-stats"),
      covTextBar: document.getElementById("cov-text-bar"),
      covEnStats: document.getElementById("cov-en-stats"),
      covEnBar: document.getElementById("cov-en-bar"),
      covEsStats: document.getElementById("cov-es-stats"),
      covEsBar: document.getElementById("cov-es-bar"),
      covRuStats: document.getElementById("cov-ru-stats"),
      covRuBar: document.getElementById("cov-ru-bar"),
      covMathStats: document.getElementById("cov-math-stats"),
      covMathBar: document.getElementById("cov-math-bar"),
      searchInput: document.getElementById("inspector-search"),
      filterAllBtn: document.getElementById("filter-all-btn"),
      filterMissingBtn: document.getElementById("filter-missing-btn"),
      glyphGrid: document.getElementById("inspector-glyph-grid"),
      missingGrid: document.getElementById("inspector-missing-grid"),
      modalNewProfile: document.getElementById("modal-new-profile"),
      newProfileNameInput: document.getElementById("input-new-profile-name"),
      cloneSelect: document.getElementById("select-clone-profile"),
      cancelNewProfileBtn: document.getElementById("btn-cancel-new-profile"),
      confirmNewProfileBtn: document.getElementById("btn-confirm-new-profile"),
    },
    api: getApi,
    confirmAction,
    showToast,
    onSelectProfile: (profilePath) => selectActiveProfile(profilePath, false),
    onProfilesChanged: async (preferredPath = null) => {
      await refreshProfiles(preferredPath);
    },
  });

  const sheets = createSheets({
    elements: {
      guideTypeSelect: document.getElementById("guide-type-select"),
      guideVariationsInput: document.getElementById("guide-variations-input"),
      guideOutputDir: document.getElementById("guide-output-dir"),
      pickGuideDirBtn: document.getElementById("btn-pick-guide-dir"),
      generateGuideBtn: document.getElementById("btn-generate-guide"),
      openGuidePdfBtn: document.getElementById("btn-open-guide-pdf"),
      guideStatusBox: document.getElementById("guide-status-box"),
      scanFilesDisplay: document.getElementById("scan-files-display"),
      pickScanFilesBtn: document.getElementById("btn-pick-scan-files"),
      scanLayoutInput: document.getElementById("scan-layout-input"),
      pickLayoutFileBtn: document.getElementById("btn-pick-layout-file"),
      scanProfileSelect: document.getElementById("scan-profile-select"),
      accumulateCheckbox: document.getElementById("chk-accumulate-glyphs"),
      extractGlyphsBtn: document.getElementById("btn-extract-glyphs"),
      scanProgressBar: document.getElementById("scan-progress-bar"),
      scanStatusBox: document.getElementById("scan-status-box"),
    },
    api: getApi,
    showToast,
    onGuideLanguageChange: (lang) => setContentLanguage(lang, true),
    onProfilesChanged: async (preferredPath = null) => {
      await refreshProfiles(preferredPath);
    },
  });

  function syncProfileSelectors() {
    topbarProfileSelect.replaceChildren();
    for (const p of state.profiles) {
      const opt = document.createElement("option");
      opt.value = p.caminho;
      opt.textContent = p.nome;
      topbarProfileSelect.appendChild(opt);
    }
    if (state.activeProfile) {
      topbarProfileSelect.value = state.activeProfile;
    }
    inspector.setProfiles(state.profiles, state.activeProfile);
    sheets.setProfiles(state.profiles, state.activeProfile);
  }

  function findProfileByRef(ref) {
    if (!ref) return null;
    const low = String(ref).trim().toLowerCase();
    if (!low) return null;
    const byExact = state.profiles.find(
      (p) =>
        p.id.toLowerCase() === low ||
        p.caminho.toLowerCase() === low ||
        p.nome.toLowerCase() === low
    );
    if (byExact) return byExact;

    const folderName = String(ref)
      .replaceAll("\\", "/")
      .split("/")
      .filter(Boolean)
      .pop()
      ?.toLowerCase();
    if (!folderName) return null;
    if (folderName === "demo_profile") {
      return state.profiles.find((p) => p.id.toLowerCase() === "demo") || null;
    }
    if (folderName === "glifos") {
      return state.profiles.find((p) => p.id.toLowerCase() === "legacy_glifos") || null;
    }
    return state.profiles.find((p) => p.id.toLowerCase() === folderName) || null;
  }

  function resolveProfileMatch(ref) {
    if (!ref) return state.profiles[0]?.caminho || "";
    const match = findProfileByRef(ref);
    return match ? match.caminho : state.activeProfile;
  }

  function getActiveProfileId() {
    const match = state.profiles.find((p) => p.caminho === state.activeProfile);
    return match ? match.id : "";
  }

  function selectActiveProfile(profilePath, reloadInspector = true) {
    if (!profilePath) return;
    state.activeProfile = profilePath;
    topbarProfileSelect.value = profilePath;
    if (reloadInspector && state.activeView === "profiles") {
      inspector.loadGlyphs(profilePath);
    }
  }

  async function refreshProfiles(preferredPath = null) {
    try {
      const res = await api.list_profiles();
      if (!res?.ok) return;
      state.profiles = res.profiles || [];
      if (preferredPath) {
        state.activeProfile = resolveProfileMatch(preferredPath);
      } else if (
        !state.profiles.some((p) => p.caminho === state.activeProfile)
      ) {
        state.activeProfile = state.profiles[0]?.caminho || "";
      }
      syncProfileSelectors();
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
    }
  }

  function buildProjectState() {
    const presetLabel = selectPaperPreset.value;
    const preset = state.paperPresets.find((p) => p.label === presetLabel);
    const isCustom = presetLabel === "Folha personalizada (PDF/Img)";

    return {
      segments: editor.getSegments(),
      cor_padrao: editor.getDefaultColor(),
      profile: getActiveProfileId(),
      papel_preset: presetLabel,
      pauta: isCustom ? false : Boolean(preset?.pauta ?? true),
      pauta_mm: isCustom ? null : preset?.pauta_mm ?? 7.0,
      fundo_personalizado: isCustom ? state.customPaperPath : null,
      escala: Number.parseFloat(sliderScale.value),
      espacamento: Number.parseFloat(sliderSpacing.value),
      latex: Boolean(chkLatex.checked),
      ritmo_humano: Boolean(chkRitmo.checked),
      modo_escaneado: Boolean(chkEscaneado.checked),
      centralizar_equacoes: Boolean(chkCentralizar.checked),
      pular_primeira_linha: Boolean(chkPularPrimeiraLinha.checked),
      seed: state.seed,
    };
  }

  async function runPreview() {
    const text = editor.getPlainText();
    if (!text.trim()) {
      previewRequestId += 1;
      preview.setLoading(false);
      preview.clear(t("preview.noText"));
      return;
    }

    const requestId = ++previewRequestId;
    preview.setLoading(true);
    try {
      const payload = { ...buildProjectState(), max_paginas: PREVIEW_MAX_PAGES };
      const res = await api.render_preview(payload);
      if (requestId !== previewRequestId) return;
      if (!res?.ok) {
        showToast(res?.error || t("common.error"), "error");
        return;
      }
      preview.setResult(res);
      if (res.truncated) {
        showToast(
          t("preview.truncatedToast", { max: res.max_pages || PREVIEW_MAX_PAGES }),
          "info"
        );
      }
    } catch (err) {
      if (requestId !== previewRequestId) return;
      showToast(err?.message || t("common.error"), "error");
    } finally {
      if (requestId === previewRequestId) {
        preview.setLoading(false);
      }
    }
  }

  function applyLoadedProject(projectState, path) {
    state.currentProjectPath = path;
    state.dirty = false;
    const rawProfileRef = String(projectState.profile || "").trim();
    const matchedProfile = rawProfileRef ? findProfileByRef(rawProfileRef) : null;
    if (matchedProfile) {
      state.activeProfile = matchedProfile.caminho;
    } else {
      if (!state.profiles.some((p) => p.caminho === state.activeProfile)) {
        state.activeProfile = state.profiles[0]?.caminho || "";
      }
      if (rawProfileRef) {
        showToast(t("toast.profileNotFound", { name: rawProfileRef }), "warning");
      }
    }
    syncProfileSelectors();

    editor.setState({
      segments: projectState.segments || [],
      defaultColor: projectState.cor_padrao || "#141414",
    });

    if (projectState.papel_preset) {
      selectPaperPreset.value = projectState.papel_preset;
    }
    state.customPaperPath = projectState.fundo_personalizado || null;
    updateCustomPaperLabel();

    const scale = Number(projectState.escala ?? 0.68);
    sliderScale.value = scale.toFixed(2);
    valScale.textContent = scale.toFixed(2);

    const spacing = Number(projectState.espacamento ?? 0.85);
    sliderSpacing.value = spacing.toFixed(2);
    valSpacing.textContent = spacing.toFixed(2);

    chkLatex.checked = Boolean(projectState.latex);
    chkRitmo.checked = Boolean(projectState.ritmo_humano);
    chkEscaneado.checked = Boolean(projectState.modo_escaneado);
    chkCentralizar.checked = Boolean(projectState.centralizar_equacoes);
    chkPularPrimeiraLinha.checked = Boolean(projectState.pular_primeira_linha);

    state.seed =
      projectState.seed !== null && projectState.seed !== undefined
        ? Number.parseInt(projectState.seed, 10)
        : null;
    settingsSeedInput.value = state.seed !== null ? String(state.seed) : "";

    updateProjectBadge();
    if (editor.getPlainText().trim()) {
      runPreview();
    } else {
      preview.clear();
    }
  }

  async function handleOpenProject() {
    try {
      const pick = await api.pick_project_file();
      if (!pick?.ok) {
        showToast(pick?.error || t("common.error"), "error");
        return;
      }
      if (pick.cancelled || !pick.path) return;

      const loaded = await api.load_project(pick.path);
      if (!loaded?.ok) {
        showToast(loaded?.error || t("common.error"), "error");
        return;
      }
      applyLoadedProject(loaded.state, loaded.path);
      showToast(
        t("toast.projectLoaded", {
          name: loaded.path.split(/[\\/]/).pop(),
        }),
        "success"
      );
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
    }
  }

  async function handleSaveProject() {
    if (isSavingProject) return;
    isSavingProject = true;
    btnSaveProject.disabled = true;
    try {
      let targetPath = state.currentProjectPath;
      if (!targetPath) {
        const dlg = await api.save_project_dialog("projeto.hwpy");
        if (!dlg?.ok) {
          showToast(dlg?.error || t("common.error"), "error");
          return;
        }
        if (dlg.cancelled || !dlg.path) return;
        targetPath = dlg.path;
      }

      const res = await api.save_project(buildProjectState(), targetPath);
      if (!res?.ok) {
        showToast(res?.error || t("common.error"), "error");
        return;
      }
      state.currentProjectPath = res.path;
      state.dirty = false;
      updateProjectBadge();
      showToast(
        t("toast.projectSaved", { name: res.path.split(/[\\/]/).pop() }),
        "success"
      );
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
    } finally {
      isSavingProject = false;
      btnSaveProject.disabled = false;
    }
  }

  async function handleExportPdf() {
    if (btnExportPdf.disabled) return;
    btnExportPdf.disabled = true;
    try {
      const dlg = await api.save_pdf_dialog("documento.pdf");
      if (!dlg?.ok) {
        showToast(dlg?.error || t("common.error"), "error");
        return;
      }
      if (dlg.cancelled || !dlg.path) return;

      const res = await api.export_pdf(buildProjectState(), dlg.path);
      if (!res?.ok) {
        if (!res?.cancelled) {
          showToast(res?.error || t("common.error"), "error");
        }
        return;
      }
      showToast(
        t("toast.pdfExported", { pages: res.num_pages }),
        "success"
      );
      await api.open_in_os(res.pdf);
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
    } finally {
      btnExportPdf.disabled = false;
    }
  }

  function switchView(name) {
    if (!views[name]) return;
    state.activeView = name;
    navButtons.forEach((btn) => {
      btn.classList.toggle("is-active", btn.dataset.nav === name);
    });
    Object.entries(views).forEach(([key, section]) => {
      section.classList.toggle("is-active", key === name);
    });
    if (name === "profiles" && state.activeProfile) {
      inspector.loadGlyphs(state.activeProfile);
    } else if (name === "write") {
      requestAnimationFrame(() => preview.fitToViewport());
    }
  }

  // Event Wiring
  navButtons.forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.nav));
  });

  topbarProfileSelect.addEventListener("change", () => {
    selectActiveProfile(topbarProfileSelect.value, true);
    markDirty();
  });

  btnOpenProject.addEventListener("click", handleOpenProject);
  btnSaveProject.addEventListener("click", handleSaveProject);
  btnExportPdf.addEventListener("click", handleExportPdf);

  langButtons.forEach((btn) => {
    btn.addEventListener("click", () => applyLanguage(btn.dataset.lang));
  });
  settingsLangSelect.addEventListener("change", () =>
    applyLanguage(settingsLangSelect.value)
  );
  if (editorCleanLangSelect) {
    editorCleanLangSelect.addEventListener("change", () =>
      setContentLanguage(editorCleanLangSelect.value, true)
    );
  }

  topbarThemeSelect.addEventListener("change", () =>
    applyTheme(topbarThemeSelect.value)
  );
  settingsThemeSelect.addEventListener("change", () =>
    applyTheme(settingsThemeSelect.value)
  );

  selectPaperPreset.addEventListener("change", () => markDirty());

  btnPickPaper.addEventListener("click", async () => {
    try {
      const res = await api.pick_paper_file();
      if (!res?.ok) {
        showToast(res?.error || t("common.error"), "error");
        return;
      }
      if (!res.cancelled && res.path) {
        state.customPaperPath = res.path;
        selectPaperPreset.value = "Folha personalizada (PDF/Img)";
        updateCustomPaperLabel();
        markDirty();
      }
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
    }
  });

  sliderScale.addEventListener("input", () => {
    valScale.textContent = Number.parseFloat(sliderScale.value).toFixed(2);
    markDirty();
  });

  sliderSpacing.addEventListener("input", () => {
    valSpacing.textContent = Number.parseFloat(sliderSpacing.value).toFixed(2);
    markDirty();
  });

  [chkLatex, chkRitmo, chkEscaneado, chkCentralizar, chkPularPrimeiraLinha].forEach((chk) => {
    chk.addEventListener("change", () => markDirty());
  });

  settingsSeedInput.addEventListener("change", () => {
    const parsed = parseSeedValue(settingsSeedInput.value);
    if (parsed === undefined) {
      showToast(t("settings.seedInvalid"), "warning");
      settingsSeedInput.value = state.seed !== null ? String(state.seed) : "";
      return;
    }
    state.seed = parsed;
    if (parsed === null) {
      localStorage.removeItem(STORAGE_SEED_KEY);
    } else {
      localStorage.setItem(STORAGE_SEED_KEY, String(parsed));
    }
    if (typeof api.set_seed === "function") {
      api.set_seed(parsed).catch(() => {});
    }
    markDirty();
  });

  btnOpenAppDir.addEventListener("click", async () => {
    if (!state.baseDir) return;
    try {
      const res = await api.open_in_os(state.baseDir);
      if (!res?.ok) showToast(res?.error || t("common.error"), "error");
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
    }
  });

  btnOpenProfilesDir.addEventListener("click", async () => {
    try {
      const res = await api.open_profiles_folder();
      if (!res?.ok) showToast(res?.error || t("common.error"), "error");
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
    }
  });

  if (btnCreateDesktopShortcut) {
    btnCreateDesktopShortcut.addEventListener("click", async () => {
      btnCreateDesktopShortcut.disabled = true;
      try {
        const res = await api.criar_atalho_desktop();
        if (res?.ok) {
          showToast(t("toast.shortcutCreated"), "success");
        } else {
          showToast(
            res?.error
              ? t("toast.shortcutError", { error: res.error })
              : t("common.error"),
            "error"
          );
        }
      } catch (err) {
        showToast(
          t("toast.shortcutError", { error: err?.message || String(err) }),
          "error"
        );
      } finally {
        btnCreateDesktopShortcut.disabled = false;
      }
    });
  }

  if (btnUpdateAvailable) {
    btnUpdateAvailable.addEventListener("click", openReleasePage);
  }
  if (btnDownloadUpdate) {
    btnDownloadUpdate.addEventListener("click", openReleasePage);
  }
  if (btnCheckUpdates) {
    btnCheckUpdates.addEventListener("click", () => runUpdateCheck(true));
  }

  // Global keyboard shortcuts (Ctrl+S save project)
  window.addEventListener("keydown", (e) => {
    if (
      (e.ctrlKey || e.metaKey) &&
      !e.altKey &&
      !e.shiftKey &&
      (e.code === "KeyS" || e.key.toLowerCase() === "s")
    ) {
      e.preventDefault();
      handleSaveProject();
    }
  });

  // Initial state hydration
  chkPularPrimeiraLinha.checked = Boolean(initRes.defaults?.pular_primeira_linha);
  sheets.setBaseDir(state.baseDir);
  syncProfileSelectors();

  const savedTheme = initRes.theme || localStorage.getItem(STORAGE_THEME_KEY) || "system";
  applyTheme(savedTheme, false);

  const backendSeed =
    initRes.seed !== undefined && initRes.seed !== null
      ? initRes.seed
      : localStorage.getItem(STORAGE_SEED_KEY);
  const parsedSeed = parseSeedValue(backendSeed);
  if (parsedSeed !== undefined && parsedSeed !== null) {
    state.seed = parsedSeed;
    settingsSeedInput.value = String(parsedSeed);
    localStorage.setItem(STORAGE_SEED_KEY, String(parsedSeed));
  }

  const savedLang = normalizeLanguage(
    initRes.language || localStorage.getItem(STORAGE_LANG_KEY) || getLanguage()
  );
  applyLanguage(savedLang, false);
  updateProjectBadge();
  updateVersionUI();

  setTimeout(() => {
    runUpdateCheck(false);
  }, 0);
}

if (window.pywebview?.api) {
  initApp();
} else {
  window.addEventListener("pywebviewready", () => {
    initApp();
  });
}
