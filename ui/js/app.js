import { createDigitalCapture } from "./digital_pad.js";
import { createEditor } from "./editor.js";
import {
  detectBrowserLanguage,
  formatBackendError,
  getLanguage,
  normalizeLanguage,
  setLanguage,
  t,
  translatePaperPreset,
  applyTranslations,
} from "./i18n.js";
import { createInspector } from "./inspector.js";
import { createModals, trapModalFocus } from "./modals.js";
import { createPdfRegionsEditor } from "./pdf_regions.js";
import { createPreview } from "./preview.js";
import { createProjectIo } from "./project_io.js";
import { createDndHandlers } from "./dnd.js";
import { createSheets } from "./sheets.js";
import { createShortcuts } from "./shortcuts.js";
import {
  clampSplitRatio,
  createUpdatesController,
  formatVersion,
  parseSeedValue,
  SPLIT_MIN_EDITOR_PX,
  SPLIT_MIN_PREVIEW_PX,
  SPLIT_RATIO_DEFAULT,
  SPLIT_RATIO_MAX,
  SPLIT_RATIO_MIN,
  STORAGE_LANG_KEY,
  STORAGE_SEED_KEY,
  STORAGE_SPLIT_RATIO_KEY,
  STORAGE_THEME_KEY,
  uiLangToContentLang,
} from "./settings.js";

const i18nFallbackTimer = setTimeout(() => {
  document.documentElement.classList.remove("i18n-pending");
}, 600);
applyTranslations();
document.documentElement.classList.remove("i18n-pending");
clearTimeout(i18nFallbackTimer);
const PREVIEW_MAX_PAGES = 10;
const AUTO_PREVIEW_TEXT_SHORT_MS = 320;
const AUTO_PREVIEW_TEXT_LONG_MS = 650;
const AUTO_PREVIEW_LONG_TEXT_CHARS = 1200;
const AUTO_PREVIEW_CONTROL_MS = 180;
const UPDATING_PILL_DELAY_MS = 120;
const AUTOSAVE_INTERVAL_MS = 30000;

const STORAGE_SIDEBAR_COLLAPSED_KEY = "handwrite_sidebar_collapsed";
const STORAGE_ACCORDIONS_KEY = "handwrite_inspector_accordions";
const STORAGE_WORKSPACE_SPLIT_WIDTHS_KEY = "handwrite_workspace_split_widths";
const STORAGE_INSPECTOR_COLLAPSED_KEY = "handwrite_inspector_collapsed";

const WORKSPACE_DEFAULT_INSPECTOR_W = 268;
const WORKSPACE_MIN_EDITOR_W = 260;
const WORKSPACE_MAX_EDITOR_W = 900;
const WORKSPACE_MIN_INSPECTOR_W = 216;
const WORKSPACE_MAX_INSPECTOR_W = 420;
const WORKSPACE_MIN_PREVIEW_W = 280;
const WORKSPACE_SPLITTER_W = 8;
const WORKSPACE_SPLITTER_STEP_PX = 24;

const DEFAULT_ACCORDION_STATES = {
  paper: true,
  calligraphy: true,
  export: false,
};

function readSidebarCollapsed() {
  try {
    return localStorage.getItem(STORAGE_SIDEBAR_COLLAPSED_KEY) === "1";
  } catch {
    return false;
  }
}

function writeSidebarCollapsed(collapsed) {
  try {
    localStorage.setItem(STORAGE_SIDEBAR_COLLAPSED_KEY, collapsed ? "1" : "0");
  } catch {
    // Ignore storage errors
  }
}

function readInspectorCollapsed() {
  try {
    return localStorage.getItem(STORAGE_INSPECTOR_COLLAPSED_KEY) === "1";
  } catch {
    return false;
  }
}

function writeInspectorCollapsed(collapsed) {
  try {
    localStorage.setItem(STORAGE_INSPECTOR_COLLAPSED_KEY, collapsed ? "1" : "0");
  } catch {
    // Ignore storage errors
  }
}

function readWorkspaceSplitWidths() {
  try {
    const raw = localStorage.getItem(STORAGE_WORKSPACE_SPLIT_WIDTHS_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      return null;
    }
    const editorW = Number(parsed.editorW);
    const inspectorW = Number(parsed.inspectorW);
    if (!Number.isFinite(editorW) || !Number.isFinite(inspectorW)) {
      return null;
    }
    return {
      editorW: Math.round(
        Math.min(WORKSPACE_MAX_EDITOR_W, Math.max(WORKSPACE_MIN_EDITOR_W, editorW))
      ),
      inspectorW: Math.round(
        Math.min(
          WORKSPACE_MAX_INSPECTOR_W,
          Math.max(WORKSPACE_MIN_INSPECTOR_W, inspectorW)
        )
      ),
    };
  } catch {
    return null;
  }
}

function writeWorkspaceSplitWidths(widths) {
  if (!widths || typeof widths !== "object") return;
  const editorW = Number(widths.editorW);
  const inspectorW = Number(widths.inspectorW);
  if (!Number.isFinite(editorW) || !Number.isFinite(inspectorW)) return;
  const safe = {
    editorW: Math.round(
      Math.min(WORKSPACE_MAX_EDITOR_W, Math.max(WORKSPACE_MIN_EDITOR_W, editorW))
    ),
    inspectorW: Math.round(
      Math.min(
        WORKSPACE_MAX_INSPECTOR_W,
        Math.max(WORKSPACE_MIN_INSPECTOR_W, inspectorW)
      )
    ),
  };
  try {
    localStorage.setItem(
      STORAGE_WORKSPACE_SPLIT_WIDTHS_KEY,
      JSON.stringify(safe)
    );
  } catch {
    // Ignore storage errors
  }
}

function readAccordionStates() {
  const states = { ...DEFAULT_ACCORDION_STATES };
  try {
    const raw = localStorage.getItem(STORAGE_ACCORDIONS_KEY);
    if (!raw) return states;
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      return states;
    }
    for (const key of Object.keys(DEFAULT_ACCORDION_STATES)) {
      if (typeof parsed[key] === "boolean") {
        states[key] = parsed[key];
      }
    }
  } catch {
    return { ...DEFAULT_ACCORDION_STATES };
  }
  return states;
}

function writeAccordionStates(states) {
  const safe = {};
  for (const key of Object.keys(DEFAULT_ACCORDION_STATES)) {
    safe[key] = Boolean(states?.[key]);
  }
  try {
    localStorage.setItem(STORAGE_ACCORDIONS_KEY, JSON.stringify(safe));
  } catch {
    // Ignore storage errors
  }
}

function hydrateHudShellLayout() {
  const shellEl = document.getElementById("app-shell");
  if (shellEl) {
    shellEl.classList.toggle("sidebar-collapsed", readSidebarCollapsed());
  }
  const writeGridEl = document.getElementById("write-grid");
  if (writeGridEl) {
    writeGridEl.classList.toggle(
      "inspector-collapsed",
      readInspectorCollapsed()
    );
    const savedWidths = readWorkspaceSplitWidths();
    if (savedWidths) {
      writeGridEl.style.setProperty("--col-editor-w", `${savedWidths.editorW}px`);
      writeGridEl.style.setProperty(
        "--col-inspector-w",
        `${savedWidths.inspectorW}px`
      );
    }
  }
  const accordionStates = readAccordionStates();
  document
    .querySelectorAll("details.inspector-accordion[data-accordion-id]")
    .forEach((detailsEl) => {
      const id = detailsEl.dataset.accordionId;
      if (id && Object.prototype.hasOwnProperty.call(accordionStates, id)) {
        detailsEl.open = Boolean(accordionStates[id]);
      }
    });
}

hydrateHudShellLayout();

const DND_MAX_FILE_BYTES = 50 * 1024 * 1024;
const DND_MAX_FILES = 64;
const DND_MAX_BATCH_BYTES = 200 * 1024 * 1024;
const DND_DEDUP_WINDOW_MS = 2500;
const DND_PROJECT_EXTS = new Set([".hwpy"]);
const DND_LAYOUT_EXTS = new Set([".json"]);
const DND_DOCUMENT_EXTS = new Set([".docx", ".md", ".markdown", ".txt"]);
const DND_IMAGE_EXTS = new Set([
  ".png",
  ".jpg",
  ".jpeg",
  ".webp",
  ".bmp",
  ".tif",
  ".tiff",
]);
const DND_MEDIA_EXTS = new Set([
  ".pdf",
  ...DND_IMAGE_EXTS,
]);

function getApi() {
  return window.pywebview?.api;
}

const modalController = createModals();
const { showToast, confirmAction, chooseAction, promptInput } = modalController;
const confirmDangerAction = (title, message, options = null) =>
  confirmAction(title, message, { ...options, variant: "danger" });
// The modal module owns activeConfirmResolve and its listener cleanup.

function isShortcutsModalOpen() {
  const shortcutsModal = document.getElementById("shortcuts-modal");
  return Boolean(
    shortcutsModal &&
      !shortcutsModal.hidden &&
      !shortcutsModal.classList.contains("is-hidden")
  );
}

function isTemplatesModalOpen() {
  const templatesModal = document.getElementById("templates-modal");
  return Boolean(
    templatesModal &&
      !templatesModal.hidden &&
      !templatesModal.classList.contains("is-hidden")
  );
}

function isOperationProgressOpen() {
  const progressModal = document.getElementById("operation-progress-modal");
  return Boolean(
    progressModal &&
      !progressModal.hidden &&
      !progressModal.classList.contains("is-hidden")
  );
}

function isAnyModalOpen() {
  if (modalController.isAnyModalOpen()) return true;
  if (isShortcutsModalOpen()) return true;
  if (isTemplatesModalOpen()) return true;
  if (isOperationProgressOpen()) return true;
  const autofillModal = document.getElementById("modal-autofill-json");
  if (autofillModal && !autofillModal.classList.contains("is-hidden")) return true;
  const replicateModal = document.getElementById("replicate-regions-modal");
  return Boolean(replicateModal && !replicateModal.classList.contains("is-hidden"));
}

function isEditableShortcutTarget(el) {
  if (!el || typeof el.tagName !== "string") return false;
  const tag = el.tagName.toUpperCase();
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") {
    return true;
  }
  return Boolean(el.isContentEditable);
}

function isCtrlSlashShortcut(e) {
  return Boolean(
    (e.ctrlKey || e.metaKey) &&
      !e.altKey &&
      !e.shiftKey &&
      (e.key === "/" || e.code === "Slash" || e.code === "IntlRo")
  );
}

function isSecondaryShortcutsKey(e) {
  const modShiftSlash = Boolean(
    (e.ctrlKey || e.metaKey) &&
      e.shiftKey &&
      !e.altKey &&
      (e.key === "?" || e.key === "/" || e.code === "Slash" || e.code === "IntlRo")
  );
  const plainQuestion = Boolean(
    !e.ctrlKey && !e.metaKey && !e.altKey && e.key === "?"
  );
  if (!modShiftSlash && !plainQuestion) return false;
  if (
    isEditableShortcutTarget(e.target) ||
    isEditableShortcutTarget(document.activeElement)
  ) {
    return false;
  }
  return true;
}

async function initApp() {
  const api = getApi();
  if (!api) return;

  let initRes;
  try {
    initRes = await api.get_initial_state();
  } catch (err) {
    showToast(err?.message || t("toast.initError"), "error");
    return;
  }
  if (!initRes?.ok) {
    showToast(formatBackendError(initRes, "toast.initError"), "error");
    return;
  }

  const state = {
    appVersion: initRes.app_version || initRes.app?.version || "1.5.3",
    updateInfo: null,
    baseDir: initRes.app?.base_dir || "",
    profiles: initRes.profiles || [],
    paperPresets: initRes.paper_presets || [],
    pageSizePresets: initRes.page_size_presets || [],
    activeProfile: initRes.default_profile || "",
    customPaperPath: null,
    penInstrument: initRes.defaults?.pen_instrument || "ballpoint",
    foldMode: initRes.defaults?.fold_mode || "none",
    finishMode: initRes.defaults?.finish_mode || "clean",
    pageSizePreset: initRes.defaults?.page_size_preset || "original",
    pageWidthMm: Number(initRes.defaults?.page_width_mm ?? 210),
    pageHeightMm: Number(initRes.defaults?.page_height_mm ?? 297),
    pageOrientation: initRes.defaults?.page_orientation || "portrait",
    pageFitMode: initRes.defaults?.page_fit_mode || "contain",
    exportQuality: initRes.defaults?.export_quality || "lossless",
    scanEffectScope: initRes.defaults?.scan_effect_scope || "ink_only",
    bookletMode: Boolean(initRes.defaults?.booklet_mode ?? false),
    bookletDirection: initRes.defaults?.booklet_direction || "ltr",
    bookletSheet: initRes.defaults?.booklet_sheet || "auto",
    bookletBlankPosition:
      initRes.defaults?.booklet_blank_position || "before_back_cover",
    bookletFoldGuide: Boolean(initRes.defaults?.booklet_fold_guide ?? true),
    lastPdfPageMetrics: null,
    currentProjectPath: null,
    currentProjectDisplayName: null,
    recentProjects: Array.isArray(initRes.recent_projects)
      ? initRes.recent_projects
      : [],
    continuousPresets: Array.isArray(initRes.global_presets?.continuous)
      ? initRes.global_presets.continuous
      : [],
    dirty: false,
    seed: null,
    editorSplitRatio: SPLIT_RATIO_DEFAULT,
    theme: "system",
    activeView: "write",
    contentLanguage: "pt",
    contentLanguageExplicit: false,
    figures: [],
    writeMode: "continuous",
    lastMissingChars: [],
  };
  let isSavingProject = false;
  let editRevision = 0;
  let lastAutosavedRevision = 0;
  let isAutosaving = false;
  let autosaveTimerId = null;
  let previewRequestId = 0;
  let previewTimer = null;
  let currentContinuousPageIndex = 0;
  let isDemoBootTextActive = false;
  let hasBooted = false;
  let updatingPillTimer = null;
  const activePreviewRenderTokens = new Set();
  let continuousPageCache = new Map();
  let continuousCacheKey = "";

  function beginPreviewUpdating(token) {
    activePreviewRenderTokens.add(token);
    if (activePreviewRenderTokens.size === 1 && !updatingPillTimer) {
      updatingPillTimer = setTimeout(() => {
        updatingPillTimer = null;
        if (activePreviewRenderTokens.size > 0 && previewUpdatingPill) {
          previewUpdatingPill.hidden = false;
          previewUpdatingPill.classList.remove("is-hidden");
        }
      }, UPDATING_PILL_DELAY_MS);
    }
  }

  function endPreviewUpdating(token) {
    activePreviewRenderTokens.delete(token);
    if (activePreviewRenderTokens.size === 0) {
      clearTimeout(updatingPillTimer);
      updatingPillTimer = null;
      if (previewUpdatingPill) {
        previewUpdatingPill.hidden = true;
        previewUpdatingPill.classList.add("is-hidden");
      }
    }
  }

  function invalidateContinuousPreview() {
    clearTimeout(previewTimer);
    previewTimer = null;
    previewRequestId += 1;
    continuousPageCache.clear();
    continuousCacheKey = "";
    preview.setLoading(false);
  }

  function scheduleAutoPreview(reason = "control") {
    if (!hasBooted || state.activeView !== "write") return;
    if (state.writeMode === "pdf_regions") {
      if (pdfRegions.hasDocument()) {
        pdfRegions.scheduleGlobalAutoPreview({
          forceFit: reason === "page_size",
        });
      }
      return;
    }

    clearTimeout(previewTimer);
    const plain = editor.getPlainText();
    if (!plain.trim() && state.figures.length === 0) {
      invalidateContinuousPreview();
      preview.clear(t("preview.noText"), "preview.noText");
      return;
    }

    const delayMs =
      reason === "text"
        ? plain.length > AUTO_PREVIEW_LONG_TEXT_CHARS
          ? AUTO_PREVIEW_TEXT_LONG_MS
          : AUTO_PREVIEW_TEXT_SHORT_MS
        : AUTO_PREVIEW_CONTROL_MS;

    previewTimer = setTimeout(() => {
      previewTimer = null;
      requestContinuousPage(currentContinuousPageIndex, {
        forceFit: reason === "page_size",
        resetCache: true,
        showOverlay: false,
      });
    }, delayMs);
  }

  // DOM References
  const appShell = document.getElementById("app-shell");
  const btnToggleSidebar = document.getElementById("btn-toggle-sidebar");
  const btnShortcutsHelp = document.getElementById("btn-shortcuts-help");
  const btnSettingsOpenShortcuts = document.getElementById("btn-settings-open-shortcuts");
  const shortcutsModalEl = document.getElementById("shortcuts-modal");
  const btnCloseShortcutsModal = document.getElementById("btn-close-shortcuts-modal");
  const btnOpenTemplates = document.getElementById("btn-open-templates");
  const templatesModalEl = document.getElementById("templates-modal");
  const btnCloseTemplatesModal = document.getElementById("btn-close-templates-modal");
  const templatesGridEl = document.getElementById("templates-grid");
  const previewUpdatingPill = document.getElementById("preview-updating-pill");
  const btnProfilesGoDigital = document.getElementById("btn-profiles-go-digital");
  const btnProfilesGoSheets = document.getElementById("btn-profiles-go-sheets");
  const btnSheetsMethodDigital = document.getElementById("btn-sheets-method-digital");
  const btnSheetsMethodPrinted = document.getElementById("btn-sheets-method-printed");
  const digitalCapturePanelEl = document.getElementById("digital-capture-panel");
  const sheetsPrintedWorkflowEl = document.getElementById("sheets-printed-workflow");
  const btnSheetsOpenProfiles = document.getElementById("btn-sheets-open-profiles");
  const btnQuickPrefs = document.getElementById("btn-quick-prefs");
  const quickPrefsPopover = document.getElementById("quick-prefs-popover");
  const inspectorAccordions = Array.from(
    document.querySelectorAll("details.inspector-accordion[data-accordion-id]")
  );
  const topbarProfileSelect = document.getElementById("topbar-profile-select");
  const btnUpdateAvailable = document.getElementById("btn-update-available");
  const updateAvailableLabel = document.getElementById("update-available-label");
  const projectBadge = document.getElementById("project-badge");
  const projectNameText = document.getElementById("project-name-text");
  const btnOpenProject = document.getElementById("btn-open-project");
  const btnRecentProjects = document.getElementById("btn-recent-projects");
  const recentProjectsPopover = document.getElementById("recent-projects-popover");
  const recentProjectsList = document.getElementById("recent-projects-list");
  const recentProjectsEmpty = document.getElementById("recent-projects-empty");
  const btnClearRecentProjects = document.getElementById("btn-clear-recent-projects");
  const btnSaveProject = document.getElementById("btn-save-project");
  const btnSaveAsProject = document.getElementById("btn-save-as-project");
  const btnImportDoc = document.getElementById("btn-import-doc");
  const btnExportPdf = document.getElementById("btn-export-pdf");
  const btnExportPngs = document.getElementById("btn-export-pngs");
  const btnExportCbz = document.getElementById("btn-export-cbz");
  const chkExportTransparentPng = document.getElementById(
    "chk-export-transparent-png"
  );
  const previewMissingBadgeEl = document.getElementById("preview-missing-badge");
  const missingCharsPopoverEl = document.getElementById("missing-chars-popover");
  const missingCharsListEl = document.getElementById("missing-chars-list");
  const btnCloseMissingPopover = document.getElementById("btn-close-missing-popover");
  const operationProgressModalEl = document.getElementById("operation-progress-modal");
  const operationProgressTitleEl = document.getElementById("operation-progress-title");
  const operationProgressBarEl = document.getElementById("operation-progress-bar");
  const operationProgressTextEl = document.getElementById("operation-progress-text");
  const btnCancelOperation = document.getElementById("btn-cancel-operation");

  const langButtons = Array.from(
    document.querySelectorAll(".segmented-btn[data-lang]")
  );
  const topbarThemeSelect = document.getElementById("topbar-theme-select");
  const editorCleanLangSelect = document.getElementById("editor-clean-lang");

  const selectContinuousPreset = document.getElementById("select-continuous-preset");
  const btnSaveContinuousPreset = document.getElementById("btn-save-continuous-preset");
  const btnDeleteContinuousPreset = document.getElementById("btn-delete-continuous-preset");
  const selectPaperPreset = document.getElementById("select-paper-preset");
  const selectPenInstrument = document.getElementById("select-pen-instrument");
  const selectFoldMode = document.getElementById("select-fold-mode");
  const selectFinishMode = document.getElementById("select-finish-mode");
  const btnPickPaper = document.getElementById("btn-pick-paper");
  const paperCustomName = document.getElementById("paper-custom-name");
  const selectPageSizePreset = document.getElementById("select-page-size-preset");
  const inputPageWidthCm = document.getElementById("input-page-width-cm");
  const inputPageHeightCm = document.getElementById("input-page-height-cm");
  const btnPageOrientation = document.getElementById("btn-page-orientation");
  const pageFitModeBlock = document.getElementById("page-fit-mode-block");
  const selectPageFitMode = document.getElementById("select-page-fit-mode");
  const pageSizeInfo = document.getElementById("page-size-info");
  const selectExportQuality = document.getElementById("select-export-quality");
  const chkBookletMode = document.getElementById("chk-booklet-mode");
  const bookletOptionsBlock = document.getElementById("booklet-options-block");
  const selectBookletDirection = document.getElementById("select-booklet-direction");
  const selectBookletSheet = document.getElementById("select-booklet-sheet");
  const selectBookletBlank = document.getElementById("select-booklet-blank");
  const chkBookletFoldGuide = document.getElementById("chk-booklet-fold-guide");
  const scanScopeControl = document.getElementById("scan-scope-control");
  const selectScanScope = document.getElementById("select-scan-scope");
  const sliderScale = document.getElementById("slider-scale");
  const valScale = document.getElementById("val-scale");
  const sliderSpacing = document.getElementById("slider-spacing");
  const valSpacing = document.getElementById("val-spacing");
  const chkLatex = document.getElementById("chk-latex");
  const chkRitmo = document.getElementById("chk-ritmo");
  const microVariationControl = document.getElementById("micro-variation-control");
  const sliderMicroVariation = document.getElementById("slider-micro-variation");
  const valMicroVariation = document.getElementById("val-micro-variation");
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
  const settingsUpdateProgressWrap = document.getElementById("settings-update-progress-wrap");
  const settingsUpdateProgressBar = document.getElementById("settings-update-progress-bar");
  const settingsUpdateProgressText = document.getElementById("settings-update-progress-text");
  const btnDownloadUpdate = document.getElementById("btn-download-update");
  const btnApplyUpdate = document.getElementById("btn-apply-update");
  const btnCancelUpdateDownload = document.getElementById("btn-cancel-update-download");
  const btnOpenReleasePage = document.getElementById("btn-open-release-page");
  const btnCheckUpdates = document.getElementById("btn-check-updates");

  const navButtons = Array.from(document.querySelectorAll(".nav-item[data-nav]"));
  const views = {
    write: document.getElementById("view-write"),
    profiles: document.getElementById("view-profiles"),
    sheets: document.getElementById("view-sheets"),
    settings: document.getElementById("view-settings"),
  };

  const writeGrid = document.getElementById("write-grid");
  const writeEditorPanel = document.getElementById("write-editor-panel");
  const writeControlsPanel = document.getElementById("write-controls-panel");
  const writePreviewPanel = document.getElementById("write-preview-panel");
  const splitterEditorInspector = document.getElementById(
    "splitter-editor-inspector"
  );
  const splitterInspectorPreview = document.getElementById(
    "splitter-inspector-preview"
  );
  const btnToggleInspector = document.getElementById("btn-toggle-inspector");
  const previewPanHintEl = document.getElementById("preview-pan-hint");
  const btnLatexPopover = document.getElementById("btn-latex-popover");
  const latexTrayPopover = document.getElementById("latex-tray-popover");
  const btnModeContinuous = document.getElementById("btn-mode-continuous");
  const btnModePdfRegions = document.getElementById("btn-mode-pdf-regions");
  const editorSurfaceEl = document.getElementById("editor-surface");
  const editorFooterEl = writeEditorPanel?.querySelector(".editor-footer");
  const regionsEditorPane = document.getElementById("regions-editor-pane");
  const btnToggleRegionsOverlay = document.getElementById("btn-toggle-regions-overlay");
  const btnRegionsCompareOriginal = document.getElementById("btn-regions-compare-original");
  const previewStageEl = document.getElementById("preview-stage");
  const regionsOverlayEl = document.getElementById("regions-overlay");

  const btnInsertFigure = document.getElementById("btn-insert-figure");
  const figuresStrip = document.getElementById("figures-strip");
  const figuresList = document.getElementById("figures-list");

  const dropOverlay = document.getElementById("drop-overlay");
  const dropOverlayHint = document.getElementById("drop-overlay-hint");
  const dndSplitZones = document.getElementById("dnd-split-zones");
  const dndZoneFigure = document.getElementById("dnd-zone-figure");
  const dndZonePaper = document.getElementById("dnd-zone-paper");
  const dndZoneFigureTitle = document.getElementById("dnd-zone-figure-title");
  const dndZoneFigureDesc = document.getElementById("dnd-zone-figure-desc");
  const dndZonePaperTitle = document.getElementById("dnd-zone-paper-title");
  const dndZonePaperDesc = document.getElementById("dnd-zone-paper-desc");

  function setDirtyState(nextDirty) {
    const val = Boolean(nextDirty);
    const changed = state.dirty !== val;
    state.dirty = val;
    updateProjectBadge();
    if (changed && typeof api.set_dirty_state === "function") {
      api.set_dirty_state(val).catch(() => {});
    }
  }

  let sessionPrefsTimer = null;
  function schedulePersistSessionPrefs() {
    if (!hasBooted || typeof api.set_session_preferences !== "function") return;
    clearTimeout(sessionPrefsTimer);
    sessionPrefsTimer = setTimeout(() => {
      sessionPrefsTimer = null;
      api
        .set_session_preferences({
          last_profile_id: getActiveProfileId() || null,
          last_write_mode: state.writeMode,
          last_paper_preset: selectPaperPreset.value,
          last_escala: Number.parseFloat(sliderScale.value),
          last_espacamento: Number.parseFloat(sliderSpacing.value),
          last_export_quality: state.exportQuality,
          last_pen_instrument: state.penInstrument,
          last_fold_mode: state.foldMode,
          last_finish_mode: state.finishMode,
        })
        .catch(() => {});
    }, 150);
  }

  let recentProjectsOpen = false;
  let missingPopoverOpen = false;
  let progressActive = false;
  let progressCancelling = false;
  let progressPollTimer = null;
  let progressShowTimer = null;
  let progressPollInFlight = false;
  let progressActiveKind = "";
  let stopProgressFocusTrap = null;

  function getProgressTitleForKind(kind) {
    const key = `progress.title.${kind}`;
    const translated = t(key);
    return translated !== key ? translated : t("progress.title");
  }

  function formatProgressCounter(snap) {
    if (!snap) return t("progress.preparing");
    if (snap.cancelled) return t("progress.cancelling");
    const cur = Math.max(0, Number(snap.current) || 0);
    const tot = Math.max(0, Number(snap.total) || 0);
    const stage = String(snap.stage || "");
    if (tot > 0 && cur > 0) {
      if (snap.kind === "import_scan" || stage === "extracting") {
        return t("progress.sheetOf", { current: cur, total: tot });
      }
      if (snap.kind === "export_sprites") {
        return t("progress.regionOf", { current: cur, total: tot });
      }
      return t("progress.pageOf", { current: cur, total: tot });
    }
    if (cur > 0) {
      return t("progress.pageCurrent", { current: cur });
    }
    return t("progress.preparing");
  }

  function applyProgressSnapshot(snap) {
    if (!operationProgressBarEl || !operationProgressTextEl) return;
    const cur = Math.max(0, Number(snap?.current) || 0);
    const tot = Math.max(0, Number(snap?.total) || 0);
    if (tot > 0 && cur > 0 && !snap?.cancelled) {
      const pct = Math.min(100, Math.max(0, Math.round((cur / tot) * 100)));
      operationProgressBarEl.classList.remove("is-indeterminate");
      operationProgressBarEl.style.width = `${pct}%`;
      operationProgressBarEl.setAttribute("aria-valuenow", String(pct));
    } else {
      operationProgressBarEl.classList.add("is-indeterminate");
      operationProgressBarEl.style.width = "40%";
      operationProgressBarEl.setAttribute("aria-valuenow", "0");
    }
    operationProgressTextEl.textContent = formatProgressCounter(snap);
  }

  function showProgressModal(kind) {
    if (!operationProgressModalEl) return;
    if (operationProgressTitleEl) {
      operationProgressTitleEl.textContent = getProgressTitleForKind(kind);
    }
    if (btnCancelOperation) {
      btnCancelOperation.disabled = false;
      btnCancelOperation.textContent = t("progress.cancelBtn");
    }
    operationProgressModalEl.hidden = false;
    operationProgressModalEl.classList.remove("is-hidden");
    stopProgressFocusTrap = trapModalFocus(operationProgressModalEl, {
      onEscape: () => {
        if (progressActive && !progressCancelling && !btnCancelOperation?.disabled) {
          btnCancelOperation?.click();
        } else if (!progressActive) {
          hideProgressModal();
        }
      },
    });
  }

  function hideProgressModal() {
    if (!operationProgressModalEl) return;
    operationProgressModalEl.hidden = true;
    operationProgressModalEl.classList.add("is-hidden");
    stopProgressFocusTrap?.();
    stopProgressFocusTrap = null;
    if (btnCancelOperation) {
      btnCancelOperation.disabled = false;
      btnCancelOperation.textContent = t("progress.cancelBtn");
    }
  }

  async function runWithProgress(kind, asyncFn) {
    const canPoll = typeof api.get_operation_progress === "function";
    if (!canPoll) {
      return asyncFn();
    }
    progressActive = true;
    progressCancelling = false;
    progressActiveKind = String(kind || "");
    progressPollInFlight = false;
    let finished = false;
    applyProgressSnapshot({ active: true, kind: progressActiveKind, current: 0, total: 0, stage: "preparing" });

    progressShowTimer = setTimeout(() => {
      progressShowTimer = null;
      if (!finished) {
        showProgressModal(progressActiveKind);
      }
    }, 120);

    progressPollTimer = setInterval(async () => {
      if (finished || progressPollInFlight) return;
      progressPollInFlight = true;
      try {
        const snap = await api.get_operation_progress();
        if (!finished && snap && snap.active) {
          applyProgressSnapshot(snap);
        }
      } catch {
        // Ignore transient polling failures
      } finally {
        progressPollInFlight = false;
      }
    }, 150);

    try {
      return await asyncFn();
    } finally {
      finished = true;
      progressActive = false;
      progressCancelling = false;
      progressActiveKind = "";
      if (progressShowTimer !== null) {
        clearTimeout(progressShowTimer);
        progressShowTimer = null;
      }
      if (progressPollTimer !== null) {
        clearInterval(progressPollTimer);
        progressPollTimer = null;
      }
      hideProgressModal();
    }
  }

  btnCancelOperation?.addEventListener("click", async () => {
    if (!progressActive || progressCancelling) return;
    progressCancelling = true;
    btnCancelOperation.disabled = true;
    btnCancelOperation.textContent = t("progress.cancelling");
    if (operationProgressTextEl) {
      operationProgressTextEl.textContent = t("progress.cancelling");
    }
    try {
      if (typeof api.cancel_active_operation === "function") {
        await api.cancel_active_operation();
      }
    } catch {
      // Keep UI safe
    }
  });

  function setMissingPopoverOpen(open, { restoreFocus = false } = {}) {
    const next = Boolean(open && state.lastMissingChars.length > 0);
    missingPopoverOpen = next;
    if (missingCharsPopoverEl) {
      missingCharsPopoverEl.hidden = !next;
      missingCharsPopoverEl.classList.toggle("is-hidden", !next);
    }
    if (previewMissingBadgeEl) {
      previewMissingBadgeEl.setAttribute("aria-expanded", String(next));
      if (!next && restoreFocus) {
        previewMissingBadgeEl.focus();
      }
    }
    if (next) {
      renderMissingCharsChips();
    }
  }

  function renderMissingCharsChips() {
    if (!missingCharsListEl) return;
    missingCharsListEl.replaceChildren();
    for (const ch of state.lastMissingChars) {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = "missing-char-chip";
      chip.setAttribute("role", "listitem");
      chip.dataset.char = ch;
      const code = ch.codePointAt(0);
      chip.title = `U+${code.toString(16).toUpperCase().padStart(4, "0")}`;
      chip.textContent = ch;
      chip.addEventListener("click", () => {
        openMissingCharInDigitalPad(ch);
      });
      missingCharsListEl.appendChild(chip);
    }
  }

  function updateMissingChars(rawList) {
    const unique = [];
    const seen = new Set();
    for (const ch of Array.isArray(rawList) ? rawList : []) {
      const s = String(ch || "");
      if (s && !seen.has(s)) {
        seen.add(s);
        unique.push(s);
      }
    }
    unique.sort();
    state.lastMissingChars = unique;
    if (previewMissingBadgeEl) {
      if (unique.length > 0) {
        const sample = unique.slice(0, 8).join(" ");
        const suffix = unique.length > 8 ? "…" : "";
        previewMissingBadgeEl.textContent = t("preview.missingChars", {
          count: unique.length,
          chars: `${sample}${suffix}`,
        });
        previewMissingBadgeEl.title = `${t("missingChars.badgeHintTitle")} (${unique.join(" ")})`;
        previewMissingBadgeEl.classList.remove("is-hidden");
      } else {
        previewMissingBadgeEl.classList.add("is-hidden");
        setMissingPopoverOpen(false);
      }
    }
    if (missingPopoverOpen) {
      renderMissingCharsChips();
    }
  }

  function openMissingCharInDigitalPad(ch, overrideProfilePath = null) {
    if (!ch) return;
    setMissingPopoverOpen(false);
    const targetPath = overrideProfilePath || state.activeProfile;
    const profObj = state.profiles.find((p) => p.caminho === targetPath) || null;
    if (!profObj || profObj.readonly) {
      showToast(t("missingChars.demoReadonlyToast"), "warning", {
        durationMs: 7000,
        actionLabel: t("profiles.demoCreateCta"),
        onAction: () => {
          switchView("profiles");
          inspector.openNewProfileModal(async (created) => {
            if (created?.caminho) {
              selectActiveProfile(created.caminho, true, { markProjectDirty: false });
              digitalCapture.openForChar({
                profilePath: created.caminho,
                char: ch,
                readonly: false,
              });
            }
          });
        },
      });
      return;
    }
    digitalCapture.openForChar({
      profilePath: profObj.caminho,
      char: ch,
      readonly: false,
    });
  }

  function notifyExportMissingChars(res) {
    const missing = Array.isArray(res?.ausentes) ? res.ausentes : [];
    if (missing.length === 0) return;
    updateMissingChars(missing);
    const sample = missing.slice(0, 8).join(" ");
    const suffix = missing.length > 8 ? ` (+${missing.length - 8})` : "";
    showToast(
      t("missingChars.exportWarningToast", {
        count: missing.length,
        chars: `${sample}${suffix}`,
      }),
      "warning",
      {
        durationMs: 7000,
        actionLabel: t("missingChars.drawMissingAction"),
        onAction: () => {
          if (state.activeView === "write" && state.lastMissingChars.length > 0 && previewMissingBadgeEl && !previewMissingBadgeEl.classList.contains("is-hidden")) {
            setMissingPopoverOpen(true);
          } else {
            openMissingCharInDigitalPad(missing[0]);
          }
        },
      }
    );
  }

  previewMissingBadgeEl?.addEventListener("click", () => {
    setMissingPopoverOpen(!missingPopoverOpen);
  });
  btnCloseMissingPopover?.addEventListener("click", () => {
    setMissingPopoverOpen(false, { restoreFocus: true });
  });

  function abbreviateFolderPath(filePath) {
    const clean = String(filePath || "");
    const sepIdx = Math.max(clean.lastIndexOf("\\"), clean.lastIndexOf("/"));
    if (sepIdx <= 0) return "";
    const dir = clean.slice(0, sepIdx);
    const parts = dir.split(/[\\/]/).filter(Boolean);
    if (parts.length <= 3) return dir;
    const sep = clean.includes("\\") ? "\\" : "/";
    return `${parts[0]}${sep}...${sep}${parts.slice(-2).join(sep)}`;
  }

  function renderRecentProjectsList() {
    if (!recentProjectsList || !recentProjectsEmpty) return;
    recentProjectsList.replaceChildren();
    const items = Array.isArray(state.recentProjects) ? state.recentProjects : [];
    recentProjectsEmpty.classList.toggle("is-hidden", items.length > 0);
    if (btnClearRecentProjects) {
      btnClearRecentProjects.disabled = items.length === 0;
    }
    for (const item of items.slice(0, 5)) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "recent-project-item";
      btn.setAttribute("role", "listitem");
      btn.title = item.path || "";

      const nameEl = document.createElement("span");
      nameEl.className = "recent-project-name";
      nameEl.textContent = item.name || String(item.path || "").split(/[\\/]/).pop();

      const dirEl = document.createElement("span");
      dirEl.className = "recent-project-dir";
      dirEl.textContent = abbreviateFolderPath(item.path || "");

      btn.append(nameEl, dirEl);
      btn.addEventListener("click", () => {
        setRecentProjectsOpen(false);
        openRecentProjectFromPath(item.path);
      });
      recentProjectsList.appendChild(btn);
    }
  }

  function setRecentProjectsOpen(open, { restoreFocus = false } = {}) {
    const next = Boolean(open);
    if (
      recentProjectsOpen === next &&
      (!recentProjectsPopover ||
        recentProjectsPopover.classList.contains("is-hidden") === !next)
    ) {
      return;
    }
    if (next && quickPrefsOpen) {
      setQuickPrefsOpen(false);
    }
    recentProjectsOpen = next;
    recentProjectsPopover?.classList.toggle("is-hidden", !next);
    if (btnRecentProjects) {
      btnRecentProjects.setAttribute("aria-expanded", String(next));
      btnRecentProjects.classList.toggle("is-active", next);
      if (!next && restoreFocus) {
        btnRecentProjects.focus();
      }
    }
    if (next) {
      renderRecentProjectsList();
    }
  }

  function renderContinuousPresetOptions(selectedKey = "") {
    if (!selectContinuousPreset) return;
    const prevVal = selectedKey || selectContinuousPreset.value;
    selectContinuousPreset.replaceChildren();
    const emptyOpt = document.createElement("option");
    emptyOpt.value = "";
    emptyOpt.textContent = t("presets.placeholder");
    selectContinuousPreset.appendChild(emptyOpt);

    const items = Array.isArray(state.continuousPresets)
      ? state.continuousPresets
      : [];
    for (const preset of items) {
      const opt = document.createElement("option");
      opt.value = preset.name;
      opt.textContent = preset.name;
      selectContinuousPreset.appendChild(opt);
    }
    if (prevVal && items.some((p) => p.name === prevVal)) {
      selectContinuousPreset.value = prevVal;
    } else {
      selectContinuousPreset.value = "";
    }
    if (btnDeleteContinuousPreset) {
      btnDeleteContinuousPreset.disabled = !selectContinuousPreset.value;
    }
  }

  function applyContinuousPreset(preset) {
    if (!preset) return;
    if (
      preset.papel_preset &&
      state.paperPresets.some((p) => p.label === preset.papel_preset)
    ) {
      selectPaperPreset.value = preset.papel_preset;
    } else if (
      preset.paper_style &&
      state.paperPresets.some((p) => p.label === preset.paper_style)
    ) {
      selectPaperPreset.value = preset.paper_style;
    }
    if (preset.pen_instrument) {
      state.penInstrument = preset.pen_instrument;
    }
    if (preset.fold_mode) {
      state.foldMode = preset.fold_mode;
    }
    if (preset.finish_mode) {
      state.finishMode = preset.finish_mode;
    }
    if (preset.cor_padrao) {
      const oldColor = String(editor.getDefaultColor() || "#141414").toLowerCase();
      const nextColor = String(preset.cor_padrao);
      const updatedSegments = editor.getSegments().map((seg) => {
        const text = Array.isArray(seg) ? seg[0] : seg?.text;
        const col = String((Array.isArray(seg) ? seg[1] : seg?.color) || oldColor);
        return [text, col.toLowerCase() === oldColor ? nextColor : col];
      });
      editor.setState({ segments: updatedSegments, defaultColor: nextColor });
    }
    if (Number.isFinite(Number(preset.escala))) {
      const sc = Math.min(1.1, Math.max(0.35, Number(preset.escala)));
      sliderScale.value = sc.toFixed(2);
      valScale.textContent = sc.toFixed(2);
    }
    if (Number.isFinite(Number(preset.espacamento))) {
      const sp = Math.min(1.3, Math.max(0.6, Number(preset.espacamento)));
      sliderSpacing.value = sp.toFixed(2);
      valSpacing.textContent = sp.toFixed(2);
    }
    if (typeof preset.ritmo_humano === "boolean") {
      chkRitmo.checked = preset.ritmo_humano;
    }
    if (
      preset.variacao_intensidade !== undefined &&
      preset.variacao_intensidade !== null
    ) {
      setMicroVariationValue(preset.variacao_intensidade);
    } else {
      syncMicroVariationUI();
    }
    if (preset.page_size) {
      applyNamedPageSizePreset(preset.page_size);
    }
    if (preset.export_quality) {
      state.exportQuality = preset.export_quality;
    }
    syncPhysicalArsenalUI();
    syncPageSizeUI();
    markDirty();
    schedulePersistSessionPrefs();
    scheduleAutoPreview("control");
    showToast(t("presets.appliedToast", { name: preset.name }), "success");
  }

  function updateProjectBadge() {
    const fileName = state.currentProjectPath
      ? state.currentProjectPath.split(/[\\/]/).pop()
      : state.currentProjectDisplayName || t("topbar.noProject");
    projectNameText.textContent = state.dirty ? `${fileName} *` : fileName;
    projectBadge.title =
      state.currentProjectPath || state.currentProjectDisplayName || "";
    projectBadge.classList.toggle("is-dirty", state.dirty);
  }

  function markDirty() {
    editRevision += 1;
    if (!state.dirty) {
      setDirtyState(true);
    }
  }

  function syncAutosaveCleanRevision() {
    lastAutosavedRevision = editRevision;
  }

  function clearAutosaveDraftSilent() {
    if (typeof api.clear_autosave_draft === "function") {
      api.clear_autosave_draft().catch(() => {});
    }
  }

  async function runAutosaveDraft() {
    if (
      !hasBooted ||
      typeof api.save_autosave_draft !== "function" ||
      !state.dirty ||
      editRevision === lastAutosavedRevision ||
      isAutosaving ||
      isSavingProject ||
      progressActive ||
      Boolean(btnExportPdf?.disabled)
    ) {
      return;
    }
    const targetRevision = editRevision;
    isAutosaving = true;
    try {
      const sourcePath = state.currentProjectPath || null;
      const sourceName = sourcePath
        ? String(sourcePath).split(/[\\/]/).pop()
        : state.currentProjectDisplayName || null;
      const res = await api.save_autosave_draft({
        state: buildProjectState(),
        source_project_path: sourcePath,
        source_project_name: sourceName,
      });
      if (res?.ok && res.saved) {
        lastAutosavedRevision = targetRevision;
      }
    } catch {
      // Silent autosave: never interrupt typing with modal or toast
    } finally {
      isAutosaving = false;
    }
  }

  function formatAutosaveTimestamp(isoStr) {
    if (!isoStr) return "";
    const parsed = new Date(isoStr);
    if (Number.isNaN(parsed.getTime())) {
      return String(isoStr);
    }
    try {
      return parsed.toLocaleString(getLanguage(), {
        dateStyle: "short",
        timeStyle: "short",
      });
    } catch {
      return String(isoStr);
    }
  }

  async function checkAndOfferAutosaveRecovery() {
    if (typeof api.get_autosave_draft_info !== "function") return false;
    let info;
    try {
      info = await api.get_autosave_draft_info();
    } catch {
      return false;
    }
    if (!info?.ok || !info.has_draft) return false;

    const meta = info.meta || {};
    const projectLabel =
      meta.source_project_name ||
      (meta.source_project_path
        ? String(meta.source_project_path).split(/[\\/]/).pop()
        : null) ||
      t("topbar.noProject");
    const timeLabel = formatAutosaveTimestamp(meta.saved_at);
    const charCount = Math.max(0, Number(meta.char_count) || 0);
    const regionCount = Math.max(0, Number(meta.region_count) || 0);
    const message =
      meta.mode === "pdf_regions"
        ? t("autosave.recoveryMessageRegions", {
            project: projectLabel,
            time: timeLabel,
            regions: regionCount,
            chars: charCount,
          })
        : t("autosave.recoveryMessageContinuous", {
            project: projectLabel,
            time: timeLabel,
            chars: charCount,
          });

    const shouldRestore = await confirmAction(
      t("autosave.recoveryTitle"),
      message,
      {
        confirmLabel: t("autosave.restoreBtn"),
        cancelLabel: t("autosave.discardBtn"),
      }
    );

    if (shouldRestore) {
      if (typeof api.restore_autosave_draft !== "function") return false;
      try {
        const restored = await api.restore_autosave_draft();
        if (!restored?.ok || !restored.state) {
          showToast(
            formatBackendError(restored, "autosave.restoreErrorToast"),
            "error"
          );
          return false;
        }
        await applyLoadedProject(
          restored.state,
          restored.source_project_path || null,
          restored.source_project_path
            ? null
            : restored.source_project_name || null,
          restored.figures_meta || null,
          restored.pdf_document_info || null
        );
        editRevision += 1;
        lastAutosavedRevision = editRevision;
        setDirtyState(true);
        showToast(t("autosave.restoredToast"), "success");
        return true;
      } catch (err) {
        showToast(err?.message || t("autosave.restoreErrorToast"), "error");
        return false;
      }
    }

    try {
      if (typeof api.clear_autosave_draft === "function") {
        await api.clear_autosave_draft();
      }
    } catch {
      // Ignore cleanup errors on discard
    }
    showToast(t("autosave.discardedToast"), "info");
    return false;
  }

  function formatCm(mm) {
    return (Number(mm) / 10).toFixed(1);
  }

  function updatePageSizeInfo() {
    if (!pageSizeInfo) return;
    const isRegions = state.writeMode === "pdf_regions";
    const isOriginal = state.pageSizePreset === "original";
    if (isRegions && isOriginal && state.lastPdfPageMetrics) {
      const wStr = formatCm(state.lastPdfPageMetrics.width_mm);
      const hStr = formatCm(state.lastPdfPageMetrics.height_mm);
      if (state.lastPdfPageMetrics.has_mixed_sizes) {
        pageSizeInfo.textContent = t("pageSize.mixedSizesWarn", {
          w: wStr,
          h: hStr,
        });
        pageSizeInfo.classList.add("is-warning");
      } else {
        pageSizeInfo.textContent = t("pageSize.infoDims", { w: wStr, h: hStr });
        pageSizeInfo.classList.remove("is-warning");
      }
      pageSizeInfo.classList.remove("is-hidden");
      return;
    }
    if (!isOriginal) {
      pageSizeInfo.textContent = t("pageSize.infoDims", {
        w: formatCm(state.pageWidthMm),
        h: formatCm(state.pageHeightMm),
      });
      pageSizeInfo.classList.remove("is-warning");
      pageSizeInfo.classList.remove("is-hidden");
      return;
    }
    pageSizeInfo.textContent = "";
    pageSizeInfo.classList.remove("is-warning");
    pageSizeInfo.classList.add("is-hidden");
  }

  function syncPageSizeUI({ forceSyncInputs = true } = {}) {
    const isOriginal = state.pageSizePreset === "original";
    if (selectPageSizePreset) {
      selectPageSizePreset.value = state.pageSizePreset;
    }
    if (inputPageWidthCm) {
      inputPageWidthCm.disabled = isOriginal;
      if (forceSyncInputs || document.activeElement !== inputPageWidthCm) {
        inputPageWidthCm.value = formatCm(state.pageWidthMm);
      }
    }
    if (inputPageHeightCm) {
      inputPageHeightCm.disabled = isOriginal;
      if (forceSyncInputs || document.activeElement !== inputPageHeightCm) {
        inputPageHeightCm.value = formatCm(state.pageHeightMm);
      }
    }
    if (btnPageOrientation) {
      btnPageOrientation.textContent =
        state.pageOrientation === "landscape"
          ? t("pageSize.landscapeShort")
          : t("pageSize.portraitShort");
      btnPageOrientation.title = t("pageSize.orientationToggleTitle");
    }
    if (selectPageFitMode) {
      selectPageFitMode.value = state.pageFitMode;
    }
    if (pageFitModeBlock) {
      const showFit =
        !isOriginal &&
        (state.writeMode === "pdf_regions" ||
          selectPaperPreset.value === "Folha personalizada (PDF/Img)");
      pageFitModeBlock.classList.toggle("is-hidden", !showFit);
    }
    updatePageSizeInfo();
    syncExportQualityUI();
  }

  function syncPhysicalArsenalUI() {
    if (selectPenInstrument) {
      selectPenInstrument.value = state.penInstrument;
    }
    if (selectFoldMode) {
      selectFoldMode.value = state.foldMode;
    }
    if (selectFinishMode) {
      selectFinishMode.value = state.finishMode;
    }
    writePreviewPanel?.classList.toggle(
      "is-desk-photo",
      state.finishMode === "desk_photo"
    );
    syncExportQualityUI();
  }

  function syncExportQualityUI() {
    if (selectExportQuality) {
      selectExportQuality.value = state.exportQuality;
    }
    if (selectScanScope) {
      selectScanScope.value = state.scanEffectScope;
    }
    if (scanScopeControl) {
      const showScope =
        state.writeMode === "pdf_regions" && state.finishMode !== "clean";
      scanScopeControl.classList.toggle("is-hidden", !showScope);
    }
    syncBookletUI();
  }

  function syncBookletUI() {
    if (chkBookletMode) {
      chkBookletMode.checked = Boolean(state.bookletMode);
    }
    if (bookletOptionsBlock) {
      bookletOptionsBlock.classList.toggle("is-hidden", !state.bookletMode);
    }
    if (selectBookletDirection) {
      selectBookletDirection.value = state.bookletDirection;
    }
    if (selectBookletSheet) {
      selectBookletSheet.value = state.bookletSheet;
    }
    if (selectBookletBlank) {
      selectBookletBlank.value = state.bookletBlankPosition;
    }
    if (chkBookletFoldGuide) {
      chkBookletFoldGuide.checked = Boolean(state.bookletFoldGuide);
    }
  }

  function applyNamedPageSizePreset(presetId) {
    const found = state.pageSizePresets.find((p) => p.id === presetId);
    state.pageSizePreset = presetId;
    if (found && found.width_mm && found.height_mm) {
      let w = Number(found.width_mm);
      let h = Number(found.height_mm);
      if (state.pageOrientation === "landscape" && w < h) {
        const tmp = w;
        w = h;
        h = tmp;
      } else if (state.pageOrientation === "portrait" && w > h) {
        const tmp = w;
        w = h;
        h = tmp;
      }
      state.pageWidthMm = w;
      state.pageHeightMm = h;
    }
    syncPageSizeUI();
  }

  function populatePaperPresets() {
    const prev = selectPaperPreset.value;
    selectPaperPreset.replaceChildren();
    for (const preset of state.paperPresets) {
      const opt = document.createElement("option");
      opt.value = preset.label;
      opt.setAttribute("data-i18n", `paper.${preset.label}`);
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
    const valid = ["pt", "en", "es", "ru", "fr"].includes(lang) ? lang : "pt";
    state.contentLanguage = valid;
    if (explicit) {
      state.contentLanguageExplicit = true;
    }
    if (editorCleanLangSelect) {
      editorCleanLangSelect.value = valid;
    }
  }

  const updates = createUpdatesController({
    state,
    elements: {
      btnUpdateAvailable,
      updateAvailableLabel,
      settingsAppVersion,
      settingsUpdateStatus,
      progressWrap: settingsUpdateProgressWrap,
      progressBar: settingsUpdateProgressBar,
      progressText: settingsUpdateProgressText,
      btnDownloadUpdate,
      btnApplyUpdate,
      btnCancelDownload: btnCancelUpdateDownload,
      btnOpenReleasePage,
      btnCheckUpdates,
    },
    api,
    t,
    showToast,
    confirmAction: confirmDangerAction,
    onOpenSettings: () => switchView("settings"),
  });

  function updateVersionUI() {
    updates.refreshUI();
  }

  let sidebarCollapsed = readSidebarCollapsed();
  let inspectorCollapsed = readInspectorCollapsed();
  let workspaceWidths = readWorkspaceSplitWidths();
  let quickPrefsOpen = false;
  let sidebarResizeTimer = null;
  let shortcutsReturnFocusEl = null;
  let templatesReturnFocusEl = null;
  let stopShortcutsFocusTrap = null;
  let stopTemplatesFocusTrap = null;
  let templatesRequestId = 0;
  const accordionStates = readAccordionStates();

  function openShortcutsModal(triggerEl = null) {
    if (!shortcutsModalEl || isShortcutsModalOpen()) return;
    if (quickPrefsOpen) {
      setQuickPrefsOpen(false);
    }
    if (recentProjectsOpen) {
      setRecentProjectsOpen(false);
    }
    if (missingPopoverOpen) {
      setMissingPopoverOpen(false);
    }
    editor.closeLatexPopover();
    const candidate = triggerEl || document.activeElement;
    shortcutsReturnFocusEl =
      candidate && typeof candidate.focus === "function" ? candidate : null;
    shortcutsModalEl.hidden = false;
    shortcutsModalEl.classList.remove("is-hidden");
    stopShortcutsFocusTrap = trapModalFocus(shortcutsModalEl, {
      onEscape: () => closeShortcutsModal({ restoreFocus: true }),
    });
    btnShortcutsHelp?.setAttribute("aria-expanded", "true");
    btnShortcutsHelp?.classList.add("is-active");
    if (btnCloseShortcutsModal) {
      btnCloseShortcutsModal.focus();
    }
  }

  function closeShortcutsModal({ restoreFocus = true } = {}) {
    if (!shortcutsModalEl || !isShortcutsModalOpen()) return;
    shortcutsModalEl.hidden = true;
    shortcutsModalEl.classList.add("is-hidden");
    stopShortcutsFocusTrap?.({ restoreFocus });
    stopShortcutsFocusTrap = null;
    btnShortcutsHelp?.setAttribute("aria-expanded", "false");
    btnShortcutsHelp?.classList.remove("is-active");
    const target = shortcutsReturnFocusEl || btnShortcutsHelp;
    shortcutsReturnFocusEl = null;
    if (restoreFocus && target && typeof target.focus === "function") {
      target.focus();
    }
  }

  function setTemplatesStatusMessage(message) {
    if (!templatesGridEl) return;
    templatesGridEl.replaceChildren();
    const note = document.createElement("div");
    note.className = "status-box";
    note.textContent = message;
    templatesGridEl.appendChild(note);
  }

  async function applyTemplateById(templateId) {
    if (!templateId || typeof api.get_template !== "function") return;
    if (state.dirty && !(await confirmDiscardUnsavedChanges())) {
      return;
    }
    try {
      const res = await api.get_template(templateId, getLanguage());
      if (!res?.ok || !res.state) {
        showToast(formatBackendError(res, "templates.loadError"), "error");
        return;
      }
      isDemoBootTextActive = false;
      closeTemplatesModal({ restoreFocus: false });
      const title = res.template?.title || templateId;
      await applyLoadedProject(res.state, null, title, [], null);
      syncAutosaveCleanRevision();
      clearAutosaveDraftSilent();
      switchView("write");
      showToast(t("templates.appliedToast", { name: title }), "success");
    } catch (err) {
      showToast(err?.message || t("templates.loadError"), "error");
    }
  }

  function renderTemplateCards(templates) {
    if (!templatesGridEl) return;
    templatesGridEl.replaceChildren();
    const items = Array.isArray(templates) ? templates : [];
    for (const tpl of items) {
      const card = document.createElement("button");
      card.type = "button";
      card.className = "template-card";
      card.setAttribute("role", "listitem");
      card.dataset.templateId = tpl.id;

      const topRow = document.createElement("div");
      topRow.className = "template-card-top";
      const cat = document.createElement("span");
      cat.className = "template-card-category";
      cat.textContent = tpl.category || "";
      const cta = document.createElement("span");
      cta.className = "template-card-cta";
      cta.textContent = t("templates.applyCta");
      topRow.append(cat, cta);

      const title = document.createElement("span");
      title.className = "template-card-title";
      title.textContent = tpl.title || tpl.id;

      const desc = document.createElement("span");
      desc.className = "template-card-desc";
      desc.textContent = tpl.description || "";

      const badgesRow = document.createElement("div");
      badgesRow.className = "template-card-badges";
      for (const badgeText of Array.isArray(tpl.badges) ? tpl.badges : []) {
        const badge = document.createElement("span");
        badge.className = "template-badge";
        badge.textContent = badgeText;
        badgesRow.appendChild(badge);
      }

      card.append(topRow, title, desc, badgesRow);
      card.addEventListener("click", () => {
        applyTemplateById(tpl.id);
      });
      templatesGridEl.appendChild(card);
    }
  }

  async function loadTemplatesGallery() {
    if (!templatesGridEl || typeof api.list_templates !== "function") {
      setTemplatesStatusMessage(t("templates.loadError"));
      return;
    }
    const reqId = ++templatesRequestId;
    setTemplatesStatusMessage(t("templates.loading"));
    try {
      const res = await api.list_templates(getLanguage());
      if (reqId !== templatesRequestId) return;
      if (!res?.ok) {
        setTemplatesStatusMessage(formatBackendError(res, "templates.loadError"));
        return;
      }
      renderTemplateCards(res.templates || []);
    } catch (err) {
      if (reqId !== templatesRequestId) return;
      setTemplatesStatusMessage(err?.message || t("templates.loadError"));
    }
  }

  function openTemplatesModal(triggerEl = null) {
    if (!templatesModalEl || isTemplatesModalOpen()) return;
    if (quickPrefsOpen) {
      setQuickPrefsOpen(false);
    }
    if (recentProjectsOpen) {
      setRecentProjectsOpen(false);
    }
    if (missingPopoverOpen) {
      setMissingPopoverOpen(false);
    }
    editor.closeLatexPopover();
    const candidate = triggerEl || document.activeElement;
    templatesReturnFocusEl =
      candidate && typeof candidate.focus === "function" ? candidate : null;
    templatesModalEl.hidden = false;
    templatesModalEl.classList.remove("is-hidden");
    stopTemplatesFocusTrap = trapModalFocus(templatesModalEl, {
      onEscape: () => closeTemplatesModal({ restoreFocus: true }),
    });
    btnOpenTemplates?.setAttribute("aria-expanded", "true");
    btnOpenTemplates?.classList.add("is-active");
    if (btnCloseTemplatesModal) {
      btnCloseTemplatesModal.focus();
    }
    loadTemplatesGallery();
  }

  function closeTemplatesModal({ restoreFocus = true } = {}) {
    if (!templatesModalEl || !isTemplatesModalOpen()) return;
    templatesModalEl.hidden = true;
    templatesModalEl.classList.add("is-hidden");
    stopTemplatesFocusTrap?.({ restoreFocus });
    stopTemplatesFocusTrap = null;
    btnOpenTemplates?.setAttribute("aria-expanded", "false");
    btnOpenTemplates?.classList.remove("is-active");
    const target = templatesReturnFocusEl || btnOpenTemplates;
    templatesReturnFocusEl = null;
    if (restoreFocus && target && typeof target.focus === "function") {
      target.focus();
    }
  }

  function syncInspectorToggleUI() {
    if (writeGrid) {
      writeGrid.classList.toggle("inspector-collapsed", inspectorCollapsed);
    }
    if (!btnToggleInspector) return;
    const titleKey = inspectorCollapsed
      ? "workspace.toggleInspectorShowTitle"
      : "workspace.toggleInspectorHideTitle";
    const titleText = t(titleKey);
    btnToggleInspector.setAttribute("aria-expanded", String(!inspectorCollapsed));
    btnToggleInspector.setAttribute("aria-pressed", String(!inspectorCollapsed));
    btnToggleInspector.classList.toggle("is-active", !inspectorCollapsed);
    btnToggleInspector.setAttribute("data-i18n-title", titleKey);
    btnToggleInspector.setAttribute("data-i18n-aria-label", titleKey);
    btnToggleInspector.title = titleText;
    btnToggleInspector.setAttribute("aria-label", titleText);
  }

  function updatePreviewPanHint() {
    if (!previewPanHintEl) return;
    const key =
      state.writeMode === "pdf_regions"
        ? "preview.panHintRegions"
        : "preview.panHintContinuous";
    previewPanHintEl.setAttribute("data-i18n", key);
    previewPanHintEl.textContent = t(key);
  }

  function syncSidebarUI() {
    if (appShell) {
      appShell.classList.toggle("sidebar-collapsed", sidebarCollapsed);
    }
    if (!btnToggleSidebar) return;
    const labelKey = sidebarCollapsed
      ? "topbar.toggleSidebarExpand"
      : "topbar.toggleSidebarCollapse";
    const labelText = t(labelKey);
    btnToggleSidebar.setAttribute("aria-expanded", String(!sidebarCollapsed));
    btnToggleSidebar.classList.toggle("is-active", sidebarCollapsed);
    btnToggleSidebar.setAttribute("data-i18n-title", labelKey);
    btnToggleSidebar.setAttribute("data-i18n-aria-label", labelKey);
    btnToggleSidebar.title = labelText;
    btnToggleSidebar.setAttribute("aria-label", labelText);
  }

  function setQuickPrefsOpen(open, { restoreFocus = false } = {}) {
    const next = Boolean(open);
    if (quickPrefsOpen === next && (!quickPrefsPopover || quickPrefsPopover.classList.contains("is-hidden") === !next)) {
      return;
    }
    if (next && recentProjectsOpen) {
      setRecentProjectsOpen(false);
    }
    quickPrefsOpen = next;
    quickPrefsPopover?.classList.toggle("is-hidden", !next);
    if (btnQuickPrefs) {
      btnQuickPrefs.setAttribute("aria-expanded", String(next));
      btnQuickPrefs.classList.toggle("is-active", next);
      if (!next && restoreFocus) {
        btnQuickPrefs.focus();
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
    syncSidebarUI();
    syncInspectorToggleUI();
    updatePreviewPanHint();
    editor.refreshLabels();
    preview.refreshLabels();
    updateMissingChars(state.lastMissingChars);
    if (progressActive && operationProgressTitleEl) {
      operationProgressTitleEl.textContent = getProgressTitleForKind(progressActiveKind);
    }
    if (btnCancelOperation) {
      btnCancelOperation.textContent = progressCancelling
        ? t("progress.cancelling")
        : t("progress.cancelBtn");
    }
    syncProfileSelectors();
    inspector.refreshLabels();
    sheets.refreshLabels();
    digitalCapture.refreshLabels();
    updateVersionUI();
    updateDropOverlayHint();
    renderRecentProjectsList();
    renderContinuousPresetOptions();
    renderFiguresStrip();
    pdfRegions.refreshLabels();
    syncPageSizeUI();
    if (isTemplatesModalOpen()) {
      loadTemplatesGallery();
    }
    if (
      hasBooted &&
      isDemoBootTextActive &&
      !state.dirty &&
      state.writeMode === "continuous"
    ) {
      applyDemoBootText({ render: true });
    }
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
    onRefresh: () => {
      if (state.writeMode === "pdf_regions") {
        pdfRegions.renderCurrentPagePreview({ forceFit: false });
      } else {
        runPreview();
      }
    },
    shouldIgnorePan: (e) => pdfRegions.shouldIgnorePan(e),
    isRegionsMode: () => state.writeMode === "pdf_regions",
    isAnyModalOpen,
  });

  function attachContinuousPreviewNav() {
    preview.setExternalNavHandler((pageIdx) => {
      if (state.writeMode !== "continuous") return;
      requestContinuousPage(pageIdx, { forceFit: true, resetCache: false });
    });
  }

  attachContinuousPreviewNav();

  const pdfRegions = createPdfRegionsEditor({
    elements: {
      loadDocBtn: document.getElementById("btn-load-pdf-doc"),
      appendPagesBtn: document.getElementById("btn-append-pdf-pages"),
      undoBtn: document.getElementById("btn-regions-undo"),
      redoBtn: document.getElementById("btn-regions-redo"),
      detectAcroformBtn: document.getElementById("btn-detect-acroform"),
      replicateBtn: document.getElementById("btn-replicate-regions"),
      compareOriginalBtn: btnRegionsCompareOriginal,
      previewStageEl,
      replicateModalEl: document.getElementById("replicate-regions-modal"),
      replicateCloseBtn: document.getElementById("btn-replicate-close"),
      replicateCancelBtn: document.getElementById("btn-replicate-cancel"),
      replicateConfirmBtn: document.getElementById("btn-replicate-confirm"),
      replicateSourceSelectEl: document.getElementById("replicate-source-select"),
      replicateTargetSelectEl: document.getElementById("replicate-target-select"),
      replicateCustomRangeWrapEl: document.getElementById("replicate-custom-range-wrap"),
      replicateCustomRangeInputEl: document.getElementById("replicate-custom-range-input"),
      replicateCopyTextChkEl: document.getElementById("chk-replicate-copy-text"),
      replicateErrorEl: document.getElementById("replicate-regions-error"),
      pageOpsBarEl: document.getElementById("regions-page-ops"),
      movePagePrevBtn: document.getElementById("btn-page-move-prev"),
      movePageNextBtn: document.getElementById("btn-page-move-next"),
      deletePageBtn: document.getElementById("btn-page-delete"),
      docNameEl: document.getElementById("pdf-doc-name"),
      countBadgeEl: document.getElementById("regions-page-count-badge"),
      regionsListEl: document.getElementById("regions-list"),
      regionsEmptyEl: document.getElementById("regions-list-empty"),
      detailCardEl: document.getElementById("region-detail-card"),
      labelInputEl: document.getElementById("region-label-input"),
      duplicateBtn: document.getElementById("btn-duplicate-region"),
      deleteBtn: document.getElementById("btn-delete-region"),
      colorSelectEl: document.getElementById("region-color-select"),
      scaleInputEl: document.getElementById("region-scale-input"),
      lineMmInputEl: document.getElementById("region-line-mm-input"),
      alignSelectEl: document.getElementById("region-align-select"),
      valignSelectEl: document.getElementById("region-valign-select"),
      bgFillSelectEl: document.getElementById("region-bg-fill-select"),
      overflowAlertEl: document.getElementById("region-overflow-alert"),
      textInputEl: document.getElementById("region-text-input"),
      toggleOverlayBtn: btnToggleRegionsOverlay,
      overlayEl: regionsOverlayEl,
      exportBtn: btnExportPdf,
      exportSpritesBtn: document.getElementById("btn-export-region-sprites"),
      thumbsRailEl: document.getElementById("regions-thumbs-rail"),
      adjPanelEl: document.getElementById("page-adjustments-panel"),
      rotCcwBtn: document.getElementById("btn-page-rot-ccw"),
      rotCwBtn: document.getElementById("btn-page-rot-cw"),
      rotBadgeEl: document.getElementById("page-rot-badge"),
      fitOverrideSelectEl: document.getElementById("select-page-fit-override"),
      cropTopInputEl: document.getElementById("input-crop-top"),
      cropBottomInputEl: document.getElementById("input-crop-bottom"),
      cropLeftInputEl: document.getElementById("input-crop-left"),
      cropRightInputEl: document.getElementById("input-crop-right"),
      autoCleanBtn: document.getElementById("btn-scan-clean-auto"),
      whitePointSliderEl: document.getElementById("slider-white-point"),
      whitePointValEl: document.getElementById("val-white-point"),
      blackPointSliderEl: document.getElementById("slider-black-point"),
      blackPointValEl: document.getElementById("val-black-point"),
      grayscaleChkEl: document.getElementById("chk-page-grayscale"),
      despeckleChkEl: document.getElementById("chk-page-despeckle"),
      adjApplyAllBtn: document.getElementById("btn-page-adj-apply-all"),
      adjResetBtn: document.getElementById("btn-page-adj-reset"),
      autoFitBtn: document.getElementById("btn-autofit-region"),
      presetSelectEl: document.getElementById("region-preset-select"),
      applyPresetBtn: document.getElementById("btn-apply-region-preset"),
      savePresetBtn: document.getElementById("btn-save-region-preset"),
      deletePresetBtn: document.getElementById("btn-delete-region-preset"),
      bgShapeSelectEl: document.getElementById("region-bg-shape-select"),
      paddingInputEl: document.getElementById("region-padding-input"),
      rotationInputEl: document.getElementById("region-rotation-input"),
      outlinePxInputEl: document.getElementById("region-outline-px-input"),
      outlineColorInputEl: document.getElementById("region-outline-color-input"),
      autofillBarEl: document.getElementById("regions-autofill-bar"),
      autofillScopeSelectEl: document.getElementById("select-autofill-scope"),
      autofillDetectBtn: document.getElementById("btn-autofill-detect"),
      autofillPrepareBtn: document.getElementById("btn-autofill-prepare"),
      autofillPasteBtn: document.getElementById("btn-autofill-paste"),
      autofillFitAllBtn: document.getElementById("btn-autofill-fit-all"),
      autofillBannerEl: document.getElementById("autofill-prepared-banner"),
      autofillBannerStatusEl: document.getElementById("autofill-banner-status"),
      autofillBannerCloseBtn: document.getElementById("btn-autofill-banner-close"),
      autofillBannerDirInputEl: document.getElementById("autofill-banner-dir"),
      autofillBannerCopyBtn: document.getElementById("btn-autofill-banner-copy"),
      autofillBannerOpenDirBtn: document.getElementById("btn-autofill-banner-open-dir"),
      autofillBannerTogglePromptBtn: document.getElementById("btn-autofill-banner-toggle-prompt"),
      autofillPromptPreviewEl: document.getElementById("autofill-prompt-preview"),
      autofillModalEl: document.getElementById("modal-autofill-json"),
      autofillModalCloseBtn: document.getElementById("btn-autofill-json-close"),
      autofillModalCancelBtn: document.getElementById("btn-autofill-json-cancel"),
      autofillLoadJsonBtn: document.getElementById("btn-autofill-load-json"),
      autofillJsonTextareaEl: document.getElementById("autofill-json-textarea"),
      autofillJsonErrorEl: document.getElementById("autofill-json-error"),
      autofillApplyFitChkEl: document.getElementById("chk-autofill-apply-fit"),
      autofillApplyBtn: document.getElementById("btn-autofill-json-apply"),
    },
    builtinRegionPresets: initRes.builtin_region_presets || [],
    initialGlobalRegionPresets: initRes.global_presets?.regions || [],
    api: getApi,
    preview,
    showToast,
    confirmAction,
    chooseAction: (title, message, options) =>
      chooseAction(title, message, { ...options, variant: "danger" }),
    promptInput,
    onChange: () => markDirty(),
    onAutosaveMilestone: () => {
      runAutosaveDraft();
    },
    onPageMetrics: (metrics) => {
      state.lastPdfPageMetrics = metrics;
      updatePageSizeInfo();
    },
    isModeActive: () =>
      state.activeView === "write" && state.writeMode === "pdf_regions",
    isAnyModalOpen,
    onRenderStateChange: (active, token) => {
      if (active) {
        beginPreviewUpdating(token);
      } else {
        endPreviewUpdating(token);
      }
    },
    onMissingCharsChanged: (list) => updateMissingChars(list),
    onExportMissingChars: (res) => notifyExportMissingChars(res),
    runWithProgress,
    onInvalidHex: () => showToast(t("toast.invalidHex"), "warning"),
    getRenderSettings: () => {
      const microRatio = sliderMicroVariation
        ? clampMicroVariation(Number.parseFloat(sliderMicroVariation.value) / 100)
        : 0.5;
      return {
        cor_padrao: editor.getDefaultColor(),
        profile: getActiveProfileId(),
        escala: Number.parseFloat(sliderScale.value),
        espacamento: Number.parseFloat(sliderSpacing.value),
        latex: Boolean(chkLatex.checked),
        ritmo_humano: Boolean(chkRitmo.checked),
        micro_variacao: microRatio,
        pen_instrument: state.penInstrument,
        finish_mode: state.finishMode,
        modo_escaneado: state.finishMode !== "clean",
        centralizar_equacoes: Boolean(chkCentralizar.checked),
        seed: state.seed,
        figures: state.figures.map((fig) => fig.id),
        page_size_preset: state.pageSizePreset,
        page_width_mm: state.pageWidthMm,
        page_height_mm: state.pageHeightMm,
        page_orientation: state.pageOrientation,
        page_fit_mode: state.pageFitMode,
        export_quality: state.exportQuality,
        scan_effect_scope: state.scanEffectScope,
        booklet_mode: Boolean(state.bookletMode),
        booklet_direction: state.bookletDirection,
        booklet_sheet: state.bookletSheet,
        booklet_blank_position: state.bookletBlankPosition,
        booklet_fold_guide: Boolean(state.bookletFoldGuide),
      };
    },
  });

  function setWriteMode(nextMode, { skipRender = false } = {}) {
    const norm = nextMode === "pdf_regions" ? "pdf_regions" : "continuous";
    invalidateContinuousPreview();
    state.writeMode = norm;
    const isRegions = norm === "pdf_regions";
    document
      .getElementById("btn-empty-open-templates")
      ?.classList.toggle("is-hidden", isRegions);
    document
      .getElementById("btn-empty-load-pdf")
      ?.classList.toggle("is-hidden", !isRegions);

    views.write?.classList.toggle("is-pdf-regions-mode", isRegions);
    btnModeContinuous?.classList.toggle("is-active", !isRegions);
    btnModePdfRegions?.classList.toggle("is-active", isRegions);
    editorSurfaceEl?.classList.toggle("is-hidden", isRegions);
    editorFooterEl?.classList.toggle("is-hidden", isRegions);
    regionsEditorPane?.classList.toggle("is-hidden", !isRegions);
    btnToggleRegionsOverlay?.classList.toggle("is-hidden", !isRegions);
    btnRegionsCompareOriginal?.classList.toggle("is-hidden", !isRegions);
    if (!isRegions) {
      regionsOverlayEl?.classList.add("is-hidden");
      previewStageEl?.classList.remove("comparing-original");
    }

    updateDropOverlayHint();
    syncPageSizeUI();
    updatePreviewPanHint();
    editor.closeLatexPopover();
    preview.syncInteractionMode?.();

    if (isRegions) {
      preview.setExternalNavHandler((pageIdx) => pdfRegions.goToPage(pageIdx));
      if (!skipRender) {
        pdfRegions.activate();
      } else {
        pdfRegions.refreshLabels();
      }
    } else {
      pdfRegions.deactivate();
      attachContinuousPreviewNav();
      if (!skipRender) {
        if (editor.getPlainText().trim()) {
          runPreview();
        } else {
          preview.clear();
        }
      }
    }
  }

  const editor = createEditor({
    surfaceEl: document.getElementById("editor-surface"),
    colorButtons: Array.from(document.querySelectorAll(".color-btn[data-color]")),
    hexInput: document.getElementById("input-hex"),
    hexSwatch: document.getElementById("hex-swatch"),
    applyColorBtn: document.getElementById("btn-apply-hex"),
    clearColorsBtn: document.getElementById("btn-clear-colors"),
    highlightButtons: Array.from(document.querySelectorAll(".hl-chip[data-hl]")),
    formatWrapButtons: Array.from(document.querySelectorAll(".format-chip[data-wrap]")),
    latexButtons: Array.from(document.querySelectorAll(".latex-chip[data-latex]")),
    latexSnippetSelect: document.getElementById("select-latex-snippet"),
    latexPopoverBtn: btnLatexPopover,
    latexPopoverEl: latexTrayPopover,
    cleanAiBtn: document.getElementById("btn-clean-ai"),
    statsEl: document.getElementById("editor-stats"),
    onInvalidHex: () => showToast(t("toast.invalidHex"), "warning"),
    onChange: () => {
      isDemoBootTextActive = false;
      markDirty();
      scheduleAutoPreview("text");
    },
    isActive: () => state.writeMode === "continuous",
    onCleanAi: async (plainText) => {
      try {
        const cleanLang = editorCleanLangSelect?.value || state.contentLanguage || "pt";
        const res = await api.clean_ai_text(
          plainText,
          Boolean(chkLatex.checked),
          cleanLang
        );
        if (!res?.ok) {
          showToast(formatBackendError(res, "common.error"), "error");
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
      newProfileBtn: document.getElementById("btn-new-profile"),
      demoCreateProfileBtn: document.getElementById("btn-demo-create-profile"),
      digitalPadButton: document.getElementById("btn-profiles-go-digital"),
      readonlyBadge: document.getElementById("inspector-readonly-badge"),
      demoCallout: document.getElementById("inspector-demo-callout"),
      demoCreateProfileBtn: document.getElementById("btn-demo-create-profile"),
      newProfileBtn: document.getElementById("btn-new-profile"),
      loadingState: document.getElementById("inspector-loading-state"),
      covTextStats: document.getElementById("cov-text-stats"),
      covTextBar: document.getElementById("cov-text-bar"),
      covEnStats: document.getElementById("cov-en-stats"),
      covEnBar: document.getElementById("cov-en-bar"),
      covEsStats: document.getElementById("cov-es-stats"),
      covEsBar: document.getElementById("cov-es-bar"),
      covRuStats: document.getElementById("cov-ru-stats"),
      covRuBar: document.getElementById("cov-ru-bar"),
      covFrStats: document.getElementById("cov-fr-stats"),
      covFrBar: document.getElementById("cov-fr-bar"),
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
    onSelectProfile: (profilePath) =>
      selectActiveProfile(profilePath, false, { markProjectDirty: true }),
    onDrawGlyph: (payload) => digitalCapture.openForChar(payload),
    onProfilesChanged: async (preferredPath = null) => {
      await refreshProfiles(preferredPath);
    },
  });

  const digitalCapture = createDigitalCapture({
    guidedEls: {
      profileSelect: document.getElementById("digital-profile-select"),
      newProfileBtn: document.getElementById("btn-digital-new-profile"),
      charsetSelect: document.getElementById("digital-charset-select"),
      varsSelect: document.getElementById("digital-vars-select"),
      readonlyAlert: document.getElementById("digital-readonly-alert"),
      progressStats: document.getElementById("digital-progress-stats"),
      progressBar: document.getElementById("digital-progress-bar"),
      charPosition: document.getElementById("digital-char-position"),
      charVarsBadge: document.getElementById("digital-char-vars-badge"),
      targetChar: document.getElementById("digital-target-char"),
      targetUnicode: document.getElementById("digital-target-unicode"),
      targetHint: document.getElementById("digital-target-hint"),
      prevBtn: document.getElementById("btn-digital-prev"),
      skipBtn: document.getElementById("btn-digital-skip"),
      nextBtn: document.getElementById("btn-digital-next"),
      guideCanvas: document.getElementById("digital-guide-canvas"),
      inkCanvas: document.getElementById("digital-ink-canvas"),
      thicknessSlider: document.getElementById("digital-thickness-slider"),
      thicknessValue: document.getElementById("digital-thickness-value"),
      undoBtn: document.getElementById("btn-digital-undo"),
      redoBtn: document.getElementById("btn-digital-redo"),
      clearBtn: document.getElementById("btn-digital-clear"),
      saveBtn: document.getElementById("btn-digital-save"),
    },
    modalEls: {
      backdrop: document.getElementById("modal-digital-pad"),
      titleEl: document.getElementById("modal-pad-title"),
      charVarsBadge: document.getElementById("modal-pad-vars-badge"),
      targetChar: document.getElementById("modal-pad-char"),
      targetUnicode: document.getElementById("modal-pad-unicode"),
      targetHint: document.getElementById("modal-pad-hint"),
      guideCanvas: document.getElementById("modal-pad-guide-canvas"),
      inkCanvas: document.getElementById("modal-pad-ink-canvas"),
      thicknessSlider: document.getElementById("modal-pad-thickness-slider"),
      thicknessValue: document.getElementById("modal-pad-thickness-value"),
      undoBtn: document.getElementById("btn-modal-pad-undo"),
      redoBtn: document.getElementById("btn-modal-pad-redo"),
      clearBtn: document.getElementById("btn-modal-pad-clear"),
      closeBtn: document.getElementById("btn-modal-pad-close"),
      saveBtn: document.getElementById("btn-modal-pad-save"),
    },
    api: getApi,
    showToast,
    onOpenNewProfile: () => {
      inspector.openNewProfileModal(async (created) => {
        if (created?.caminho) {
          await digitalCapture.setTargetProfile(created.caminho);
        }
      });
    },
    onGlyphSaved: async (profilePath, _char, options = {}) => {
      const fromGuided = options?.source === "guided";
      continuousPageCache.clear();
      continuousCacheKey = "";
      await refreshProfiles(profilePath, {
        reloadDigitalQueue: !fromGuided,
        jumpToIncomplete: false,
      });
      if (state.activeView === "profiles" || profilePath === state.activeProfile) {
        await inspector.loadGlyphs(profilePath);
      }
    },
    onModalClosed: async (info = {}) => {
      if (info?.saved && state.activeView === "write") {
        continuousPageCache.clear();
        continuousCacheKey = "";
        if (state.writeMode === "pdf_regions") {
          if (pdfRegions.hasDocument()) {
            await pdfRegions.renderCurrentPagePreview({ forceFit: false });
          }
        } else if (editor.getPlainText().trim()) {
          await requestContinuousPage(currentContinuousPageIndex, {
            forceFit: false,
            resetCache: true,
            showOverlay: false,
          });
        }
      }
    },
    isOtherModalOpen: () => {
      const newProf = document.getElementById("modal-new-profile");
      const conf = document.getElementById("modal-confirm");
      const promptModal = document.getElementById("modal-prompt-input");
      const autofill = document.getElementById("modal-autofill-json");
      const replicate = document.getElementById("replicate-regions-modal");
      return (
        Boolean(newProf && !newProf.classList.contains("is-hidden")) ||
        Boolean(conf && !conf.classList.contains("is-hidden")) ||
        Boolean(promptModal && !promptModal.classList.contains("is-hidden")) ||
        Boolean(autofill && !autofill.classList.contains("is-hidden")) ||
        Boolean(replicate && !replicate.classList.contains("is-hidden")) ||
        isShortcutsModalOpen() ||
        isTemplatesModalOpen()
      );
    },
    isSheetsViewActive: () => state.activeView === "sheets",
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
      scanDropzone: document.getElementById("scan-dropzone"),
      pickScanFilesBtn: document.getElementById("btn-pick-scan-files"),
      clearScanFilesBtn: document.getElementById("btn-clear-scan-files"),
      scanLayoutField: document.getElementById("scan-layout-field"),
      scanLayoutInput: document.getElementById("scan-layout-input"),
      pickLayoutFileBtn: document.getElementById("btn-pick-layout-file"),
      clearLayoutFileBtn: document.getElementById("btn-clear-layout-file"),
      scanProfileSelect: document.getElementById("scan-profile-select"),
      newProfileBtn: document.getElementById("btn-sheets-new-profile"),
      omrVarsNotice: document.getElementById("sheets-omr-vars-notice"),
      accumulateCheckbox: document.getElementById("chk-accumulate-glyphs"),
      extractGlyphsBtn: document.getElementById("btn-extract-glyphs"),
      scanProgressBar: document.getElementById("scan-progress-bar"),
      scanStatusBox: document.getElementById("scan-status-box"),
    },
    api: getApi,
    showToast,
    runWithProgress,
    onGuideLanguageChange: (lang) => setContentLanguage(lang, true),
    onOpenNewProfile: () => {
      inspector.openNewProfileModal(async (created) => {
        if (created?.caminho) {
          sheets.setSelectedProfile(created.caminho);
        }
      });
    },
    onProfilesChanged: async (preferredPath = null) => {
      await refreshProfiles(preferredPath);
    },
  });

  function getLocalizedProfiles() {
    return state.profiles.map((p) => {
      if (p?.id === "demo_classic") {
        return { ...p, nome: t("profiles.demoClassicName") };
      }
      return p;
    });
  }

  function syncProfileSelectors() {
    const localizedProfiles = getLocalizedProfiles();
    topbarProfileSelect.replaceChildren();
    for (const p of localizedProfiles) {
      const opt = document.createElement("option");
      opt.value = p.caminho;
      opt.textContent = p.nome;
      topbarProfileSelect.appendChild(opt);
    }
    if (state.activeProfile) {
      topbarProfileSelect.value = state.activeProfile;
    }
    inspector.setProfiles(localizedProfiles, state.activeProfile);
    sheets.setProfiles(localizedProfiles, state.activeProfile);
    digitalCapture.setProfiles(localizedProfiles, state.activeProfile);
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
    if (folderName === "demo_classic_profile") {
      return state.profiles.find((p) => p.id.toLowerCase() === "demo_classic") || null;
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

  function selectActiveProfile(
    profilePath,
    reloadInspector = true,
    { markProjectDirty = false } = {}
  ) {
    if (!profilePath) return;
    const changed = profilePath !== state.activeProfile;
    state.activeProfile = profilePath;
    topbarProfileSelect.value = profilePath;
    if (changed && markProjectDirty) {
      markDirty();
    }
    if (changed) {
      schedulePersistSessionPrefs();
      scheduleAutoPreview("control");
    }
    if (reloadInspector && state.activeView === "profiles") {
      inspector.loadGlyphs(profilePath);
    }
  }

  async function refreshProfiles(
    preferredPath = null,
    { reloadDigitalQueue = true, jumpToIncomplete = true } = {}
  ) {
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
      if (reloadDigitalQueue) {
        await digitalCapture.reloadQueue({ jumpToIncomplete });
      }
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
    }
  }

  function clampMicroVariation(raw) {
    const parsed = Number.parseFloat(raw);
    if (!Number.isFinite(parsed)) return 0.5;
    return Math.min(1, Math.max(0, parsed));
  }

  function syncMicroVariationUI() {
    if (!sliderMicroVariation) return;
    const pct = Math.min(
      100,
      Math.max(0, Math.round(Number.parseFloat(sliderMicroVariation.value) || 0))
    );
    if (valMicroVariation) {
      valMicroVariation.textContent = `${pct}%`;
    }
    const disabled = !chkRitmo.checked;
    sliderMicroVariation.disabled = disabled;
    if (microVariationControl) {
      microVariationControl.classList.toggle("is-disabled", disabled);
      microVariationControl.setAttribute("aria-disabled", String(disabled));
    }
  }

  function setMicroVariationValue(ratio) {
    if (!sliderMicroVariation) return;
    const pct = Math.round(clampMicroVariation(ratio) * 100);
    sliderMicroVariation.value = String(pct);
    syncMicroVariationUI();
  }

  function buildProjectState() {
    const presetLabel = selectPaperPreset.value;
    const preset = state.paperPresets.find((p) => p.label === presetLabel);
    const isCustom = presetLabel === "Folha personalizada (PDF/Img)";
    const microRatio = sliderMicroVariation
      ? clampMicroVariation(Number.parseFloat(sliderMicroVariation.value) / 100)
      : 0.5;

    const regionsData = pdfRegions.getProjectData();
    return {
      mode: state.writeMode,
      segments: editor.getSegments(),
      cor_padrao: editor.getDefaultColor(),
      profile: getActiveProfileId(),
      papel_preset: presetLabel,
      paper_style: isCustom ? null : preset?.paper_style ?? null,
      pauta: isCustom ? false : Boolean(preset?.pauta ?? true),
      pauta_mm: isCustom ? null : preset?.pauta_mm ?? 7.0,
      fundo_personalizado: isCustom ? state.customPaperPath : null,
      pen_instrument: state.penInstrument,
      fold_mode: state.foldMode,
      finish_mode: state.finishMode,
      page_size_preset: state.pageSizePreset,
      page_width_mm: state.pageWidthMm,
      page_height_mm: state.pageHeightMm,
      page_orientation: state.pageOrientation,
      page_fit_mode: state.pageFitMode,
      export_quality: state.exportQuality,
      scan_effect_scope: state.scanEffectScope,
      booklet_mode: Boolean(state.bookletMode),
      booklet_direction: state.bookletDirection,
      booklet_sheet: state.bookletSheet,
      booklet_blank_position: state.bookletBlankPosition,
      booklet_fold_guide: Boolean(state.bookletFoldGuide),
      escala: Number.parseFloat(sliderScale.value),
      espacamento: Number.parseFloat(sliderSpacing.value),
      latex: Boolean(chkLatex.checked),
      ritmo_humano: Boolean(chkRitmo.checked),
      micro_variacao: microRatio,
      modo_escaneado: state.finishMode !== "clean",
      centralizar_equacoes: Boolean(chkCentralizar.checked),
      pular_primeira_linha: Boolean(chkPularPrimeiraLinha.checked),
      seed: state.seed,
      figures: state.figures.map((fig) => fig.id),
      regions: regionsData.regions,
      region_presets: regionsData.region_presets || [],
      page_adjustments: regionsData.page_adjustments || {},
      pdf_document: regionsData.pdf_document,
    };
  }

  function renderFiguresStrip() {
    if (!figuresStrip || !figuresList) return;
    figuresList.replaceChildren();
    if (!Array.isArray(state.figures) || state.figures.length === 0) {
      figuresStrip.classList.add("is-hidden");
      return;
    }
    figuresStrip.classList.remove("is-hidden");
    for (const fig of state.figures) {
      const chip = document.createElement("div");
      chip.className = "figure-chip";

      const actionBtn = document.createElement("button");
      actionBtn.type = "button";
      actionBtn.className = "figure-chip-action";
      actionBtn.title = t("write.figureReinsertTitle");
      if (fig.thumb_data_url) {
        const thumb = document.createElement("img");
        thumb.className = "figure-chip-thumb";
        thumb.src = fig.thumb_data_url;
        thumb.alt = fig.name || fig.id;
        thumb.draggable = false;
        actionBtn.appendChild(thumb);
      }
      const label = document.createElement("span");
      label.textContent = fig.id;
      label.title = fig.name || fig.id;
      actionBtn.appendChild(label);
      actionBtn.addEventListener("click", () => {
        const snippet = `[img:${fig.id}|largura=75%]`;
        if (state.writeMode === "pdf_regions") {
          if (!pdfRegions.insertBlockSnippet(snippet)) {
            showToast(t("regions.needSelectedRegion"), "warning");
          }
        } else {
          editor.insertBlockSnippet(snippet);
        }
      });

      const removeBtn = document.createElement("button");
      removeBtn.type = "button";
      removeBtn.className = "figure-chip-remove";
      removeBtn.textContent = "×";
      removeBtn.title = t("write.figureRemoveTitle");
      removeBtn.setAttribute("aria-label", t("write.figureRemoveTitle"));
      removeBtn.addEventListener("click", async () => {
        try {
          const res = await api.remove_figure(fig.id);
          if (!res?.ok) {
            showToast(formatBackendError(res, "common.error"), "error");
            return;
          }
          state.figures = Array.isArray(res.figures) ? res.figures : [];
          renderFiguresStrip();
          markDirty();
          scheduleAutoPreview("control");
          showToast(t("toast.figureRemoved", { id: fig.id }), "info");
        } catch (err) {
          showToast(err?.message || t("common.error"), "error");
        }
      });

      chip.appendChild(actionBtn);
      chip.appendChild(removeBtn);
      figuresList.appendChild(chip);
    }
  }

  async function cleanupCancelledImportedFigures(importedFigs) {
    if (!Array.isArray(importedFigs) || importedFigs.length === 0) return;
    if (typeof api.remove_figure !== "function") return;
    let latestFigures = state.figures;
    for (const fig of importedFigs) {
      if (!fig?.id) continue;
      try {
        const rem = await api.remove_figure(fig.id);
        if (rem?.ok && Array.isArray(rem.figures)) {
          latestFigures = rem.figures;
        }
      } catch {
        // Ignore rollback errors
      }
    }
    state.figures = latestFigures;
    renderFiguresStrip();
  }

  async function applyImportedDocumentResult(res) {
    if (!res || res.cancelled) return;
    if (!res.ok) {
      showToast(formatBackendError(res, "importDoc.error"), "error");
      return;
    }

    const warningCodes = Array.isArray(res.warning_codes) ? res.warning_codes : [];
    const warningsList = Array.isArray(res.warnings) ? res.warnings : [];
    const importedSegs = Array.isArray(res.segments) ? res.segments : [];
    const importedFigs = Array.isArray(res.imported_figures) ? res.imported_figures : [];
    const docName = res.filename || "documento";
    const hasText = importedSegs.some((seg) => {
      const txt = Array.isArray(seg) ? seg[0] : seg?.text;
      return String(txt || "").trim().length > 0;
    });

    if (!hasText && warningCodes.includes("pdf_scanned_no_text")) {
      showToast(t("importDoc.pdfScannedWarning"), "warning", { durationMs: 6500 });
      return;
    }
    if (!hasText && importedFigs.length === 0) {
      showToast(t("importDoc.emptyWarning", { name: docName }), "warning");
      return;
    }

    if (editor.getPlainText().trim().length > 0) {
      const confirmed = await confirmAction(
        t("importDoc.replaceTitle"),
        t("importDoc.replaceMessage", { name: docName }),
        {
          confirmLabel: t("importDoc.replaceConfirm"),
          cancelLabel: t("common.cancel"),
          variant: "danger",
        }
      );
      if (!confirmed) {
        await cleanupCancelledImportedFigures(importedFigs);
        return;
      }
    }

    isDemoBootTextActive = false;
    editor.replaceSegments(importedSegs);
    if (Array.isArray(res.figures)) {
      state.figures = res.figures;
      renderFiguresStrip();
    }
    markDirty();
    scheduleAutoPreview("text");
    runAutosaveDraft();

    if (importedFigs.length > 0) {
      showToast(
        t("importDoc.successWithFigures", {
          name: docName,
          count: importedFigs.length,
        }),
        "success"
      );
    } else {
      showToast(t("importDoc.success", { name: docName }), "success");
    }

    for (const warnMsg of warningsList) {
      if (warnMsg) {
        showToast(warnMsg, "warning", { durationMs: 6000 });
      }
    }
  }

  async function importDocumentFromPath(filePath) {
    if (!filePath || typeof api.import_document !== "function") return;
    try {
      const res = await api.import_document(filePath, true);
      await applyImportedDocumentResult(res);
    } catch (err) {
      showToast(err?.message || t("importDoc.error"), "error");
    }
  }

  async function importDocumentFromBase64(filename, b64) {
    if (
      typeof api.receive_dropped_files !== "function" ||
      typeof api.import_document !== "function"
    ) {
      return;
    }
    try {
      const staged = await api.receive_dropped_files(
        [{ name: filename, data_b64: b64 }],
        "document"
      );
      if (!staged?.ok || !staged.path) {
        showToast(formatBackendError(staged, "importDoc.error"), "error");
        return;
      }
      const res = await api.import_document(staged.path, true);
      await applyImportedDocumentResult(res);
    } catch (err) {
      showToast(err?.message || t("importDoc.error"), "error");
    }
  }

  async function handleImportDocumentClick() {
    if (state.writeMode !== "continuous") return;
    if (typeof api.import_document_dialog !== "function") return;
    try {
      const res = await api.import_document_dialog(true);
      await applyImportedDocumentResult(res);
    } catch (err) {
      showToast(err?.message || t("importDoc.error"), "error");
    }
  }

  async function handleInsertFigureClick() {
    if (typeof api.attach_figure !== "function") return;
    try {
      const res = await api.attach_figure();
      if (res?.cancelled) return;
      if (!res?.ok) {
        showToast(formatBackendError(res, "common.error"), "error");
        return;
      }
      state.figures = Array.isArray(res.figures) ? res.figures : [];
      renderFiguresStrip();
      if (res.figure?.id) {
        const snippet = `[img:${res.figure.id}|largura=75%]`;
        if (state.writeMode === "pdf_regions") {
          if (!pdfRegions.insertBlockSnippet(snippet)) {
            showToast(t("regions.needSelectedRegion"), "warning");
          }
        } else {
          editor.insertBlockSnippet(snippet);
        }
        markDirty();
        showToast(
          t("toast.figureAttached", {
            id: res.figure.id,
            name: res.figure.name || res.figure.id,
          }),
          "success"
        );
      }
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
    }
  }

  async function requestContinuousPage(
    targetPageIndex = 0,
    { forceFit = true, resetCache = false, showOverlay = true, silent = false } = {}
  ) {
    if (state.writeMode !== "continuous") return;
    const text = editor.getPlainText();
    if (!text.trim()) {
      invalidateContinuousPreview();
      preview.clear(t("preview.noText"), "preview.noText");
      return;
    }

    const safeTargetIdx = Math.max(0, Number.parseInt(targetPageIndex, 10) || 0);
    currentContinuousPageIndex = safeTargetIdx;
    const basePayload = { ...buildProjectState(), max_paginas: PREVIEW_MAX_PAGES };
    const nextCacheKey = JSON.stringify(basePayload);
    if (resetCache || nextCacheKey !== continuousCacheKey) {
      continuousPageCache.clear();
      continuousCacheKey = nextCacheKey;
    }

    if (!resetCache && continuousPageCache.has(safeTargetIdx)) {
      const cached = continuousPageCache.get(safeTargetIdx);
      preview.setSingleImage(cached.image, {
        pageIndex: safeTargetIdx,
        totalPages: cached.totalPages,
        elapsedMs: cached.elapsedMs,
        missing: cached.ausentes,
        forceFit,
      });
      return;
    }

    const requestId = ++previewRequestId;
    const pillToken = Symbol("continuous-render");
    beginPreviewUpdating(pillToken);
    if (showOverlay) {
      preview.setLoading(true);
    }
    try {
      const payload = { ...basePayload, page_index: safeTargetIdx };
      const res = await api.render_preview(payload);
      if (requestId !== previewRequestId || state.writeMode !== "continuous") return;
      if (res?.cancelled) return;
      if (!res?.ok) {
        if (!silent) {
          showToast(formatBackendError(res, "common.error"), "error");
        }
        return;
      }
      const imgSrc =
        res.image || (Array.isArray(res.pages) && res.pages.length > 0 ? res.pages[0] : null);
      const effIdx = Number.isInteger(res.page_index) ? res.page_index : safeTargetIdx;
      currentContinuousPageIndex = effIdx;
      const totalPages = Math.max(
        0,
        Number(res.total_pages ?? res.num_pages ?? (imgSrc ? 1 : 0))
      );
      const ausentes = Array.isArray(res.ausentes) ? res.ausentes : [];
      if (imgSrc) {
        continuousPageCache.set(effIdx, {
          image: imgSrc,
          totalPages,
          elapsedMs: typeof res.elapsed_ms === "number" ? res.elapsed_ms : null,
          ausentes,
        });
      }
      preview.setSingleImage(imgSrc, {
        pageIndex: effIdx,
        totalPages,
        elapsedMs: typeof res.elapsed_ms === "number" ? res.elapsed_ms : null,
        missing: ausentes,
        forceFit,
      });
      updateMissingChars(ausentes);
      if (res.truncated && resetCache && !silent) {
        showToast(
          t("preview.truncatedToast", { max: res.max_pages || PREVIEW_MAX_PAGES }),
          "info"
        );
      }
    } catch (err) {
      if (requestId !== previewRequestId || state.writeMode !== "continuous") return;
      if (!silent) {
        showToast(err?.message || t("common.error"), "error");
      }
    } finally {
      endPreviewUpdating(pillToken);
      if (requestId === previewRequestId) {
        preview.setLoading(false);
      }
    }
  }

  function applyDemoBootText({ render = true } = {}) {
    const demoText = t("demo.bootText");
    isDemoBootTextActive = true;
    currentContinuousPageIndex = 0;
    editor.setState({
      segments: [[demoText, editor.getDefaultColor()]],
      defaultColor: editor.getDefaultColor(),
    });
    setDirtyState(false);
    if (render && state.activeView === "write" && state.writeMode === "continuous") {
      requestContinuousPage(0, {
        forceFit: true,
        resetCache: true,
        showOverlay: false,
        silent: true,
      });
    }
  }

  async function runPreview() {
    if (state.writeMode !== "continuous") return;
    await requestContinuousPage(0, { forceFit: true, resetCache: true });
  }

  async function applyLoadedProject(
    projectState,
    path,
    displayName = null,
    figuresMeta = null,
    pdfDocInfo = null
  ) {
    invalidateContinuousPreview();
    isDemoBootTextActive = false;
    currentContinuousPageIndex = 0;
    state.currentProjectPath = path || null;
    state.currentProjectDisplayName = path ? null : displayName || null;
    setDirtyState(false);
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
    await digitalCapture.reloadQueue({ jumpToIncomplete: true });

    editor.setState({
      segments: projectState.segments || [],
      defaultColor: projectState.cor_padrao || "#141414",
    });

    if (
      projectState.papel_preset &&
      state.paperPresets.some((p) => p.label === projectState.papel_preset)
    ) {
      selectPaperPreset.value = projectState.papel_preset;
    } else if (
      projectState.paper_style &&
      state.paperPresets.some((p) => p.label === projectState.paper_style)
    ) {
      selectPaperPreset.value = projectState.paper_style;
    }
    state.customPaperPath = projectState.fundo_personalizado || null;
    updateCustomPaperLabel();

    const validPenInstruments = new Set([
      "ballpoint",
      "pencil",
      "fountain",
      "gel",
      "marker",
    ]);
    const rawPen = String(projectState.pen_instrument || "")
      .trim()
      .toLowerCase();
    state.penInstrument = validPenInstruments.has(rawPen) ? rawPen : "ballpoint";

    const validFoldModes = new Set(["none", "single_fold", "trifold"]);
    const rawFold = String(projectState.fold_mode || "")
      .trim()
      .toLowerCase();
    state.foldMode = validFoldModes.has(rawFold) ? rawFold : "none";

    const validFinishModes = new Set(["clean", "flat_scanner", "desk_photo"]);
    const rawFinish =
      projectState.finish_mode !== undefined && projectState.finish_mode !== null
        ? String(projectState.finish_mode).trim().toLowerCase()
        : "";
    if (validFinishModes.has(rawFinish)) {
      state.finishMode = rawFinish;
    } else {
      state.finishMode = projectState.modo_escaneado ? "flat_scanner" : "clean";
    }

    state.pageSizePreset = projectState.page_size_preset || "original";
    state.pageWidthMm = Number(projectState.page_width_mm ?? 210);
    state.pageHeightMm = Number(projectState.page_height_mm ?? 297);
    state.pageOrientation = projectState.page_orientation || "portrait";
    state.pageFitMode = projectState.page_fit_mode || "contain";
    state.exportQuality = projectState.export_quality || "lossless";
    state.scanEffectScope = projectState.scan_effect_scope || "ink_only";
    state.bookletMode = Boolean(projectState.booklet_mode ?? false);
    state.bookletDirection = projectState.booklet_direction || "ltr";
    state.bookletSheet = projectState.booklet_sheet || "auto";
    state.bookletBlankPosition =
      projectState.booklet_blank_position || "before_back_cover";
    state.bookletFoldGuide = Boolean(projectState.booklet_fold_guide ?? true);
    syncPageSizeUI();

    const scale = Number(projectState.escala ?? 0.68);
    sliderScale.value = scale.toFixed(2);
    valScale.textContent = scale.toFixed(2);

    const spacing = Number(projectState.espacamento ?? 0.85);
    sliderSpacing.value = spacing.toFixed(2);
    valSpacing.textContent = spacing.toFixed(2);

    chkLatex.checked = Boolean(projectState.latex);
    chkRitmo.checked = Boolean(projectState.ritmo_humano);
    setMicroVariationValue(projectState.micro_variacao ?? 0.5);
    syncPhysicalArsenalUI();
    chkCentralizar.checked = Boolean(projectState.centralizar_equacoes);
    chkPularPrimeiraLinha.checked = Boolean(projectState.pular_primeira_linha);

    state.seed =
      projectState.seed !== null && projectState.seed !== undefined
        ? Number.parseInt(projectState.seed, 10)
        : null;
    settingsSeedInput.value = state.seed !== null ? String(state.seed) : "";

    if (Array.isArray(figuresMeta)) {
      state.figures = figuresMeta;
    } else if (Array.isArray(projectState.figures)) {
      state.figures = projectState.figures.map((f) => ({
        id: f.id,
        name: f.name || f.id,
        mime: f.mime || "",
        width: f.width || 0,
        height: f.height || 0,
        thumb_data_url: f.thumb_data_url || "",
      }));
    } else {
      state.figures = [];
    }
    renderFiguresStrip();

    const loadedMode =
      projectState.mode === "pdf_regions" ? "pdf_regions" : "continuous";
    setWriteMode(loadedMode, { skipRender: true });
    await pdfRegions.loadProjectData(projectState, pdfDocInfo);

    updateProjectBadge();
    if (loadedMode === "continuous") {
      if (editor.getPlainText().trim()) {
        await runPreview();
      } else {
        preview.clear();
      }
    }
  }

  const projectIo = createProjectIo({
    state,
    api,
    showToast,
    t,
    confirmAction,
    buildProjectState,
    applyLoadedProject,
    updateProjectBadge,
    setDirtyState,
    onRecentProjectsChanged: (projects) => {
      state.recentProjects = Array.isArray(projects) ? projects : [];
      renderRecentProjectsList();
    },
    onProjectSaved: () => {
      syncAutosaveCleanRevision();
    },
    onProjectLoaded: () => {
      syncAutosaveCleanRevision();
      clearAutosaveDraftSilent();
    },
    onExportMissingChars: (res) => notifyExportMissingChars(res),
    runWithProgress,
    pdfRegions,
    btnSaveProject,
    btnExportPdf,
    getIsSavingProject: () => isSavingProject,
    setIsSavingProject: (saving) => {
      isSavingProject = saving;
    },
  });
  const {
    confirmDiscardUnsavedChanges,
    openProjectFromPath,
    openRecentProjectFromPath,
    handleOpenProject,
    handleSaveProject,
    handleExportPdf,
    handleExportCbz,
  } = projectIo;

  async function handleSaveProjectAs() {
    if (isSavingProject) return false;
    isSavingProject = true;
    btnSaveProject.disabled = true;
    try {
      const dialog = await api.save_project_dialog();
      if (!dialog?.ok) {
        showToast(formatBackendError(dialog, "common.error"), "error");
        return false;
      }
      if (dialog.cancelled || !dialog.path) return false;
      const result = await api.save_project(buildProjectState(), dialog.path);
      if (!result?.ok) {
        showToast(formatBackendError(result, "common.error"), "error");
        return false;
      }
      state.currentProjectPath = result.path;
      state.currentProjectDisplayName = null;
      setDirtyState(false);
      syncAutosaveCleanRevision();
      if (Array.isArray(result.recent_projects)) {
        state.recentProjects = result.recent_projects;
        renderRecentProjectsList();
      }
      showToast(
        t("toast.projectSaved", { name: result.path.split(/[\\/]/).pop() }),
        "success"
      );
      return true;
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
      return false;
    } finally {
      isSavingProject = false;
      btnSaveProject.disabled = false;
    }
  }

  window.__handwriteSaveAndClose = async () => {
    const saved = await handleSaveProject();
    if (saved && !state.dirty) {
      if (typeof api.force_close_window === "function") {
        await api.force_close_window();
      } else if (typeof api.request_window_close === "function") {
        await api.request_window_close();
      }
    }
  };

  function computeDefaultWorkspaceWidths(containerW = null) {
    const measuredW =
      containerW && containerW > 0
        ? containerW
        : writeGrid?.clientWidth || window.innerWidth - 224;
    const inspectorW = Math.min(
      WORKSPACE_MAX_INSPECTOR_W,
      Math.max(
        WORKSPACE_MIN_INSPECTOR_W,
        measuredW < 920 ? 236 : WORKSPACE_DEFAULT_INSPECTOR_W
      )
    );
    const splittersW = inspectorCollapsed
      ? WORKSPACE_SPLITTER_W
      : WORKSPACE_SPLITTER_W * 2;
    const flexAvail = Math.max(
      WORKSPACE_MIN_EDITOR_W + WORKSPACE_MIN_PREVIEW_W,
      measuredW - (inspectorCollapsed ? 0 : inspectorW) - splittersW
    );
    const ratio = clampSplitRatio(state.editorSplitRatio);
    const editorW = Math.round(
      Math.min(
        WORKSPACE_MAX_EDITOR_W,
        Math.max(WORKSPACE_MIN_EDITOR_W, flexAvail * ratio)
      )
    );
    return { editorW, inspectorW };
  }

  function clampWorkspaceWidths(
    rawWidths,
    containerW,
    collapsed,
    priority = "editor"
  ) {
    const base = rawWidths || computeDefaultWorkspaceWidths(containerW);
    let editorW = Number(base.editorW);
    let inspectorW = Number(base.inspectorW);
    if (!Number.isFinite(editorW)) editorW = 410;
    if (!Number.isFinite(inspectorW)) inspectorW = WORKSPACE_DEFAULT_INSPECTOR_W;

    editorW = Math.min(
      WORKSPACE_MAX_EDITOR_W,
      Math.max(WORKSPACE_MIN_EDITOR_W, editorW)
    );
    inspectorW = Math.min(
      WORKSPACE_MAX_INSPECTOR_W,
      Math.max(WORKSPACE_MIN_INSPECTOR_W, inspectorW)
    );

    const safeContainerW = containerW && containerW > 0 ? containerW : 0;
    if (safeContainerW > 0) {
      if (collapsed) {
        const maxEd = Math.max(
          WORKSPACE_MIN_EDITOR_W,
          Math.min(
            WORKSPACE_MAX_EDITOR_W,
            safeContainerW - WORKSPACE_SPLITTER_W - WORKSPACE_MIN_PREVIEW_W
          )
        );
        editorW = Math.min(editorW, maxEd);
      } else {
        const availNoSplitters = Math.max(
          WORKSPACE_MIN_EDITOR_W +
            WORKSPACE_MIN_INSPECTOR_W +
            WORKSPACE_MIN_PREVIEW_W,
          safeContainerW - WORKSPACE_SPLITTER_W * 2
        );
        const maxEdForInsp = Math.max(
          WORKSPACE_MIN_EDITOR_W,
          Math.min(
            WORKSPACE_MAX_EDITOR_W,
            availNoSplitters - inspectorW - WORKSPACE_MIN_PREVIEW_W
          )
        );
        const maxInspForEd = Math.max(
          WORKSPACE_MIN_INSPECTOR_W,
          Math.min(
            WORKSPACE_MAX_INSPECTOR_W,
            availNoSplitters - editorW - WORKSPACE_MIN_PREVIEW_W
          )
        );
        if (priority === "inspector") {
          inspectorW = Math.min(inspectorW, maxInspForEd);
          const remainingMaxEd = Math.max(
            WORKSPACE_MIN_EDITOR_W,
            Math.min(
              WORKSPACE_MAX_EDITOR_W,
              availNoSplitters - inspectorW - WORKSPACE_MIN_PREVIEW_W
            )
          );
          editorW = Math.min(editorW, remainingMaxEd);
        } else {
          editorW = Math.min(editorW, maxEdForInsp);
          const remainingMaxInsp = Math.max(
            WORKSPACE_MIN_INSPECTOR_W,
            Math.min(
              WORKSPACE_MAX_INSPECTOR_W,
              availNoSplitters - editorW - WORKSPACE_MIN_PREVIEW_W
            )
          );
          inspectorW = Math.min(inspectorW, remainingMaxInsp);
        }
      }
    }

    return {
      editorW: Math.round(editorW),
      inspectorW: Math.round(inspectorW),
    };
  }

  function syncSplitterAria(widths, containerW) {
    const safeContainerW = containerW && containerW > 0 ? containerW : 1100;
    const splittersW = inspectorCollapsed
      ? WORKSPACE_SPLITTER_W
      : WORKSPACE_SPLITTER_W * 2;
    const edMax = Math.max(
      WORKSPACE_MIN_EDITOR_W,
      Math.min(
        WORKSPACE_MAX_EDITOR_W,
        safeContainerW -
          splittersW -
          WORKSPACE_MIN_PREVIEW_W -
          (inspectorCollapsed ? 0 : widths.inspectorW)
      )
    );
    const inspMax = Math.max(
      WORKSPACE_MIN_INSPECTOR_W,
      Math.min(
        WORKSPACE_MAX_INSPECTOR_W,
        safeContainerW - splittersW - WORKSPACE_MIN_PREVIEW_W - widths.editorW
      )
    );
    if (splitterEditorInspector) {
      splitterEditorInspector.setAttribute(
        "aria-valuemin",
        String(WORKSPACE_MIN_EDITOR_W)
      );
      splitterEditorInspector.setAttribute(
        "aria-valuemax",
        String(Math.round(edMax))
      );
      splitterEditorInspector.setAttribute(
        "aria-valuenow",
        String(widths.editorW)
      );
    }
    if (splitterInspectorPreview) {
      splitterInspectorPreview.setAttribute(
        "aria-valuemin",
        String(WORKSPACE_MIN_INSPECTOR_W)
      );
      splitterInspectorPreview.setAttribute(
        "aria-valuemax",
        String(Math.round(inspMax))
      );
      splitterInspectorPreview.setAttribute(
        "aria-valuenow",
        String(widths.inspectorW)
      );
    }
  }

  function applyWorkspaceWidths(
    nextWidths,
    { persist = false, priority = "editor", fitPreview = false } = {}
  ) {
    const containerW = writeGrid?.clientWidth || 0;
    const clamped = clampWorkspaceWidths(
      nextWidths,
      containerW,
      inspectorCollapsed,
      priority
    );
    workspaceWidths = clamped;
    if (writeGrid) {
      writeGrid.style.setProperty("--col-editor-w", `${clamped.editorW}px`);
      writeGrid.style.setProperty(
        "--col-inspector-w",
        `${clamped.inspectorW}px`
      );
    }
    syncSplitterAria(clamped, containerW);

    if (persist) {
      writeWorkspaceSplitWidths(clamped);
      const splittersW = inspectorCollapsed
        ? WORKSPACE_SPLITTER_W
        : WORKSPACE_SPLITTER_W * 2;
      const flexTotal =
        containerW > 0
          ? containerW -
            (inspectorCollapsed ? 0 : clamped.inspectorW) -
            splittersW
          : 0;
      if (flexTotal > 0) {
        const ratio = clampSplitRatio(clamped.editorW / flexTotal);
        state.editorSplitRatio = ratio;
        localStorage.setItem(STORAGE_SPLIT_RATIO_KEY, String(ratio));
        if (typeof api.set_editor_split_ratio === "function") {
          api.set_editor_split_ratio(ratio).catch(() => {});
        }
      }
    }

    if (fitPreview) {
      requestAnimationFrame(() => {
        preview.fitToViewport();
        if (state.writeMode === "pdf_regions") {
          pdfRegions.syncOverlayLayout?.();
        }
      });
    }
  }

  function resetWorkspaceWidths(persist = true) {
    state.editorSplitRatio = SPLIT_RATIO_DEFAULT;
    const defaults = computeDefaultWorkspaceWidths(writeGrid?.clientWidth || 0);
    applyWorkspaceWidths(defaults, { persist, priority: "editor", fitPreview: true });
    if (persist) {
      try {
        localStorage.setItem(
          STORAGE_SPLIT_RATIO_KEY,
          String(SPLIT_RATIO_DEFAULT)
        );
      } catch {
        // Ignore storage errors
      }
      if (typeof api.set_editor_split_ratio === "function") {
        api.set_editor_split_ratio(SPLIT_RATIO_DEFAULT).catch(() => {});
      }
    }
  }

  function applySplitRatio(ratio, persist = false) {
    const clamped = clampSplitRatio(ratio);
    state.editorSplitRatio = clamped;
    const defaults = computeDefaultWorkspaceWidths(writeGrid?.clientWidth || 0);
    applyWorkspaceWidths(defaults, {
      persist: false,
      priority: "editor",
      fitPreview: false,
    });
    if (persist) {
      localStorage.setItem(STORAGE_SPLIT_RATIO_KEY, String(clamped));
      if (typeof api.set_editor_split_ratio === "function") {
        api.set_editor_split_ratio(clamped).catch(() => {});
      }
    }
  }

  if (writeGrid && writeEditorPanel && writePreviewPanel) {
    let splitDrag = null;
    let splitFitRaf = null;

    const scheduleSplitFit = () => {
      if (splitFitRaf !== null) return;
      splitFitRaf = requestAnimationFrame(() => {
        splitFitRaf = null;
        preview.fitToViewport();
        if (state.writeMode === "pdf_regions") {
          pdfRegions.syncOverlayLayout?.();
        }
      });
    };

    const finishSplitDrag = (pointerId = null) => {
      if (!splitDrag) return;
      if (
        pointerId !== null &&
        pointerId !== undefined &&
        splitDrag.pointerId !== pointerId
      ) {
        return;
      }
      const { splitterEl, pointerId: activePointerId, kind } = splitDrag;
      try {
        if (splitterEl.hasPointerCapture?.(activePointerId)) {
          splitterEl.releasePointerCapture(activePointerId);
        }
      } catch {
        // Ignore release errors
      }
      splitDrag = null;
      splitterEl.classList.remove("is-dragging");
      document.body.classList.remove("is-col-resizing");
      if (splitFitRaf !== null) {
        cancelAnimationFrame(splitFitRaf);
        splitFitRaf = null;
      }
      applyWorkspaceWidths(workspaceWidths, {
        persist: true,
        priority: kind === "inspector-preview" ? "inspector" : "editor",
        fitPreview: true,
      });
    };

    const bindWorkspaceSplitter = (splitterEl, kind) => {
      if (!splitterEl) return;

      splitterEl.addEventListener("pointerdown", (e) => {
        if (e.button !== 0) return;
        if (kind === "inspector-preview" && inspectorCollapsed) return;
        const containerW = writeGrid.clientWidth || 0;
        if (containerW <= 0) return;
        e.preventDefault();
        const edRect = writeEditorPanel.getBoundingClientRect();
        const inspRect = writeControlsPanel
          ? writeControlsPanel.getBoundingClientRect()
          : { width: workspaceWidths?.inspectorW || WORKSPACE_DEFAULT_INSPECTOR_W };
        splitDrag = {
          kind,
          splitterEl,
          pointerId: e.pointerId,
          startX: e.clientX,
          startEditorW: edRect.width,
          startInspectorW: inspRect.width,
          containerW,
        };
        try {
          splitterEl.setPointerCapture?.(e.pointerId);
        } catch {
          // Ignore capture errors
        }
        splitterEl.classList.add("is-dragging");
        document.body.classList.add("is-col-resizing");
      });

      splitterEl.addEventListener("pointermove", (e) => {
        if (
          !splitDrag ||
          splitDrag.splitterEl !== splitterEl ||
          e.pointerId !== splitDrag.pointerId
        ) {
          return;
        }
        const dx = e.clientX - splitDrag.startX;
        if (splitDrag.kind === "editor-inspector") {
          applyWorkspaceWidths(
            {
              editorW: splitDrag.startEditorW + dx,
              inspectorW: splitDrag.startInspectorW,
            },
            { persist: false, priority: "editor", fitPreview: false }
          );
        } else {
          applyWorkspaceWidths(
            {
              editorW: splitDrag.startEditorW,
              inspectorW: splitDrag.startInspectorW + dx,
            },
            { persist: false, priority: "inspector", fitPreview: false }
          );
        }
        scheduleSplitFit();
      });

      splitterEl.addEventListener("pointerup", (e) =>
        finishSplitDrag(e.pointerId)
      );
      splitterEl.addEventListener("pointercancel", (e) =>
        finishSplitDrag(e.pointerId)
      );
      splitterEl.addEventListener("lostpointercapture", (e) =>
        finishSplitDrag(e.pointerId)
      );

      splitterEl.addEventListener("dblclick", (e) => {
        e.preventDefault();
        resetWorkspaceWidths(true);
      });

      splitterEl.addEventListener("keydown", (e) => {
        if (e.key === "Home" || e.key === "0") {
          e.preventDefault();
          resetWorkspaceWidths(true);
          return;
        }
        let delta = 0;
        if (e.key === "ArrowLeft") delta = -WORKSPACE_SPLITTER_STEP_PX;
        else if (e.key === "ArrowRight") delta = WORKSPACE_SPLITTER_STEP_PX;
        if (delta === 0) return;
        e.preventDefault();
        const cur =
          workspaceWidths ||
          computeDefaultWorkspaceWidths(writeGrid.clientWidth || 0);
        if (kind === "editor-inspector") {
          applyWorkspaceWidths(
            { editorW: cur.editorW + delta, inspectorW: cur.inspectorW },
            { persist: true, priority: "editor", fitPreview: true }
          );
        } else {
          applyWorkspaceWidths(
            { editorW: cur.editorW, inspectorW: cur.inspectorW + delta },
            { persist: true, priority: "inspector", fitPreview: true }
          );
        }
      });
    };

    bindWorkspaceSplitter(splitterEditorInspector, "editor-inspector");
    bindWorkspaceSplitter(splitterInspectorPreview, "inspector-preview");
    window.addEventListener("blur", () => finishSplitDrag());
    window.addEventListener("resize", () => {
      if (state.activeView === "write" && workspaceWidths) {
        applyWorkspaceWidths(workspaceWidths, {
          persist: false,
          priority: "editor",
          fitPreview: false,
        });
      }
    });
  }

  const { updateDropOverlayHint } = createDndHandlers({
    state,
    initRes,
    api,
    sheets,
    pdfRegions,
    editor,
    showToast,
    t,
    dropOverlay,
    dropOverlayHint,
    dndSplitZones,
    dndZoneFigure,
    dndZonePaper,
    dndZoneFigureTitle,
    dndZoneFigureDesc,
    dndZonePaperTitle,
    dndZonePaperDesc,
    writeEditorPanel,
    chooseAction: (title, message, options) =>
      chooseAction(title, message, { ...options, variant: "danger" }),
    DND_MAX_FILES,
    DND_MAX_BATCH_BYTES,
    DND_MAX_FILE_BYTES,
    DND_DEDUP_WINDOW_MS,
    DND_PROJECT_EXTS,
    DND_LAYOUT_EXTS,
    DND_DOCUMENT_EXTS,
    DND_IMAGE_EXTS,
    DND_MEDIA_EXTS,
    selectPaperPreset,
    updateCustomPaperLabel,
    markDirty,
    runPreview,
    openProjectFromPath,
    importDocumentFromPath,
    importDocumentFromBase64,
    renderFiguresStrip,
    confirmDiscardUnsavedChanges,
    applyLoadedProject,
  });

  function switchView(name) {
    if (!views[name]) return;
    if (quickPrefsOpen) {
      setQuickPrefsOpen(false);
    }
    if (recentProjectsOpen) {
      setRecentProjectsOpen(false);
    }
    if (missingPopoverOpen) {
      setMissingPopoverOpen(false);
    }
    editor.closeLatexPopover();
    state.activeView = name;
    updateDropOverlayHint();
    navButtons.forEach((btn) => {
      btn.classList.toggle("is-active", btn.dataset.nav === name);
    });
    Object.entries(views).forEach(([key, section]) => {
      section.classList.toggle("is-active", key === name);
    });
    if (name === "profiles" && state.activeProfile) {
      inspector.loadGlyphs(state.activeProfile);
    } else if (name === "sheets") {
      digitalCapture.reloadQueue();
    } else if (name === "write") {
      if (state.writeMode === "pdf_regions") {
        pdfRegions.refreshLabels();
      }
      requestAnimationFrame(() => preview.fitToViewport());
    }
  }

  // Event Wiring
  navButtons.forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.nav));
  });

  btnToggleSidebar?.addEventListener("click", () => {
    sidebarCollapsed = !sidebarCollapsed;
    writeSidebarCollapsed(sidebarCollapsed);
    syncSidebarUI();
    if (state.activeView === "write") {
      requestAnimationFrame(() => preview.fitToViewport());
      clearTimeout(sidebarResizeTimer);
      sidebarResizeTimer = setTimeout(() => {
        sidebarResizeTimer = null;
        if (state.activeView === "write") {
          preview.fitToViewport();
        }
      }, 180);
    }
  });

  btnToggleInspector?.addEventListener("click", () => {
    inspectorCollapsed = !inspectorCollapsed;
    writeInspectorCollapsed(inspectorCollapsed);
    syncInspectorToggleUI();
    applyWorkspaceWidths(workspaceWidths, {
      persist: false,
      priority: "editor",
      fitPreview: true,
    });
  });

  btnQuickPrefs?.addEventListener("click", () => {
    setQuickPrefsOpen(!quickPrefsOpen);
  });

  btnRecentProjects?.addEventListener("click", () => {
    setRecentProjectsOpen(!recentProjectsOpen);
  });

  btnClearRecentProjects?.addEventListener("click", async () => {
    if (typeof api.clear_recent_projects !== "function") return;
    const confirmed = await confirmDangerAction(
      t("recent.clearBtn"),
      t("recent.clearConfirm")
    );
    if (!confirmed) return;
    try {
      const res = await api.clear_recent_projects();
      if (!res?.ok) {
        showToast(formatBackendError(res, "common.error"), "error");
        return;
      }
      state.recentProjects = [];
      renderRecentProjectsList();
      showToast(t("recent.clearedToast"), "info");
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
    }
  });

  btnShortcutsHelp?.addEventListener("click", () => {
    if (isShortcutsModalOpen()) {
      closeShortcutsModal({ restoreFocus: true });
    } else {
      openShortcutsModal(btnShortcutsHelp);
    }
  });

  btnSettingsOpenShortcuts?.addEventListener("click", () => {
    openShortcutsModal(btnSettingsOpenShortcuts);
  });

  btnCloseShortcutsModal?.addEventListener("click", () => {
    closeShortcutsModal({ restoreFocus: true });
  });

  shortcutsModalEl?.addEventListener("click", (e) => {
    if (e.target === shortcutsModalEl) {
      closeShortcutsModal({ restoreFocus: true });
    }
  });

  btnOpenTemplates?.addEventListener("click", () => {
    if (isTemplatesModalOpen()) {
      closeTemplatesModal({ restoreFocus: true });
    } else {
      openTemplatesModal(btnOpenTemplates);
    }
  });

  btnCloseTemplatesModal?.addEventListener("click", () => {
    closeTemplatesModal({ restoreFocus: true });
  });

  templatesModalEl?.addEventListener("click", (e) => {
    if (e.target === templatesModalEl) {
      closeTemplatesModal({ restoreFocus: true });
    }
  });

  function jumpToCaptureMethod(method) {
    const isPrinted = method === "printed" || method === "sheets";
    btnSheetsMethodDigital?.classList.toggle("is-active", !isPrinted);
    btnSheetsMethodPrinted?.classList.toggle("is-active", isPrinted);
    if (state.activeView !== "sheets") {
      switchView("sheets");
    }
    const target = isPrinted ? sheetsPrintedWorkflowEl : digitalCapturePanelEl;
    requestAnimationFrame(() => {
      target?.scrollIntoView({ behavior: "smooth", block: "start" });
    });
  }

  btnProfilesGoDigital?.addEventListener("click", () => jumpToCaptureMethod("digital"));
  btnProfilesGoSheets?.addEventListener("click", () => jumpToCaptureMethod("printed"));
  btnSheetsMethodDigital?.addEventListener("click", () => jumpToCaptureMethod("digital"));
  btnSheetsMethodPrinted?.addEventListener("click", () => jumpToCaptureMethod("printed"));

  btnSheetsOpenProfiles?.addEventListener("click", () => {
    switchView("profiles");
  });

  window.addEventListener(
    "keydown",
    (e) => {
      if (e.isComposing) return;
      if (isTemplatesModalOpen()) {
        return;
      }
      if (isShortcutsModalOpen()) {
        if (isCtrlSlashShortcut(e) || isSecondaryShortcutsKey(e)) {
          e.preventDefault();
          e.stopImmediatePropagation();
          closeShortcutsModal({ restoreFocus: true });
          return;
        }
        return;
      }

      if (isCtrlSlashShortcut(e) || isSecondaryShortcutsKey(e)) {
        if (isAnyModalOpen()) return;
        e.preventDefault();
        e.stopImmediatePropagation();
        openShortcutsModal(
          document.activeElement && document.activeElement !== document.body
            ? document.activeElement
            : btnShortcutsHelp
        );
      }
    },
    true
  );

  document.addEventListener("pointerdown", (e) => {
    const target = e.target;
    if (
      quickPrefsOpen &&
      !quickPrefsPopover?.contains(target) &&
      !btnQuickPrefs?.contains(target)
    ) {
      setQuickPrefsOpen(false);
    }
    if (
      recentProjectsOpen &&
      !recentProjectsPopover?.contains(target) &&
      !btnRecentProjects?.contains(target)
    ) {
      setRecentProjectsOpen(false);
    }
    if (
      missingPopoverOpen &&
      !missingCharsPopoverEl?.contains(target) &&
      !previewMissingBadgeEl?.contains(target)
    ) {
      setMissingPopoverOpen(false);
    }
  });

  // Hydrate inspector accordion open/closed state BEFORE binding toggle listeners
  inspectorAccordions.forEach((detailsEl) => {
    const id = detailsEl.dataset.accordionId;
    if (id && Object.prototype.hasOwnProperty.call(accordionStates, id)) {
      detailsEl.open = Boolean(accordionStates[id]);
    }
  });
  inspectorAccordions.forEach((detailsEl) => {
    detailsEl.addEventListener("toggle", () => {
      const id = detailsEl.dataset.accordionId;
      if (!id || !Object.prototype.hasOwnProperty.call(accordionStates, id)) {
        return;
      }
      accordionStates[id] = Boolean(detailsEl.open);
      writeAccordionStates(accordionStates);
    });
  });

  topbarProfileSelect.addEventListener("change", () => {
    selectActiveProfile(topbarProfileSelect.value, true, { markProjectDirty: true });
  });

  btnOpenProject.addEventListener("click", handleOpenProject);
  btnSaveProject.addEventListener("click", handleSaveProject);
  btnSaveAsProject?.addEventListener("click", handleSaveProjectAs);
  btnImportDoc?.addEventListener("click", handleImportDocumentClick);
  btnExportPdf.addEventListener("click", handleExportPdf);
  btnExportPngs?.addEventListener("click", () =>
    projectIo.handleExportPngs(
      btnExportPngs,
      Boolean(chkExportTransparentPng?.checked)
    )
  );
  btnExportCbz?.addEventListener("click", () => handleExportCbz(btnExportCbz));
  btnModeContinuous?.addEventListener("click", () => {
    if (state.writeMode === "continuous") return;
    setWriteMode("continuous");
    markDirty();
    schedulePersistSessionPrefs();
  });
  btnModePdfRegions?.addEventListener("click", () => {
    if (state.writeMode === "pdf_regions") return;
    setWriteMode("pdf_regions");
    markDirty();
    schedulePersistSessionPrefs();
  });
  if (btnInsertFigure) {
    btnInsertFigure.addEventListener("click", handleInsertFigureClick);
  }

  // Forward formatting toolbar actions to active region textarea when in pdf_regions mode
  document.querySelectorAll(".hl-chip[data-hl]").forEach((btn) => {
    btn.addEventListener(
      "click",
      (e) => {
        if (state.writeMode !== "pdf_regions") return;
        e.stopImmediatePropagation();
        const hlColor = String(btn.dataset.hl || "amarelo").trim().toLowerCase();
        const openTag = hlColor === "amarelo" ? "[hl]" : `[hl=${hlColor}]`;
        pdfRegions.wrapSelection(openTag, "[/hl]");
      },
      true
    );
  });
  document.querySelectorAll(".format-chip[data-wrap]").forEach((btn) => {
    btn.addEventListener(
      "click",
      (e) => {
        if (state.writeMode !== "pdf_regions") return;
        e.stopImmediatePropagation();
        const tag = String(btn.dataset.wrap || "").trim().toLowerCase();
        if (tag === "u" || tag === "s") {
          pdfRegions.wrapSelection(`[${tag}]`, `[/${tag}]`);
        }
      },
      true
    );
  });
  document.querySelectorAll(".latex-chip[data-latex]").forEach((btn) => {
    btn.addEventListener(
      "click",
      (e) => {
        if (state.writeMode !== "pdf_regions") return;
        e.stopImmediatePropagation();
        editor.closeLatexPopover();
        pdfRegions.insertLatex(btn.dataset.latex);
      },
      true
    );
  });
  document.getElementById("select-latex-snippet")?.addEventListener(
    "change",
    (e) => {
      if (state.writeMode !== "pdf_regions") return;
      e.stopImmediatePropagation();
      const selEl = e.currentTarget;
      const kind = String(selEl.value || "").trim();
      selEl.value = "";
      editor.closeLatexPopover();
      if (kind) pdfRegions.insertLatex(kind);
    },
    true
  );
  document.querySelectorAll(".color-btn[data-color]").forEach((btn) => {
    btn.addEventListener(
      "click",
      (e) => {
        if (state.writeMode !== "pdf_regions") return;
        e.stopImmediatePropagation();
        if (pdfRegions.applyColor(btn.dataset.color)) {
          editor.syncColorUi(btn.dataset.color);
        }
      },
      true
    );
  });
  document.getElementById("btn-apply-hex")?.addEventListener(
    "click",
    (e) => {
      if (state.writeMode !== "pdf_regions") return;
      e.stopImmediatePropagation();
      const hexVal = document.getElementById("input-hex")?.value || "";
      if (pdfRegions.applyColor(hexVal)) {
        editor.syncColorUi(hexVal);
      }
    },
    true
  );

  document.getElementById("btn-empty-open-templates")?.addEventListener(
    "click",
    () => btnOpenTemplates?.click()
  );
  document.getElementById("btn-empty-load-pdf")?.addEventListener(
    "click",
    () => document.getElementById("btn-load-pdf-doc")?.click()
  );
  document.getElementById("btn-empty-detect-acroform")?.addEventListener(
    "click",
    () => document.getElementById("btn-detect-acroform")?.click()
  );
  document.getElementById("input-hex")?.addEventListener(
    "keydown",
    (e) => {
      if (state.writeMode !== "pdf_regions") return;
      if (e.key !== "Enter") return;
      e.preventDefault();
      e.stopImmediatePropagation();
      const hexVal = document.getElementById("input-hex")?.value || "";
      if (pdfRegions.applyColor(hexVal)) {
        editor.syncColorUi(hexVal);
      }
    },
    true
  );
  document.getElementById("btn-clear-colors")?.addEventListener(
    "click",
    (e) => {
      if (state.writeMode !== "pdf_regions") return;
      e.stopImmediatePropagation();
      pdfRegions.clearColors();
    },
    true
  );
  document.getElementById("btn-clean-ai")?.addEventListener(
    "click",
    async (e) => {
      if (state.writeMode !== "pdf_regions") return;
      e.stopImmediatePropagation();
      const plainText = pdfRegions.getPlainText();
      if (!plainText) return;
      try {
        const cleanLang = editorCleanLangSelect?.value || state.contentLanguage || "pt";
        const res = await api.clean_ai_text(
          plainText,
          Boolean(chkLatex.checked),
          cleanLang
        );
        if (!res?.ok) {
          showToast(formatBackendError(res, "common.error"), "error");
          return;
        }
        if (res.changed) {
          pdfRegions.replacePlainText(res.texto);
          showToast(t("toast.cleanedAi"), "success");
        } else {
          showToast(t("toast.cleanedAiNoChange"), "info");
        }
      } catch (err) {
        showToast(err?.message || t("common.error"), "error");
      }
    },
    true
  );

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

  selectContinuousPreset?.addEventListener("change", () => {
    const selectedName = selectContinuousPreset.value;
    if (btnDeleteContinuousPreset) {
      btnDeleteContinuousPreset.disabled = !selectedName;
    }
    if (!selectedName) return;
    const preset = state.continuousPresets.find((p) => p.name === selectedName);
    if (preset) {
      applyContinuousPreset(preset);
    }
  });

  btnSaveContinuousPreset?.addEventListener("click", async () => {
    if (typeof api.save_global_preset !== "function") return;
    const rawName = await promptInput({
      title: t("presets.promptTitle"),
      message: t("presets.promptMessage"),
      placeholder: t("presets.promptPlaceholder"),
      defaultValue: selectContinuousPreset?.value || "",
      confirmLabel: t("presets.saveBtn"),
      cancelLabel: t("common.cancel"),
    });
    if (!rawName) return;
    const presetLabel = selectPaperPreset.value;
    const paperObj = state.paperPresets.find((p) => p.label === presetLabel);
    const microRatio = sliderMicroVariation
      ? clampMicroVariation(Number.parseFloat(sliderMicroVariation.value) / 100)
      : 0.5;
    const payload = {
      name: rawName,
      papel_preset: presetLabel,
      paper_style: paperObj?.paper_style ?? null,
      pen_instrument: state.penInstrument,
      fold_mode: state.foldMode,
      finish_mode: state.finishMode,
      cor_padrao: editor.getDefaultColor(),
      escala: Number.parseFloat(sliderScale.value),
      espacamento: Number.parseFloat(sliderSpacing.value),
      ritmo_humano: Boolean(chkRitmo.checked),
      variacao_intensidade: microRatio,
      page_size: state.pageSizePreset,
      export_quality: state.exportQuality,
    };
    try {
      const res = await api.save_global_preset("continuous", payload);
      if (!res?.ok) {
        showToast(formatBackendError(res, "common.error"), "error");
        return;
      }
      state.continuousPresets = Array.isArray(res.presets) ? res.presets : [];
      renderContinuousPresetOptions(res.preset?.name || rawName);
      showToast(
        t("presets.savedToast", { name: res.preset?.name || rawName }),
        "success"
      );
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
    }
  });

  btnDeleteContinuousPreset?.addEventListener("click", async () => {
    const selectedName = selectContinuousPreset?.value;
    if (!selectedName || typeof api.delete_global_preset !== "function") return;
    const confirmed = await confirmDangerAction(
      t("presets.deleteTitle"),
      t("presets.deleteConfirm", { name: selectedName })
    );
    if (!confirmed) return;
    try {
      const res = await api.delete_global_preset("continuous", selectedName);
      if (!res?.ok) {
        showToast(formatBackendError(res, "common.error"), "error");
        return;
      }
      state.continuousPresets = Array.isArray(res.presets) ? res.presets : [];
      renderContinuousPresetOptions("");
      showToast(t("presets.deletedToast"), "info");
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
    }
  });

  selectPaperPreset.addEventListener("change", () => {
    syncPageSizeUI();
    markDirty();
    schedulePersistSessionPrefs();
    scheduleAutoPreview("control");
  });

  selectPenInstrument?.addEventListener("change", () => {
    state.penInstrument = selectPenInstrument.value || "ballpoint";
    markDirty();
    schedulePersistSessionPrefs();
    scheduleAutoPreview("control");
  });

  selectFoldMode?.addEventListener("change", () => {
    state.foldMode = selectFoldMode.value || "none";
    markDirty();
    schedulePersistSessionPrefs();
    scheduleAutoPreview("control");
  });

  selectFinishMode?.addEventListener("change", () => {
    state.finishMode = selectFinishMode.value || "clean";
    syncPhysicalArsenalUI();
    markDirty();
    schedulePersistSessionPrefs();
    scheduleAutoPreview("control");
  });

  selectPageSizePreset?.addEventListener("change", () => {
    applyNamedPageSizePreset(selectPageSizePreset.value);
    markDirty();
    scheduleAutoPreview("page_size");
  });

  function handleCustomPageDimChange() {
    const wCm = Number.parseFloat(inputPageWidthCm?.value || "");
    const hCm = Number.parseFloat(inputPageHeightCm?.value || "");
    if (!Number.isFinite(wCm) || !Number.isFinite(hCm)) {
      syncPageSizeUI();
      return;
    }
    const wMm = Math.min(600, Math.max(50, Math.round(wCm * 100) / 10));
    const hMm = Math.min(600, Math.max(50, Math.round(hCm * 100) / 10));
    state.pageSizePreset = "custom";
    state.pageWidthMm = wMm;
    state.pageHeightMm = hMm;
    state.pageOrientation = wMm > hMm ? "landscape" : "portrait";
    syncPageSizeUI();
    markDirty();
    scheduleAutoPreview("page_size");
  }

  inputPageWidthCm?.addEventListener("change", handleCustomPageDimChange);
  inputPageHeightCm?.addEventListener("change", handleCustomPageDimChange);

  btnPageOrientation?.addEventListener("click", () => {
    if (state.pageSizePreset === "original") {
      if (state.lastPdfPageMetrics) {
        state.pageWidthMm = state.lastPdfPageMetrics.width_mm;
        state.pageHeightMm = state.lastPdfPageMetrics.height_mm;
      }
      state.pageSizePreset = "custom";
    }
    const prevW = state.pageWidthMm;
    state.pageWidthMm = state.pageHeightMm;
    state.pageHeightMm = prevW;
    state.pageOrientation =
      state.pageOrientation === "landscape" ? "portrait" : "landscape";
    syncPageSizeUI();
    markDirty();
    scheduleAutoPreview("page_size");
  });

  selectPageFitMode?.addEventListener("change", () => {
    state.pageFitMode = selectPageFitMode.value || "contain";
    syncPageSizeUI();
    markDirty();
    scheduleAutoPreview("page_size");
  });

  selectExportQuality?.addEventListener("change", () => {
    state.exportQuality = selectExportQuality.value || "lossless";
    syncExportQualityUI();
    markDirty();
    schedulePersistSessionPrefs();
  });

  chkBookletMode?.addEventListener("change", () => {
    state.bookletMode = Boolean(chkBookletMode.checked);
    syncBookletUI();
    markDirty();
  });

  selectBookletDirection?.addEventListener("change", () => {
    state.bookletDirection = selectBookletDirection.value || "ltr";
    markDirty();
  });

  selectBookletSheet?.addEventListener("change", () => {
    state.bookletSheet = selectBookletSheet.value || "auto";
    markDirty();
  });

  selectBookletBlank?.addEventListener("change", () => {
    state.bookletBlankPosition =
      selectBookletBlank.value || "before_back_cover";
    markDirty();
  });

  chkBookletFoldGuide?.addEventListener("change", () => {
    state.bookletFoldGuide = Boolean(chkBookletFoldGuide.checked);
    markDirty();
  });

  selectScanScope?.addEventListener("change", () => {
    state.scanEffectScope = selectScanScope.value || "ink_only";
    syncExportQualityUI();
    markDirty();
    scheduleAutoPreview("control");
  });

  btnPickPaper.addEventListener("click", async () => {
    try {
      const res = await api.pick_paper_file();
      if (!res?.ok) {
        showToast(formatBackendError(res, "common.error"), "error");
        return;
      }
      if (!res.cancelled && res.path) {
        state.customPaperPath = res.path;
        selectPaperPreset.value = "Folha personalizada (PDF/Img)";
        updateCustomPaperLabel();
        syncPageSizeUI();
        markDirty();
        scheduleAutoPreview("control");
      }
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
    }
  });

  sliderScale.addEventListener("input", () => {
    valScale.textContent = Number.parseFloat(sliderScale.value).toFixed(2);
    markDirty();
    schedulePersistSessionPrefs();
    scheduleAutoPreview("control");
  });

  sliderSpacing.addEventListener("input", () => {
    valSpacing.textContent = Number.parseFloat(sliderSpacing.value).toFixed(2);
    markDirty();
    schedulePersistSessionPrefs();
    scheduleAutoPreview("control");
  });

  if (sliderMicroVariation) {
    sliderMicroVariation.addEventListener("input", () => {
      syncMicroVariationUI();
      markDirty();
      scheduleAutoPreview("control");
    });
  }

  [chkLatex, chkRitmo, chkCentralizar, chkPularPrimeiraLinha].forEach((chk) => {
    chk.addEventListener("change", () => {
      if (chk === chkRitmo) {
        syncMicroVariationUI();
      }
      markDirty();
      scheduleAutoPreview("control");
    });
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
      if (!res?.ok) showToast(formatBackendError(res, "common.error"), "error");
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
    }
  });

  btnOpenProfilesDir.addEventListener("click", async () => {
    try {
      const res = await api.open_profiles_folder();
      if (!res?.ok) showToast(formatBackendError(res, "common.error"), "error");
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
            res?.error || res?.error_code
              ? t("toast.shortcutError", { error: formatBackendError(res, "common.error") })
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
    btnUpdateAvailable.addEventListener("click", () =>
      updates.handleTopbarUpdateClick()
    );
  }
  if (btnDownloadUpdate) {
    btnDownloadUpdate.addEventListener("click", () => updates.startDownload());
  }
  if (btnApplyUpdate) {
    btnApplyUpdate.addEventListener("click", () => updates.applyStagedUpdate());
  }
  if (btnCancelUpdateDownload) {
    btnCancelUpdateDownload.addEventListener("click", () =>
      updates.cancelDownload()
    );
  }
  if (btnOpenReleasePage) {
    btnOpenReleasePage.addEventListener("click", () =>
      updates.openReleasePage()
    );
  }
  if (btnCheckUpdates) {
    btnCheckUpdates.addEventListener("click", () =>
      updates.runUpdateCheck(true)
    );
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
      if (isAnyModalOpen()) return;
      handleSaveProject();
    }
  });

  createShortcuts({
    getActiveView: () => state.activeView,
    getWriteMode: () => state.writeMode,
    isModalOpen: isAnyModalOpen,
    isPopoverOpen: () =>
      missingPopoverOpen ||
      quickPrefsOpen ||
      recentProjectsOpen ||
      Boolean(
        document.getElementById("latex-tray-popover") &&
          !document.getElementById("latex-tray-popover").classList.contains("is-hidden")
      ),
    closePopover: () => {
      if (missingPopoverOpen) {
        setMissingPopoverOpen(false, { restoreFocus: true });
      } else if (quickPrefsOpen) {
        setQuickPrefsOpen(false, { restoreFocus: true });
      } else if (recentProjectsOpen) {
        setRecentProjectsOpen(false, { restoreFocus: true });
      } else {
        editor.closeLatexPopover?.();
      }
    },
    openProject: handleOpenProject,
    saveAs: handleSaveProjectAs,
    exportPdf: () => btnExportPdf.click(),
    refreshPreview: () => {
      if (state.writeMode === "pdf_regions") {
        if (pdfRegions.hasDocument()) {
          pdfRegions.renderCurrentPagePreview({ forceFit: false });
        }
      } else {
        runPreview();
      }
    },
    zoomIn: () => preview.zoomIn(),
    zoomOut: () => preview.zoomOut(),
    fitPreview: () => preview.fitToViewport({ force: true }),
    duplicateRegion: () => pdfRegions.duplicateSelectedRegion(),
    nudgeRegion: (dx, dy) => pdfRegions.nudgeSelectedRegion(dx, dy),
    navigatePage: (delta) => {
      if (state.writeMode === "pdf_regions") {
        pdfRegions.goToRelativePage(delta);
      } else {
        document
          .getElementById(delta < 0 ? "btn-prev-page" : "btn-next-page")
          ?.click();
      }
    },
    clearRegionSelection: () => pdfRegions.clearSelectionOrComparison(),
  });

  // Initial state hydration
  const sessionPrefs = initRes.session_preferences || {};
  if (sessionPrefs.last_profile_id) {
    const matchedLast = findProfileByRef(sessionPrefs.last_profile_id);
    if (matchedLast) {
      state.activeProfile = matchedLast.caminho;
    }
  }
  if (sessionPrefs.last_pen_instrument) {
    state.penInstrument = sessionPrefs.last_pen_instrument;
  }
  if (sessionPrefs.last_fold_mode) {
    state.foldMode = sessionPrefs.last_fold_mode;
  }
  if (sessionPrefs.last_finish_mode) {
    state.finishMode = sessionPrefs.last_finish_mode;
  }
  if (sessionPrefs.last_export_quality) {
    state.exportQuality = sessionPrefs.last_export_quality;
  }
  if (Number.isFinite(Number(sessionPrefs.last_escala))) {
    const sc = Math.min(1.1, Math.max(0.35, Number(sessionPrefs.last_escala)));
    sliderScale.value = sc.toFixed(2);
    valScale.textContent = sc.toFixed(2);
  }
  if (Number.isFinite(Number(sessionPrefs.last_espacamento))) {
    const sp = Math.min(1.3, Math.max(0.6, Number(sessionPrefs.last_espacamento)));
    sliderSpacing.value = sp.toFixed(2);
    valSpacing.textContent = sp.toFixed(2);
  }

  chkRitmo.checked = Boolean(initRes.defaults?.ritmo_humano ?? true);
  setMicroVariationValue(initRes.defaults?.micro_variacao ?? 0.5);
  syncPhysicalArsenalUI();
  chkPularPrimeiraLinha.checked = Boolean(initRes.defaults?.pular_primeira_linha);
  sheets.setBaseDir(state.baseDir);
  syncProfileSelectors();
  await digitalCapture.reloadQueue({ jumpToIncomplete: true });

  const savedTheme = initRes.theme || localStorage.getItem(STORAGE_THEME_KEY) || "system";
  applyTheme(savedTheme, false);

  const savedSplitRatio =
    initRes.editor_split_ratio !== undefined &&
    initRes.editor_split_ratio !== null
      ? initRes.editor_split_ratio
      : localStorage.getItem(STORAGE_SPLIT_RATIO_KEY);
  state.editorSplitRatio = clampSplitRatio(savedSplitRatio);
  const savedWorkspaceWidths = readWorkspaceSplitWidths();
  if (savedWorkspaceWidths) {
    applyWorkspaceWidths(savedWorkspaceWidths, {
      persist: false,
      priority: "editor",
      fitPreview: false,
    });
  } else {
    applySplitRatio(savedSplitRatio, false);
  }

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

  const backendLang = initRes.language_configured ? initRes.language : null;
  const savedLang = normalizeLanguage(
    backendLang ||
      localStorage.getItem(STORAGE_LANG_KEY) ||
      detectBrowserLanguage() ||
      initRes.language ||
      getLanguage()
  );
  applyLanguage(savedLang, false);
  if (
    sessionPrefs.last_paper_preset &&
    state.paperPresets.some((p) => p.label === sessionPrefs.last_paper_preset)
  ) {
    selectPaperPreset.value = sessionPrefs.last_paper_preset;
  }
  if (sessionPrefs.last_write_mode === "pdf_regions") {
    setWriteMode("pdf_regions", { skipRender: true });
  }
  syncSidebarUI();
  syncInspectorToggleUI();
  updatePreviewPanHint();
  setDirtyState(false);
  updateVersionUI();

  hasBooted = true;
  const restoredDraft = await checkAndOfferAutosaveRecovery();
  if (!restoredDraft) {
    if (state.writeMode === "pdf_regions") {
      pdfRegions.activate();
    } else if (
      !state.currentProjectPath &&
      !state.dirty &&
      state.writeMode === "continuous" &&
      !editor.getPlainText().trim()
    ) {
      applyDemoBootText({ render: true });
    }
  }
  if (autosaveTimerId === null) {
    autosaveTimerId = setInterval(() => {
      runAutosaveDraft();
    }, AUTOSAVE_INTERVAL_MS);
  }

  await updates.loadCapabilities();
  await updates.syncDownloadStatus();

  setTimeout(() => {
    updates.runUpdateCheck(false);
  }, 0);
}

if (window.pywebview?.api) {
  initApp();
} else {
  window.addEventListener("pywebviewready", () => {
    initApp();
  });
}
