import { formatBackendError, t, translateRegionPreset } from "./i18n.js";
import { trapModalFocus } from "./modals.js";

const MIN_DRAW_W = 0.015;
const MIN_DRAW_H = 0.015;
const MIN_BOX_W = 0.02;
const MIN_BOX_H = 0.015;
const HISTORY_LIMIT = 100;
const CLICK_DESELECT_MAX_PX = 4;
const ACROFORM_DEDUP_IOU = 0.80;
const REPLICATE_DEDUP_IOU = 0.90;
const PREVIEW_DEBOUNCE_MS = 280;
const GLOBAL_PREVIEW_DEBOUNCE_MS = 240;
const ALL_HANDLES = ["nw", "n", "ne", "e", "se", "s", "sw", "w"];

function boxIoU(a, b) {
  const ix0 = Math.max(a.x, b.x);
  const iy0 = Math.max(a.y, b.y);
  const ix1 = Math.min(a.x + a.w, b.x + b.w);
  const iy1 = Math.min(a.y + a.h, b.y + b.h);
  const iw = Math.max(0, ix1 - ix0);
  const ih = Math.max(0, iy1 - iy0);
  const inter = iw * ih;
  if (inter <= 0) return 0;
  const union = a.w * a.h + b.w * b.h - inter;
  return union > 1e-12 ? inter / union : 0;
}

function parsePageRange(rawStr, totalPages, excludePage) {
  const text = String(rawStr || "").trim();
  if (!text) return { ok: false, pages: [] };
  const parts = text.split(",");
  const picked = new Set();
  for (const partRaw of parts) {
    const part = partRaw.trim();
    if (!part) return { ok: false, pages: [] };
    const rangeMatch = /^(\d+)\s*-\s*(\d+)$/.exec(part);
    if (rangeMatch) {
      const start = Number.parseInt(rangeMatch[1], 10);
      const end = Number.parseInt(rangeMatch[2], 10);
      if (start < 1 || end < 1 || start > end || end > totalPages) {
        return { ok: false, pages: [] };
      }
      for (let p = start; p <= end; p += 1) {
        const idx = p - 1;
        if (idx !== excludePage) picked.add(idx);
      }
      continue;
    }
    const singleMatch = /^(\d+)$/.exec(part);
    if (!singleMatch) return { ok: false, pages: [] };
    const p = Number.parseInt(singleMatch[1], 10);
    if (p < 1 || p > totalPages) return { ok: false, pages: [] };
    const idx = p - 1;
    if (idx !== excludePage) picked.add(idx);
  }
  return {
    ok: true,
    pages: Array.from(picked).sort((a, b) => a - b),
  };
}

function clamp(val, lo, hi) {
  return Math.min(hi, Math.max(lo, val));
}

function round6(val) {
  return Math.round(val * 1_000_000) / 1_000_000;
}

function normalizeHex(raw) {
  const s = String(raw || "").trim();
  const shortMatch = /^#?([0-9a-fA-F]{3})$/.exec(s);
  if (shortMatch) {
    const [r, g, b] = shortMatch[1].split("");
    return `#${r}${r}${g}${g}${b}${b}`.toUpperCase();
  }
  const fullMatch = /^#?([0-9a-fA-F]{6})$/.exec(s);
  if (fullMatch) {
    return `#${fullMatch[1].toUpperCase()}`;
  }
  return null;
}

const REGION_ALIGNS = new Set(["left", "center", "right"]);
const REGION_VALIGNS = new Set(["top", "middle", "bottom"]);
const REGION_BG_FILLS = new Set(["transparent", "white"]);
const REGION_BG_SHAPES = new Set(["rect", "rounded", "ellipse"]);

function normalizeRegionFromBackend(raw, fallbackId = "r_1") {
  const id = String(raw?.id || fallbackId).trim() || fallbackId;
  const label = String(raw?.label || id).trim().slice(0, 80) || id;
  const page = Math.max(0, Number.parseInt(raw?.page ?? 0, 10) || 0);
  const x = clamp(Number.parseFloat(raw?.x ?? 0) || 0, 0, 0.9999);
  const y = clamp(Number.parseFloat(raw?.y ?? 0) || 0, 0, 0.9999);
  const w = clamp(Number.parseFloat(raw?.w ?? 0.2) || 0.2, 0.0001, 1 - x);
  const h = clamp(Number.parseFloat(raw?.h ?? 0.1) || 0.1, 0.0001, 1 - y);
  const corHex = raw?.cor_hex ? normalizeHex(raw.cor_hex) : null;
  const escalaRaw = raw?.escala;
  const escala =
    escalaRaw !== null && escalaRaw !== undefined && String(escalaRaw).trim() !== ""
      ? Number.parseFloat(escalaRaw)
      : null;
  const lineRaw = raw?.espacamento_linha_mm;
  const espacamentoLinhaMm =
    lineRaw !== null && lineRaw !== undefined && String(lineRaw).trim() !== ""
      ? Number.parseFloat(lineRaw)
      : null;
  const alignRaw = String(raw?.align || "left").trim().toLowerCase();
  const valignRaw = String(raw?.valign || "top").trim().toLowerCase();
  const bgFillRaw = String(raw?.bg_fill || "transparent").trim().toLowerCase();
  const bgShapeRaw = String(raw?.bg_shape || "rect").trim().toLowerCase();
  const paddingPct = clamp(Number.parseFloat(raw?.padding_pct ?? 0) || 0, 0, 25);
  const rotationDeg = clamp(Number.parseFloat(raw?.rotation_deg ?? 0) || 0, -180, 180);
  const outlinePx = Math.round(clamp(Number.parseFloat(raw?.outline_px ?? 0) || 0, 0, 12));
  const outlineColor = normalizeHex(raw?.outline_color) || "#FFFFFF";

  return {
    id,
    label,
    page,
    x: round6(x),
    y: round6(y),
    w: round6(Math.min(w, 1 - x)),
    h: round6(Math.min(h, 1 - y)),
    text: String(raw?.text ?? "").replace(/\r\n?/g, "\n"),
    cor_hex: corHex,
    escala: Number.isFinite(escala) && escala > 0 ? escala : null,
    espacamento_linha_mm:
      Number.isFinite(espacamentoLinhaMm) && espacamentoLinhaMm > 0
        ? espacamentoLinhaMm
        : null,
    align: REGION_ALIGNS.has(alignRaw) ? alignRaw : "left",
    valign: REGION_VALIGNS.has(valignRaw) ? valignRaw : "top",
    bg_fill: REGION_BG_FILLS.has(bgFillRaw) ? bgFillRaw : "transparent",
    bg_shape: REGION_BG_SHAPES.has(bgShapeRaw) ? bgShapeRaw : "rect",
    padding_pct: Math.round(paddingPct * 100) / 100,
    rotation_deg: Math.round(rotationDeg * 100) / 100,
    outline_px: outlinePx,
    outline_color: outlineColor,
  };
}

function getBaseName(pathOrName) {
  return String(pathOrName || "").split(/[\\/]/).pop() || String(pathOrName || "");
}

function isEditableFocused() {
  const active = document.activeElement;
  if (!active) return false;
  const tag = String(active.tagName || "").toUpperCase();
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return true;
  return Boolean(active.isContentEditable);
}

export function createPdfRegionsEditor({
  elements,
  builtinRegionPresets = [],
  initialGlobalRegionPresets = [],
  api,
  preview,
  showToast,
  confirmAction = null,
  chooseAction = null,
  promptInput = null,
  onChange,
  onAutosaveMilestone = null,
  onPageMetrics = null,
  getRenderSettings,
  isModeActive,
  onInvalidHex = null,
  isAnyModalOpen = null,
  onRenderStateChange = null,
  onMissingCharsChanged = null,
  onExportMissingChars = null,
  runWithProgress = null,
}) {
  const {
    loadDocBtn,
    appendPagesBtn,
    undoBtn,
    redoBtn,
    detectAcroformBtn,
    replicateBtn,
    compareOriginalBtn,
    previewStageEl,
    replicateModalEl,
    replicateCloseBtn,
    replicateCancelBtn,
    replicateConfirmBtn,
    replicateSourceSelectEl,
    replicateTargetSelectEl,
    replicateCustomRangeWrapEl,
    replicateCustomRangeInputEl,
    replicateCopyTextChkEl,
    replicateErrorEl,
    pageOpsBarEl,
    movePagePrevBtn,
    movePageNextBtn,
    deletePageBtn,
    docNameEl,
    countBadgeEl,
    regionsListEl,
    regionsEmptyEl,
    detailCardEl,
    labelInputEl,
    duplicateBtn,
    deleteBtn,
    colorSelectEl,
    scaleInputEl,
    lineMmInputEl,
    alignSelectEl,
    valignSelectEl,
    bgFillSelectEl,
    overflowAlertEl,
    textInputEl,
    toggleOverlayBtn,
    overlayEl,
    exportBtn,
    exportSpritesBtn,
    thumbsRailEl,
    adjPanelEl,
    rotCcwBtn,
    rotCwBtn,
    rotBadgeEl,
    fitOverrideSelectEl,
    cropTopInputEl,
    cropBottomInputEl,
    cropLeftInputEl,
    cropRightInputEl,
    autoCleanBtn,
    whitePointSliderEl,
    whitePointValEl,
    blackPointSliderEl,
    blackPointValEl,
    grayscaleChkEl,
    despeckleChkEl,
    adjApplyAllBtn,
    adjResetBtn,
    autoFitBtn,
    presetSelectEl,
    applyPresetBtn,
    savePresetBtn,
    deletePresetBtn,
    bgShapeSelectEl,
    paddingInputEl,
    rotationInputEl,
    outlinePxInputEl,
    outlineColorInputEl,
    autofillScopeSelectEl,
    autofillDetectBtn,
    autofillPrepareBtn,
    autofillPasteBtn,
    autofillFitAllBtn,
    autofillBannerEl,
    autofillBannerStatusEl,
    autofillBannerCloseBtn,
    autofillBannerDirInputEl,
    autofillBannerCopyBtn,
    autofillBannerOpenDirBtn,
    autofillBannerTogglePromptBtn,
    autofillPromptPreviewEl,
    autofillModalEl,
    autofillModalCloseBtn,
    autofillModalCancelBtn,
    autofillLoadJsonBtn,
    autofillJsonTextareaEl,
    autofillJsonErrorEl,
    autofillApplyFitChkEl,
    autofillApplyBtn,
  } = elements;

  const DEFAULT_PAGE_ADJ = {
    rotation_deg: 0,
    fit_mode: null,
    crop_top: 0,
    crop_bottom: 0,
    crop_left: 0,
    crop_right: 0,
    white_point: 255,
    black_point: 0,
    grayscale: false,
    despeckle: false,
  };
  const THUMB_DRAG_MIME = "text/x-handwrite-page";

  function normalizeRegionPresetList(list) {
    if (!Array.isArray(list)) return [];
    const seenNames = new Set();
    const out = [];
    for (let idx = 0; idx < list.length; idx += 1) {
      const p = list[idx];
      if (!p || typeof p !== "object") continue;
      const name = String(p.name || p.id || `Preset ${idx + 1}`).trim().slice(0, 60);
      if (!name) continue;
      const key = name.toLowerCase();
      if (seenNames.has(key)) continue;
      seenNames.add(key);
      out.push({
        ...p,
        id: String(p.id || `p_${idx + 1}`),
        name,
        builtin: false,
      });
    }
    return out;
  }

  function mergeRegionPresets(globalList, projectList) {
    return normalizeRegionPresetList([
      ...(Array.isArray(globalList) ? globalList : []),
      ...(Array.isArray(projectList) ? projectList : []),
    ]);
  }

  let docInfo = null; // { name, path, is_pdf, page_count, has_mixed_sizes, pages }
  let currentPage = 0;
  let lastPageMetrics = null;
  let regions = [];
  let globalRegionPresets = normalizeRegionPresetList(initialGlobalRegionPresets);
  let customPresets = mergeRegionPresets(globalRegionPresets, []);
  let pageAdjustments = {};
  let thumbsSeq = 0;
  let lastThumbs = [];
  let draggedPageIdx = null;
  let selectedId = null;
  let showBoxes = true;
  let overflowIds = new Set();
  let nextRegionSeq = 1;
  let nextLabelSeq = 1;
  let activeInteraction = null;
  let draftEl = null;
  let previewTimer = null;
  let renderSeq = 0;
  let lastSelection = { start: 0, end: 0 };
  let isAutofillBusy = false;
  let stopAutofillFocusTrap = null;
  let stopReplicateFocusTrap = null;
  let autofillBusyAction = null;
  let isMutatingDoc = false;
  let isDetectingAcroform = false;
  let isComparingOriginal = false;
  let lastRenderedPageImage = null;
  let basePageImageCache = new Map();
  let preparedMapInfo = null;
  let undoStack = [];
  let redoStack = [];
  let pendingSliderSnapshot = null;

  function captureHistorySnapshot() {
    return JSON.parse(
      JSON.stringify({
        regions,
        pageAdjustments,
        selectedId,
      })
    );
  }

  function syncHistoryUi() {
    if (undoBtn) undoBtn.disabled = undoStack.length === 0;
    if (redoBtn) redoBtn.disabled = redoStack.length === 0;
  }

  function pushHistorySnapshot(snapshot) {
    if (!snapshot) return;
    undoStack.push(snapshot);
    if (undoStack.length > HISTORY_LIMIT) {
      undoStack.shift();
    }
    redoStack = [];
    syncHistoryUi();
  }

  function pushHistoryBeforeMutation() {
    pushHistorySnapshot(captureHistorySnapshot());
  }

  function clearHistory() {
    undoStack = [];
    redoStack = [];
    pendingSliderSnapshot = null;
    syncHistoryUi();
  }

  function applyHistorySnapshot(snapshot) {
    if (!snapshot) return;
    regions = Array.isArray(snapshot.regions)
      ? snapshot.regions.map((r, idx) =>
          normalizeRegionFromBackend(r, `r_${idx + 1}`)
        )
      : [];
    pageAdjustments = normalizeAdjMap(snapshot.pageAdjustments);
    selectedId =
      snapshot.selectedId && regions.some((r) => r.id === snapshot.selectedId)
        ? snapshot.selectedId
        : null;
    overflowIds = new Set(
      Array.from(overflowIds).filter((id) => regions.some((r) => r.id === id))
    );
    syncSequenceCounters();
    basePageImageCache.clear();
    if (isComparingOriginal) {
      setCompareOriginal(false, { restoreImage: false });
    }
    onChange?.();
    syncAllUi({ forceSyncInputs: true });
    schedulePreviewRender();
    refreshThumbnails();
  }

  function undo() {
    if (undoStack.length === 0) return false;
    const current = captureHistorySnapshot();
    const prev = undoStack.pop();
    redoStack.push(current);
    if (redoStack.length > HISTORY_LIMIT) {
      redoStack.shift();
    }
    syncHistoryUi();
    applyHistorySnapshot(prev);
    return true;
  }

  function redo() {
    if (redoStack.length === 0) return false;
    const current = captureHistorySnapshot();
    const next = redoStack.pop();
    undoStack.push(current);
    if (undoStack.length > HISTORY_LIMIT) {
      undoStack.shift();
    }
    syncHistoryUi();
    applyHistorySnapshot(next);
    return true;
  }

  function syncDocMutationUi() {
    const hasDoc = Boolean(docInfo);
    const total = docInfo?.page_count || 0;
    const hasAnyRegion = regions.length > 0;
    if (loadDocBtn) loadDocBtn.disabled = isMutatingDoc;
    if (appendPagesBtn) appendPagesBtn.disabled = isMutatingDoc || !hasDoc;
    if (movePagePrevBtn) {
      movePagePrevBtn.disabled = isMutatingDoc || !hasDoc || currentPage <= 0;
    }
    if (movePageNextBtn) {
      movePageNextBtn.disabled =
        isMutatingDoc || !hasDoc || currentPage >= total - 1;
    }
    if (deletePageBtn) {
      deletePageBtn.disabled = isMutatingDoc || !hasDoc || total <= 1;
    }
    if (detectAcroformBtn) {
      detectAcroformBtn.disabled =
        isMutatingDoc || isDetectingAcroform || !hasDoc || !docInfo?.is_pdf;
    }
    if (replicateBtn) {
      replicateBtn.disabled =
        isMutatingDoc || !hasDoc || total <= 1 || !hasAnyRegion;
    }
    if (compareOriginalBtn) {
      compareOriginalBtn.disabled = isMutatingDoc || !hasDoc;
      compareOriginalBtn.setAttribute(
        "aria-pressed",
        String(Boolean(isComparingOriginal))
      );
      compareOriginalBtn.classList.toggle("is-active", Boolean(isComparingOriginal));
    }
    syncHistoryUi();
  }

  async function runDocMutation(fn) {
    if (isMutatingDoc) return false;
    isMutatingDoc = true;
    syncDocMutationUi();
    syncAutofillUi();
    try {
      return await fn();
    } finally {
      isMutatingDoc = false;
      syncDocMutationUi();
      syncAutofillUi();
    }
  }

  function getStageHostEl() {
    return previewStageEl || overlayEl?.parentElement || null;
  }

  async function setCompareOriginal(nextState, { restoreImage = true } = {}) {
    const want = Boolean(nextState && docInfo && isModeActive?.());
    isComparingOriginal = want;
    const host = getStageHostEl();
    host?.classList.toggle("comparing-original", want);
    syncDocMutationUi();
    if (!docInfo || !isModeActive?.()) return;

    if (want) {
      const cacheKey = `${docInfo.path}::${currentPage}`;
      const cached = basePageImageCache.get(cacheKey);
      if (cached) {
        preview.setSingleImage(cached, {
          pageIndex: currentPage,
          totalPages: docInfo.page_count,
          forceFit: false,
        });
        return;
      }
      const a = api();
      if (!a || typeof a.get_pdf_regions_page !== "function") return;
      const settings = getRenderSettings?.() || {};
      try {
        const res = await a.get_pdf_regions_page(
          currentPage,
          120,
          null,
          settings.page_size_preset || "original",
          settings.page_width_mm ?? null,
          settings.page_height_mm ?? null,
          settings.page_orientation || "portrait",
          settings.page_fit_mode || "contain",
          pageAdjustments
        );
        if (!isComparingOriginal || !docInfo) return;
        if (res?.ok && res.page_image) {
          basePageImageCache.set(cacheKey, res.page_image);
          preview.setSingleImage(res.page_image, {
            pageIndex: currentPage,
            totalPages: docInfo.page_count,
            forceFit: false,
          });
        }
      } catch (_err) {
        // Keep current image on transient failure
      }
      return;
    }

    if (restoreImage && lastRenderedPageImage) {
      preview.setSingleImage(lastRenderedPageImage, {
        pageIndex: currentPage,
        totalPages: docInfo.page_count,
        forceFit: false,
      });
    }
  }

  function normalizePageAdj(raw) {
    if (!raw || typeof raw !== "object") return { ...DEFAULT_PAGE_ADJ };
    const rotRaw = Number.parseInt(raw.rotation_deg ?? 0, 10) || 0;
    const rotNorm = ((rotRaw % 360) + 360) % 360;
    const rot = [0, 90, 180, 270].includes(rotNorm) ? rotNorm : 0;
    const fitRaw = raw.fit_mode ? String(raw.fit_mode).trim().toLowerCase() : "";
    const fitMode = ["contain", "cover", "stretch"].includes(fitRaw) ? fitRaw : null;
    let ct = clamp(Number.parseFloat(raw.crop_top ?? 0) || 0, 0, 0.45);
    let cb = clamp(Number.parseFloat(raw.crop_bottom ?? 0) || 0, 0, 0.45);
    let cl = clamp(Number.parseFloat(raw.crop_left ?? 0) || 0, 0, 0.45);
    let cr = clamp(Number.parseFloat(raw.crop_right ?? 0) || 0, 0, 0.45);
    if (ct + cb >= 0.9) {
      const s = 0.89 / (ct + cb);
      ct *= s;
      cb *= s;
    }
    if (cl + cr >= 0.9) {
      const s = 0.89 / (cl + cr);
      cl *= s;
      cr *= s;
    }
    const wp = Math.round(clamp(Number.parseFloat(raw.white_point ?? 255) || 255, 180, 255));
    let bp = Math.round(clamp(Number.parseFloat(raw.black_point ?? 0) || 0, 0, 120));
    if (bp >= wp - 20) bp = Math.max(0, wp - 21);
    return {
      rotation_deg: rot,
      fit_mode: fitMode,
      crop_top: Math.round(ct * 10000) / 10000,
      crop_bottom: Math.round(cb * 10000) / 10000,
      crop_left: Math.round(cl * 10000) / 10000,
      crop_right: Math.round(cr * 10000) / 10000,
      white_point: wp,
      black_point: bp,
      grayscale: Boolean(raw.grayscale),
      despeckle: Boolean(raw.despeckle),
    };
  }

  function isAdjActive(adj) {
    if (!adj) return false;
    const n = normalizePageAdj(adj);
    return (
      n.rotation_deg !== 0 ||
      n.fit_mode !== null ||
      n.crop_top > 0 ||
      n.crop_bottom > 0 ||
      n.crop_left > 0 ||
      n.crop_right > 0 ||
      n.white_point < 255 ||
      n.black_point > 0 ||
      n.grayscale ||
      n.despeckle
    );
  }

  function getPageAdj(pageIdx = currentPage) {
    return normalizePageAdj(pageAdjustments[String(pageIdx)]);
  }

  function setPageAdj(pageIdx, nextAdj) {
    const norm = normalizePageAdj(nextAdj);
    const key = String(pageIdx);
    if (isAdjActive(norm)) {
      pageAdjustments[key] = norm;
    } else {
      delete pageAdjustments[key];
    }
  }

  function normalizeAdjMap(rawMap) {
    const out = {};
    if (!rawMap || typeof rawMap !== "object") return out;
    for (const [k, v] of Object.entries(rawMap)) {
      const idx = Number.parseInt(k, 10);
      if (!Number.isInteger(idx) || idx < 0) continue;
      const norm = normalizePageAdj(v);
      if (isAdjActive(norm)) {
        out[String(idx)] = norm;
      }
    }
    return out;
  }

  function remapAdjAfterMove(fromIdx, toIdx) {
    const next = {};
    for (const [k, v] of Object.entries(pageAdjustments)) {
      const idx = Number.parseInt(k, 10);
      if (!Number.isInteger(idx) || idx < 0) continue;
      let target = idx;
      if (idx === fromIdx) {
        target = toIdx;
      } else if (fromIdx < toIdx && idx > fromIdx && idx <= toIdx) {
        target = idx - 1;
      } else if (fromIdx > toIdx && idx >= toIdx && idx < fromIdx) {
        target = idx + 1;
      }
      next[String(target)] = v;
    }
    pageAdjustments = next;
  }

  function remapAdjAfterDelete(delIdx) {
    const next = {};
    for (const [k, v] of Object.entries(pageAdjustments)) {
      const idx = Number.parseInt(k, 10);
      if (!Number.isInteger(idx) || idx < 0 || idx === delIdx) continue;
      next[String(idx > delIdx ? idx - 1 : idx)] = v;
    }
    pageAdjustments = next;
  }

  function syncAdjustmentsUi() {
    const hasDoc = Boolean(docInfo);
    adjPanelEl?.classList.toggle("is-hidden", !hasDoc);
    if (!hasDoc) return;
    const adj = getPageAdj(currentPage);
    if (rotBadgeEl) rotBadgeEl.textContent = `${adj.rotation_deg}°`;
    if (fitOverrideSelectEl) fitOverrideSelectEl.value = adj.fit_mode || "";
    if (cropTopInputEl) cropTopInputEl.value = String(Math.round(adj.crop_top * 100));
    if (cropBottomInputEl) cropBottomInputEl.value = String(Math.round(adj.crop_bottom * 100));
    if (cropLeftInputEl) cropLeftInputEl.value = String(Math.round(adj.crop_left * 100));
    if (cropRightInputEl) cropRightInputEl.value = String(Math.round(adj.crop_right * 100));
    if (whitePointSliderEl) whitePointSliderEl.value = String(adj.white_point);
    if (whitePointValEl) whitePointValEl.textContent = String(adj.white_point);
    if (blackPointSliderEl) blackPointSliderEl.value = String(adj.black_point);
    if (blackPointValEl) blackPointValEl.textContent = String(adj.black_point);
    if (grayscaleChkEl) grayscaleChkEl.checked = Boolean(adj.grayscale);
    if (despeckleChkEl) despeckleChkEl.checked = Boolean(adj.despeckle);
  }

  function renderThumbnailsRail() {
    if (!thumbsRailEl) return;
    const active = Boolean(isModeActive?.() && docInfo && docInfo.page_count > 0);
    thumbsRailEl.classList.toggle("is-hidden", !active);
    if (!active) {
      thumbsRailEl.replaceChildren();
      return;
    }

    const total = docInfo.page_count;
    const frag = document.createDocumentFragment();
    for (let pIdx = 0; pIdx < total; pIdx += 1) {
      const card = document.createElement("div");
      card.className = "thumb-card";
      if (pIdx === currentPage) card.classList.add("is-active");
      card.setAttribute("role", "listitem");
      card.setAttribute("draggable", total > 1 ? "true" : "false");
      card.setAttribute("aria-label", t("thumbs.pageAria", { page: pIdx + 1 }));
      card.title = total > 1 ? t("thumbs.dragHint") : t("thumbs.pageAria", { page: pIdx + 1 });
      card.dataset.pageIndex = String(pIdx);

      const thumbData = lastThumbs.find((item) => item.page_index === pIdx);
      if (thumbData?.data_url) {
        const img = document.createElement("img");
        img.className = "thumb-card-img";
        img.src = thumbData.data_url;
        img.alt = t("thumbs.pageAria", { page: pIdx + 1 });
        img.draggable = false;
        card.appendChild(img);
      } else {
        const ph = document.createElement("div");
        ph.className = "thumb-card-img";
        card.appendChild(ph);
      }

      const badges = document.createElement("div");
      badges.className = "thumb-card-badges";
      const regCount = getPageRegions(pIdx).length;
      if (regCount > 0) {
        const b = document.createElement("span");
        b.className = "thumb-badge";
        b.textContent = String(regCount);
        b.title = t("thumbs.regionsBadge", { count: regCount });
        badges.appendChild(b);
      }
      if (isAdjActive(pageAdjustments[String(pIdx)])) {
        const ba = document.createElement("span");
        ba.className = "thumb-badge is-adj";
        ba.textContent = "✦";
        ba.title = t("thumbs.adjustedBadge");
        badges.appendChild(ba);
      }
      if (badges.childNodes.length > 0) {
        card.appendChild(badges);
      }

      const label = document.createElement("span");
      label.className = "thumb-card-label";
      label.textContent = String(pIdx + 1);
      card.appendChild(label);

      card.addEventListener("click", () => {
        if (pIdx !== currentPage) goToPage(pIdx);
      });

      card.addEventListener("dragstart", (e) => {
        if (total <= 1) {
          e.preventDefault();
          return;
        }
        draggedPageIdx = pIdx;
        card.classList.add("is-dragging");
        try {
          e.dataTransfer.effectAllowed = "move";
          e.dataTransfer.setData(THUMB_DRAG_MIME, String(pIdx));
        } catch (_err) {
          // ignore
        }
        e.stopPropagation();
      });

      card.addEventListener("dragend", () => {
        draggedPageIdx = null;
        card.classList.remove("is-dragging");
        for (const el of thumbsRailEl.querySelectorAll(".is-drop-target")) {
          el.classList.remove("is-drop-target");
        }
      });

      card.addEventListener("dragover", (e) => {
        const types = Array.from(e.dataTransfer?.types || []);
        if (!types.includes(THUMB_DRAG_MIME) && draggedPageIdx === null) return;
        e.preventDefault();
        e.stopPropagation();
        if (e.dataTransfer) e.dataTransfer.dropEffect = "move";
        if (draggedPageIdx !== null && draggedPageIdx !== pIdx) {
          card.classList.add("is-drop-target");
        }
      });

      card.addEventListener("dragleave", () => {
        card.classList.remove("is-drop-target");
      });

      card.addEventListener("drop", (e) => {
        const types = Array.from(e.dataTransfer?.types || []);
        if (!types.includes(THUMB_DRAG_MIME) && draggedPageIdx === null) return;
        e.preventDefault();
        e.stopPropagation();
        card.classList.remove("is-drop-target");
        let fromIdx = draggedPageIdx;
        if (fromIdx === null) {
          const raw = e.dataTransfer?.getData(THUMB_DRAG_MIME);
          const parsed = Number.parseInt(raw, 10);
          if (Number.isInteger(parsed)) fromIdx = parsed;
        }
        draggedPageIdx = null;
        if (fromIdx !== null && fromIdx !== pIdx) {
          movePageTo(fromIdx, pIdx);
        }
      });

      frag.appendChild(card);
    }
    thumbsRailEl.replaceChildren(frag);
  }

  async function refreshThumbnails(pageIndices = null) {
    const a = api();
    if (!a || !docInfo || typeof a.get_pdf_regions_thumbnails !== "function") {
      lastThumbs = [];
      renderThumbnailsRail();
      return;
    }
    if (!isModeActive?.()) {
      renderThumbnailsRail();
      return;
    }
    const reqId = ++thumbsSeq;
    const isPartial = Array.isArray(pageIndices) && pageIndices.length > 0;
    try {
      const res = isPartial
        ? await a.get_pdf_regions_thumbnails(160, pageAdjustments, pageIndices)
        : await a.get_pdf_regions_thumbnails(160, pageAdjustments);
      if (reqId !== thumbsSeq) return;
      if (res?.ok && Array.isArray(res.thumbnails)) {
        if (
          isPartial &&
          lastThumbs.length === docInfo.page_count
        ) {
          for (const thumb of res.thumbnails) {
            lastThumbs[thumb.page_index] = thumb;
          }
        } else if (isPartial && lastThumbs.length > 0) {
          const thumbsByPage = new Map(
            lastThumbs.map((thumb) => [thumb.page_index, thumb])
          );
          for (const thumb of res.thumbnails) {
            thumbsByPage.set(thumb.page_index, thumb);
          }
          lastThumbs = Array.from(thumbsByPage.values()).sort(
            (left, right) => left.page_index - right.page_index
          );
        } else {
          lastThumbs = res.thumbnails;
        }
        renderThumbnailsRail();
      }
    } catch (_err) {
      // keep existing rail gracefully
    }
  }

  function hasOpenModal() {
    if (isAnyModalOpen?.()) return true;
    for (const id of [
      "modal-confirm",
      "modal-prompt-input",
      "modal-new-profile",
      "modal-digital-pad",
      "modal-autofill-json",
      "replicate-regions-modal",
    ]) {
      const el = document.getElementById(id);
      if (el && !el.classList.contains("is-hidden")) return true;
    }
    return false;
  }

  function syncSequenceCounters() {
    let maxR = 0;
    let maxQ = 0;
    for (const r of regions) {
      const mR = /^r_(\d+)$/.exec(r.id);
      if (mR) maxR = Math.max(maxR, Number.parseInt(mR[1], 10));
      const mQ = /^Q(\d+)$/i.exec(r.label);
      if (mQ) maxQ = Math.max(maxQ, Number.parseInt(mQ[1], 10));
    }
    nextRegionSeq = Math.max(nextRegionSeq, maxR + 1);
    nextLabelSeq = Math.max(nextLabelSeq, maxQ + 1);
  }

  function makeUniqueId() {
    let candidate = `r_${nextRegionSeq++}`;
    const existing = new Set(regions.map((r) => r.id));
    while (existing.has(candidate)) {
      candidate = `r_${nextRegionSeq++}`;
    }
    return candidate;
  }

  function makeNextLabel() {
    const existing = new Set(regions.map((r) => r.label.toLowerCase()));
    let candidate = `Q${nextLabelSeq++}`;
    while (existing.has(candidate.toLowerCase())) {
      candidate = `Q${nextLabelSeq++}`;
    }
    return candidate;
  }

  function getSelectedRegion() {
    if (!selectedId) return null;
    return regions.find((r) => r.id === selectedId) || null;
  }

  function getPageRegions(pageIdx = currentPage) {
    return regions.filter((r) => r.page === pageIdx);
  }

  function updateDocLabel() {
    if (docNameEl) {
      if (docInfo?.name) {
        docNameEl.textContent = docInfo.name;
        docNameEl.title = docInfo.path || docInfo.name;
      } else {
        docNameEl.textContent = t("regions.noDoc");
        docNameEl.title = "";
      }
    }
    const hasDoc = Boolean(docInfo);
    const total = docInfo?.page_count || 0;
    appendPagesBtn?.classList.toggle("is-hidden", !hasDoc);
    pageOpsBarEl?.classList.toggle("is-hidden", !hasDoc);
    if (movePagePrevBtn) movePagePrevBtn.disabled = isMutatingDoc || !hasDoc || currentPage <= 0;
    if (movePageNextBtn)
      movePageNextBtn.disabled = isMutatingDoc || !hasDoc || currentPage >= total - 1;
    if (deletePageBtn) deletePageBtn.disabled = isMutatingDoc || !hasDoc || total <= 1;
    syncDocMutationUi();
  }

  function emitPageMetrics(widthMm = null, heightMm = null) {
    if (widthMm !== null && heightMm !== null) {
      lastPageMetrics = {
        width_mm: Number(widthMm),
        height_mm: Number(heightMm),
        has_mixed_sizes: Boolean(docInfo?.has_mixed_sizes),
      };
    } else if (docInfo?.pages && docInfo.pages[currentPage]) {
      const p = docInfo.pages[currentPage];
      lastPageMetrics = {
        width_mm: Number(p.width_mm ?? (p.width_pt * 25.4) / 72),
        height_mm: Number(p.height_mm ?? (p.height_pt * 25.4) / 72),
        has_mixed_sizes: Boolean(docInfo?.has_mixed_sizes),
      };
    } else if (!docInfo) {
      lastPageMetrics = null;
    }
    onPageMetrics?.(lastPageMetrics);
  }

  function updateToggleOverlayButton() {
    if (!toggleOverlayBtn) return;
    toggleOverlayBtn.textContent = showBoxes
      ? t("regions.toggleBoxesHide")
      : t("regions.toggleBoxesShow");
    toggleOverlayBtn.classList.toggle("is-active", showBoxes);
  }

  function syncOverlayVisibility() {
    if (!overlayEl) return;
    const active = Boolean(isModeActive?.() && docInfo && showBoxes);
    overlayEl.classList.toggle("is-hidden", !active);
    updateToggleOverlayButton();
  }

  function renderDetailCard({ forceSyncInputs = false } = {}) {
    const reg = getSelectedRegion();
    if (!detailCardEl) return;
    if (!reg || reg.page !== currentPage) {
      detailCardEl.classList.add("is-hidden");
      return;
    }
    detailCardEl.classList.remove("is-hidden");
    if (labelInputEl && (forceSyncInputs || document.activeElement !== labelInputEl)) {
      labelInputEl.value = reg.label;
    }
    if (colorSelectEl) {
      const val = reg.cor_hex || "";
      if (val && !Array.from(colorSelectEl.options).some((o) => o.value === val)) {
        const opt = document.createElement("option");
        opt.value = val;
        opt.textContent = val;
        colorSelectEl.appendChild(opt);
      }
      colorSelectEl.value = val;
    }
    if (scaleInputEl && (forceSyncInputs || document.activeElement !== scaleInputEl)) {
      scaleInputEl.value = reg.escala !== null ? String(reg.escala) : "";
    }
    if (lineMmInputEl && (forceSyncInputs || document.activeElement !== lineMmInputEl)) {
      lineMmInputEl.value =
        reg.espacamento_linha_mm !== null ? String(reg.espacamento_linha_mm) : "";
    }
    if (alignSelectEl) {
      alignSelectEl.value = reg.align || "left";
    }
    if (valignSelectEl) {
      valignSelectEl.value = reg.valign || "top";
    }
    if (bgFillSelectEl) {
      bgFillSelectEl.value = reg.bg_fill || "transparent";
    }
    if (bgShapeSelectEl) {
      bgShapeSelectEl.value = reg.bg_shape || "rect";
    }
    if (paddingInputEl && (forceSyncInputs || document.activeElement !== paddingInputEl)) {
      paddingInputEl.value = String(reg.padding_pct ?? 0);
    }
    if (rotationInputEl && (forceSyncInputs || document.activeElement !== rotationInputEl)) {
      rotationInputEl.value = String(reg.rotation_deg ?? 0);
    }
    if (outlinePxInputEl && (forceSyncInputs || document.activeElement !== outlinePxInputEl)) {
      outlinePxInputEl.value = String(reg.outline_px ?? 0);
    }
    if (outlineColorInputEl && (forceSyncInputs || document.activeElement !== outlineColorInputEl)) {
      outlineColorInputEl.value = (reg.outline_color || "#FFFFFF").toLowerCase();
    }
    renderPresetOptions();
    if (textInputEl && (forceSyncInputs || document.activeElement !== textInputEl)) {
      textInputEl.value = reg.text;
    }
    if (overflowAlertEl) {
      overflowAlertEl.classList.toggle("is-hidden", !overflowIds.has(reg.id));
    }
  }

  function renderRegionsList() {
    if (!regionsListEl || !regionsEmptyEl || !countBadgeEl) return;
    const pageRegs = getPageRegions(currentPage);
    countBadgeEl.textContent = String(pageRegs.length);
    regionsListEl.replaceChildren();
    regionsEmptyEl.classList.toggle("is-hidden", !docInfo || pageRegs.length > 0);

    for (const reg of pageRegs) {
      const item = document.createElement("div");
      item.className = "region-item";
      item.dataset.regionId = reg.id;
      if (reg.id === selectedId) item.classList.add("is-selected");
      if (overflowIds.has(reg.id)) item.classList.add("has-overflow");

      const mainBtn = document.createElement("button");
      mainBtn.type = "button";
      mainBtn.className = "region-item-main";
      mainBtn.addEventListener("click", () => {
        selectedId = reg.id;
        renderRegionsList();
        renderOverlayBoxes();
        renderDetailCard();
      });

      const titleSpan = document.createElement("span");
      titleSpan.className = "region-item-label";
      titleSpan.textContent = reg.label;
      mainBtn.appendChild(titleSpan);

      if (reg.id && reg.id !== reg.label) {
        const idChip = document.createElement("span");
        idChip.className = "region-item-id";
        idChip.textContent = reg.id;
        mainBtn.appendChild(idChip);
      }

      const snippetSpan = document.createElement("span");
      snippetSpan.className = "region-item-snippet";
      const cleanSnippet = reg.text.replace(/\s+/g, " ").trim();
      snippetSpan.textContent = cleanSnippet
        ? cleanSnippet.slice(0, 32)
        : t("regions.emptyTextTag");
      mainBtn.appendChild(snippetSpan);

      item.appendChild(mainBtn);

      if (overflowIds.has(reg.id)) {
        const badge = document.createElement("span");
        badge.className = "region-overflow-badge";
        badge.textContent = t("regions.overflowBadge");
        badge.title = t("regions.overflowAlert");
        item.appendChild(badge);
      }

      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "region-item-delete";
      delBtn.textContent = "×";
      delBtn.title = t("regions.deleteTitle");
      delBtn.setAttribute("aria-label", t("regions.deleteTitle"));
      delBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        deleteRegionById(reg.id);
      });
      item.appendChild(delBtn);

      regionsListEl.appendChild(item);
    }
  }

  function renderOverlayBoxes() {
    if (!overlayEl) return;
    syncOverlayVisibility();
    overlayEl.replaceChildren();
    if (!isModeActive?.() || !docInfo || !showBoxes) {
      return;
    }

    const pageRegs = getPageRegions(currentPage);
    for (const reg of pageRegs) {
      const box = document.createElement("div");
      box.className = "region-box";
      box.dataset.regionId = reg.id;
      if (reg.id === selectedId) box.classList.add("is-selected");
      if (overflowIds.has(reg.id)) box.classList.add("has-overflow");
      box.style.left = `${reg.x * 100}%`;
      box.style.top = `${reg.y * 100}%`;
      box.style.width = `${reg.w * 100}%`;
      box.style.height = `${reg.h * 100}%`;
      if (reg.bg_shape === "ellipse") box.classList.add("is-shape-ellipse");
      if (reg.bg_shape === "rounded") box.classList.add("is-shape-rounded");
      const rotDeg = Number(reg.rotation_deg) || 0;
      if (Math.abs(rotDeg) >= 0.01) {
        box.style.transform = `rotate(${rotDeg}deg)`;
        box.style.transformOrigin = "center center";
      }

      const lbl = document.createElement("span");
      lbl.className = "region-box-label";
      const idSpan = document.createElement("span");
      idSpan.className = "region-box-id";
      idSpan.textContent = reg.id;
      lbl.appendChild(idSpan);
      if (reg.label && reg.label !== reg.id) {
        lbl.appendChild(document.createTextNode(` · ${reg.label}`));
      }
      if (overflowIds.has(reg.id)) {
        lbl.appendChild(document.createTextNode(` · ${t("regions.overflowBadge")}`));
      }
      box.appendChild(lbl);

      for (const dir of ALL_HANDLES) {
        const handle = document.createElement("div");
        handle.className = `region-handle is-${dir}`;
        handle.dataset.handle = dir;
        handle.dataset.regionId = reg.id;
        box.appendChild(handle);
      }

      const rotHandle = document.createElement("div");
      rotHandle.className = "region-rotate-handle";
      rotHandle.dataset.regionId = reg.id;
      rotHandle.title = t("regions.rotateHandleTitle");
      rotHandle.setAttribute("aria-label", t("regions.rotateHandleTitle"));
      box.appendChild(rotHandle);

      overlayEl.appendChild(box);
    }
  }

  function syncAutofillUi() {
    const hasDoc = Boolean(docInfo);
    const hasRegions = regions.length > 0;
    const busy = isAutofillBusy || isMutatingDoc;
    if (autofillScopeSelectEl) {
      autofillScopeSelectEl.disabled = !hasDoc || busy;
    }
    if (autofillDetectBtn) {
      autofillDetectBtn.disabled = !hasDoc || busy;
      autofillDetectBtn.textContent =
        isAutofillBusy && autofillBusyAction === "detect"
          ? t("autofill.detectingBtn")
          : t("autofill.detectBtn");
    }
    if (autofillPrepareBtn) {
      autofillPrepareBtn.disabled = !hasDoc || !hasRegions || busy;
      autofillPrepareBtn.textContent =
        isAutofillBusy && autofillBusyAction === "prepare"
          ? t("autofill.preparingBtn")
          : t("autofill.prepareBtn");
    }
    if (autofillPasteBtn) {
      autofillPasteBtn.disabled = !hasDoc || !hasRegions || busy;
    }
    if (autofillFitAllBtn) {
      autofillFitAllBtn.disabled = !hasDoc || !hasRegions || busy;
      autofillFitAllBtn.textContent =
        isAutofillBusy && autofillBusyAction === "fit_all"
          ? t("autofill.fittingAllBtn")
          : t("autofill.fitAllBtn");
    }

    if (autofillApplyBtn) {
      autofillApplyBtn.disabled = !hasDoc || !hasRegions || isAutofillBusy;
      autofillApplyBtn.textContent =
        isAutofillBusy && autofillBusyAction === "apply"
          ? t("autofill.applyingBtn")
          : t("autofill.applyBtn");
    }
    if (autofillLoadJsonBtn) autofillLoadJsonBtn.disabled = isAutofillBusy;
    if (autofillModalCloseBtn) autofillModalCloseBtn.disabled = isAutofillBusy;
    if (autofillModalCancelBtn) autofillModalCancelBtn.disabled = isAutofillBusy;
    if (autofillJsonTextareaEl) autofillJsonTextareaEl.disabled = isAutofillBusy;
    if (autofillApplyFitChkEl) autofillApplyFitChkEl.disabled = isAutofillBusy;

    if (autofillBannerEl) {
      const showBanner = Boolean(hasDoc && preparedMapInfo);
      autofillBannerEl.classList.toggle("is-hidden", !showBanner);
      if (showBanner && preparedMapInfo) {
        if (autofillBannerStatusEl) {
          autofillBannerStatusEl.textContent = preparedMapInfo.copied
            ? t("autofill.bannerTitleCopied", {
                images: preparedMapInfo.imagesCount,
                count: preparedMapInfo.idsCount,
              })
            : t("autofill.bannerTitleManual", {
                images: preparedMapInfo.imagesCount,
                count: preparedMapInfo.idsCount,
              });
        }
        if (autofillBannerDirInputEl) {
          autofillBannerDirInputEl.value = preparedMapInfo.annotated_dir || "";
          autofillBannerDirInputEl.title = preparedMapInfo.annotated_dir || "";
        }
        if (autofillPromptPreviewEl) {
          autofillPromptPreviewEl.value = preparedMapInfo.prompt_text || "";
          autofillPromptPreviewEl.classList.toggle(
            "is-hidden",
            !preparedMapInfo.promptExpanded
          );
        }
        if (autofillBannerTogglePromptBtn) {
          autofillBannerTogglePromptBtn.textContent = preparedMapInfo.promptExpanded
            ? t("autofill.bannerTogglePromptHide")
            : t("autofill.bannerTogglePromptShow");
        }
      }
    }
  }

  function syncAllUi(options = {}) {
    updateDocLabel();
    renderRegionsList();
    renderOverlayBoxes();
    renderDetailCard(options);
    syncAdjustmentsUi();
    syncAutofillUi();
    renderThumbnailsRail();
  }

  function schedulePreviewRender() {
    clearTimeout(previewTimer);
    if (!docInfo || !isModeActive?.()) return;
    previewTimer = setTimeout(() => {
      previewTimer = null;
      renderCurrentPagePreview({ forceFit: false, showOverlay: false });
    }, PREVIEW_DEBOUNCE_MS);
  }

  function scheduleGlobalAutoPreview({ forceFit = false } = {}) {
    clearTimeout(previewTimer);
    if (!docInfo || !isModeActive?.()) return;
    previewTimer = setTimeout(() => {
      previewTimer = null;
      renderCurrentPagePreview({ forceFit, showOverlay: false });
    }, GLOBAL_PREVIEW_DEBOUNCE_MS);
  }

  function deleteRegionById(regId) {
    const idx = regions.findIndex((r) => r.id === regId);
    if (idx < 0) return;
    pushHistoryBeforeMutation();
    const removed = regions[idx];
    regions.splice(idx, 1);
    overflowIds.delete(regId);
    if (selectedId === regId) {
      const samePage = getPageRegions(currentPage);
      selectedId = samePage.length > 0 ? samePage[samePage.length - 1].id : null;
    }
    onChange?.();
    syncAllUi();
    schedulePreviewRender();
    showToast(
      t("regions.deletedToast", { label: removed?.label || regId }),
      "info",
      {
        durationMs: 6000,
        actionLabel: t("regions.undoAction"),
        onAction: () => {
          undo();
        },
      }
    );
  }

  function duplicateSelectedRegion() {
    const reg = getSelectedRegion();
    if (!reg) return;
    pushHistoryBeforeMutation();
    const offset = 0.025;
    const nx = clamp(reg.x + offset, 0, Math.max(0, 1 - reg.w));
    const ny = clamp(reg.y + offset, 0, Math.max(0, 1 - reg.h));
    const copy = {
      ...reg,
      id: makeUniqueId(),
      label: makeNextLabel(),
      x: round6(nx),
      y: round6(ny),
      w: round6(Math.min(reg.w, 1 - nx)),
      h: round6(Math.min(reg.h, 1 - ny)),
    };
    regions.push(copy);
    selectedId = copy.id;
    onChange?.();
    syncAllUi();
    schedulePreviewRender();
  }

  function nudgeSelectedRegion(dx, dy) {
    const reg = getSelectedRegion();
    if (!docInfo || !reg || reg.page !== currentPage || activeInteraction) {
      return false;
    }
    const rect = overlayEl?.getBoundingClientRect();
    if (!rect || rect.width <= 0 || rect.height <= 0) return false;
    const nextX = round6(
      clamp(reg.x + dx / rect.width, 0, Math.max(0, 1 - reg.w))
    );
    const nextY = round6(
      clamp(reg.y + dy / rect.height, 0, Math.max(0, 1 - reg.h))
    );
    if (nextX === reg.x && nextY === reg.y) return false;
    pushHistoryBeforeMutation();
    reg.x = nextX;
    reg.y = nextY;
    onChange?.();
    syncAllUi();
    schedulePreviewRender();
    return true;
  }

  function clearSelectionOrComparison() {
    if (isComparingOriginal) {
      setCompareOriginal(false);
      return true;
    }
    if (!selectedId) return false;
    selectedId = null;
    renderRegionsList();
    renderOverlayBoxes();
    renderDetailCard();
    return true;
  }

  function toNormalizedPoint(e) {
    const rect = overlayEl.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) {
      return { x: 0, y: 0 };
    }
    return {
      x: clamp((e.clientX - rect.left) / rect.width, 0, 1),
      y: clamp((e.clientY - rect.top) / rect.height, 0, 1),
    };
  }

  function finishInteraction(pointerId = null) {
    if (!activeInteraction) return;
    if (
      pointerId !== null &&
      pointerId !== undefined &&
      activeInteraction.pointerId !== pointerId
    ) {
      return;
    }
    const state = activeInteraction;
    activeInteraction = null;
    try {
      if (overlayEl.hasPointerCapture?.(state.pointerId)) {
        overlayEl.releasePointerCapture(state.pointerId);
      }
    } catch {
      // Ignore release errors
    }

    if (state.mode === "draw") {
      if (draftEl) {
        draftEl.remove();
        draftEl = null;
      }
      const dragPx = Math.hypot(
        (state.lastClientX ?? state.startClientX ?? 0) - (state.startClientX ?? 0),
        (state.lastClientY ?? state.startClientY ?? 0) - (state.startClientY ?? 0)
      );
      if (dragPx < CLICK_DESELECT_MAX_PX) {
        if (selectedId !== null) {
          selectedId = null;
          renderRegionsList();
          renderOverlayBoxes();
          renderDetailCard();
        }
        return;
      }
      const x0 = Math.min(state.startX, state.curX);
      const y0 = Math.min(state.startY, state.curY);
      const w = Math.abs(state.curX - state.startX);
      const h = Math.abs(state.curY - state.startY);
      if (w >= MIN_DRAW_W && h >= MIN_DRAW_H) {
        pushHistoryBeforeMutation();
        const created = normalizeRegionFromBackend(
          {
            id: makeUniqueId(),
            label: makeNextLabel(),
            page: currentPage,
            x: x0,
            y: y0,
            w,
            h,
            text: "",
            cor_hex: null,
            escala: null,
            espacamento_linha_mm: null,
          },
          "r_1"
        );
        regions.push(created);
        selectedId = created.id;
        onChange?.();
        syncAllUi();
        if (textInputEl) {
          textInputEl.focus();
        }
      }
      return;
    }

    if (state.moved) {
      if (state.beforeSnapshot) {
        pushHistorySnapshot(state.beforeSnapshot);
      }
      onChange?.();
      syncAllUi({ forceSyncInputs: true });
      schedulePreviewRender();
    }
  }

  function bindOverlayEvents() {
    if (!overlayEl) return;

    overlayEl.addEventListener("pointerdown", (e) => {
      if (preview?.isSpacePanActive?.()) return;
      if (e.button !== 0 || !isModeActive?.() || !docInfo || !showBoxes) return;
      if (isComparingOriginal) return;
      e.preventDefault();
      e.stopPropagation();

      const pt = toNormalizedPoint(e);
      const rotHandleEl = e.target.closest?.(".region-rotate-handle");
      if (rotHandleEl && rotHandleEl.dataset.regionId) {
        const reg = regions.find((r) => r.id === rotHandleEl.dataset.regionId);
        if (!reg) return;
        selectedId = reg.id;
        const rect = overlayEl.getBoundingClientRect();
        const centerX = rect.left + (reg.x + reg.w / 2) * rect.width;
        const centerY = rect.top + (reg.y + reg.h / 2) * rect.height;
        const startAngle =
          (Math.atan2(e.clientY - centerY, e.clientX - centerX) * 180) / Math.PI;
        activeInteraction = {
          mode: "rotate",
          pointerId: e.pointerId,
          regionId: reg.id,
          centerX,
          centerY,
          startAngle,
          origRotation: Number(reg.rotation_deg) || 0,
          beforeSnapshot: captureHistorySnapshot(),
          moved: false,
        };
        try {
          overlayEl.setPointerCapture?.(e.pointerId);
        } catch {
          // Ignore capture errors
        }
        return;
      }

      const handleEl = e.target.closest?.(".region-handle");
      if (handleEl && handleEl.dataset.regionId) {
        const reg = regions.find((r) => r.id === handleEl.dataset.regionId);
        if (!reg) return;
        const beforeSnapshot = captureHistorySnapshot();
        selectedId = reg.id;
        renderRegionsList();
        renderOverlayBoxes();
        renderDetailCard();
        const rect = overlayEl.getBoundingClientRect();
        activeInteraction = {
          mode: "resize",
          pointerId: e.pointerId,
          regionId: reg.id,
          handle: handleEl.dataset.handle,
          startX: pt.x,
          startY: pt.y,
          startClientX: e.clientX,
          startClientY: e.clientY,
          overlayW: Math.max(1, rect.width),
          overlayH: Math.max(1, rect.height),
          origRect: { x: reg.x, y: reg.y, w: reg.w, h: reg.h },
          origRotation: Number(reg.rotation_deg) || 0,
          beforeSnapshot,
          moved: false,
        };
        try {
          overlayEl.setPointerCapture?.(e.pointerId);
        } catch {
          // Ignore capture errors
        }
        return;
      }

      const boxEl = e.target.closest?.(".region-box");
      if (boxEl && boxEl.dataset.regionId) {
        const reg = regions.find((r) => r.id === boxEl.dataset.regionId);
        if (!reg) return;
        const beforeSnapshot = captureHistorySnapshot();
        selectedId = reg.id;
        renderRegionsList();
        renderOverlayBoxes();
        renderDetailCard();
        activeInteraction = {
          mode: "move",
          pointerId: e.pointerId,
          regionId: reg.id,
          startX: pt.x,
          startY: pt.y,
          origRect: { x: reg.x, y: reg.y, w: reg.w, h: reg.h },
          beforeSnapshot,
          moved: false,
        };
        try {
          overlayEl.setPointerCapture?.(e.pointerId);
        } catch {
          // Ignore capture errors
        }
        return;
      }

      // Start drawing a new region (or deselect if pointerup is a short click)
      draftEl = document.createElement("div");
      draftEl.className = "region-draft-box";
      draftEl.style.left = `${pt.x * 100}%`;
      draftEl.style.top = `${pt.y * 100}%`;
      draftEl.style.width = "0%";
      draftEl.style.height = "0%";
      overlayEl.appendChild(draftEl);

      activeInteraction = {
        mode: "draw",
        pointerId: e.pointerId,
        startX: pt.x,
        startY: pt.y,
        curX: pt.x,
        curY: pt.y,
        startClientX: e.clientX,
        startClientY: e.clientY,
        lastClientX: e.clientX,
        lastClientY: e.clientY,
      };
      try {
        overlayEl.setPointerCapture?.(e.pointerId);
      } catch {
        // Ignore capture errors
      }
    });

    overlayEl.addEventListener("pointermove", (e) => {
      if (!activeInteraction || e.pointerId !== activeInteraction.pointerId) return;
      const pt = toNormalizedPoint(e);

      if (activeInteraction.mode === "draw") {
        activeInteraction.curX = pt.x;
        activeInteraction.curY = pt.y;
        activeInteraction.lastClientX = e.clientX;
        activeInteraction.lastClientY = e.clientY;
        if (draftEl) {
          const x0 = Math.min(activeInteraction.startX, pt.x);
          const y0 = Math.min(activeInteraction.startY, pt.y);
          const w = Math.abs(pt.x - activeInteraction.startX);
          const h = Math.abs(pt.y - activeInteraction.startY);
          draftEl.style.left = `${x0 * 100}%`;
          draftEl.style.top = `${y0 * 100}%`;
          draftEl.style.width = `${w * 100}%`;
          draftEl.style.height = `${h * 100}%`;
        }
        return;
      }

      const reg = regions.find((r) => r.id === activeInteraction.regionId);
      if (!reg) return;

      if (activeInteraction.mode === "rotate") {
        const curAngle =
          (Math.atan2(
            e.clientY - activeInteraction.centerY,
            e.clientX - activeInteraction.centerX
          ) *
            180) /
          Math.PI;
        let nextRot = activeInteraction.origRotation + (curAngle - activeInteraction.startAngle);
        while (nextRot > 180) nextRot -= 360;
        while (nextRot < -180) nextRot += 360;
        if (e.shiftKey) {
          nextRot = Math.round(nextRot / 15) * 15;
        }
        nextRot = Math.round(clamp(nextRot, -180, 180) * 100) / 100;
        if (Math.abs(nextRot - activeInteraction.origRotation) > 0.05) {
          activeInteraction.moved = true;
        }
        reg.rotation_deg = nextRot;
        const boxEl = overlayEl.querySelector(`.region-box[data-region-id="${reg.id}"]`);
        if (boxEl) {
          boxEl.style.transform = Math.abs(nextRot) >= 0.01 ? `rotate(${nextRot}deg)` : "";
          boxEl.style.transformOrigin = "center center";
        }
        if (rotationInputEl) {
          rotationInputEl.value = String(nextRot);
        }
        return;
      }

      const dx = pt.x - activeInteraction.startX;
      const dy = pt.y - activeInteraction.startY;
      if (Math.abs(dx) > 0.001 || Math.abs(dy) > 0.001) {
        activeInteraction.moved = true;
      }

      const o = activeInteraction.origRect;
      if (activeInteraction.mode === "move") {
        reg.x = round6(clamp(o.x + dx, 0, Math.max(0, 1 - o.w)));
        reg.y = round6(clamp(o.y + dy, 0, Math.max(0, 1 - o.h)));
        const boxEl = overlayEl.querySelector(`.region-box[data-region-id="${reg.id}"]`);
        if (boxEl) {
          boxEl.style.left = `${reg.x * 100}%`;
          boxEl.style.top = `${reg.y * 100}%`;
        }
        return;
      }

      if (activeInteraction.mode === "resize") {
        const h = activeInteraction.handle;
        const rotDeg = activeInteraction.origRotation || 0;
        if (Math.abs(rotDeg) < 0.01) {
          let x0 = o.x;
          let y0 = o.y;
          let x1 = o.x + o.w;
          let y1 = o.y + o.h;
          if (h.includes("w")) x0 = clamp(pt.x, 0, x1 - MIN_BOX_W);
          if (h.includes("e")) x1 = clamp(pt.x, x0 + MIN_BOX_W, 1);
          if (h.includes("n")) y0 = clamp(pt.y, 0, y1 - MIN_BOX_H);
          if (h.includes("s")) y1 = clamp(pt.y, y0 + MIN_BOX_H, 1);

          reg.x = round6(x0);
          reg.y = round6(y0);
          reg.w = round6(Math.max(MIN_BOX_W, x1 - x0));
          reg.h = round6(Math.max(MIN_BOX_H, y1 - y0));
        } else {
          // Project pointer delta in overlay pixel space onto rotated local axes (u, v)
          // so the opposite edge/corner stays anchored without skew on non-square pages.
          const ovW = activeInteraction.overlayW;
          const ovH = activeInteraction.overlayH;
          const dxPx = (pt.x - activeInteraction.startX) * ovW;
          const dyPx = (pt.y - activeInteraction.startY) * ovH;
          const rad = (rotDeg * Math.PI) / 180;
          const cosT = Math.cos(rad);
          const sinT = Math.sin(rad);
          const ux = cosT;
          const uy = sinT;
          const vx = -sinT;
          const vy = cosT;

          const projU = dxPx * ux + dyPx * uy;
          const projV = dxPx * vx + dyPx * vy;

          const origWpx = o.w * ovW;
          const origHpx = o.h * ovH;
          const minWpx = MIN_BOX_W * ovW;
          const minHpx = MIN_BOX_H * ovH;

          let sx = 0;
          let sy = 0;
          let dWpx = 0;
          let dHpx = 0;
          if (h.includes("e")) {
            sx = 1;
            dWpx = projU;
          } else if (h.includes("w")) {
            sx = -1;
            dWpx = -projU;
          }
          if (h.includes("s")) {
            sy = 1;
            dHpx = projV;
          } else if (h.includes("n")) {
            sy = -1;
            dHpx = -projV;
          }

          const newWpx = Math.max(minWpx, origWpx + dWpx);
          const newHpx = Math.max(minHpx, origHpx + dHpx);
          const effDw = newWpx - origWpx;
          const effDh = newHpx - origHpx;

          const origCxPx = (o.x + o.w / 2) * ovW;
          const origCyPx = (o.y + o.h / 2) * ovH;
          const shiftU = (sx * effDw) / 2;
          const shiftV = (sy * effDh) / 2;
          const newCxPx = origCxPx + shiftU * ux + shiftV * vx;
          const newCyPx = origCyPx + shiftU * uy + shiftV * vy;

          const nw = clamp(newWpx / ovW, MIN_BOX_W, 1);
          const nh = clamp(newHpx / ovH, MIN_BOX_H, 1);
          const nx = clamp(newCxPx / ovW - nw / 2, 0, Math.max(0, 1 - nw));
          const ny = clamp(newCyPx / ovH - nh / 2, 0, Math.max(0, 1 - nh));

          reg.x = round6(nx);
          reg.y = round6(ny);
          reg.w = round6(nw);
          reg.h = round6(nh);
        }

        const boxEl = overlayEl.querySelector(`.region-box[data-region-id="${reg.id}"]`);
        if (boxEl) {
          boxEl.style.left = `${reg.x * 100}%`;
          boxEl.style.top = `${reg.y * 100}%`;
          boxEl.style.width = `${reg.w * 100}%`;
          boxEl.style.height = `${reg.h * 100}%`;
        }
      }
    });

    overlayEl.addEventListener("pointerup", (e) => finishInteraction(e.pointerId));
    overlayEl.addEventListener("pointercancel", (e) => finishInteraction(e.pointerId));
    overlayEl.addEventListener("lostpointercapture", (e) =>
      finishInteraction(e.pointerId)
    );
    window.addEventListener("blur", () => finishInteraction());
  }

  function buildDocInfoFromMeta(doc) {
    return {
      name: doc.name,
      path: doc.path,
      is_pdf: Boolean(doc.is_pdf),
      page_count: Number(doc.page_count || 1),
      has_mixed_sizes: Boolean(doc.has_mixed_sizes),
      pages: Array.isArray(doc.pages) ? doc.pages : [],
    };
  }

  async function applyLoadedDocumentResponse(
    res,
    { keepRegions = false, targetPage = 0 } = {}
  ) {
    clearTimeout(previewTimer);
    previewTimer = null;
    renderSeq += 1;
    preview.setLoading(false);
    basePageImageCache.clear();
    isComparingOriginal = false;
    getStageHostEl()?.classList.remove("comparing-original");
    lastRenderedPageImage = res.page_image || null;
    docInfo = buildDocInfoFromMeta(res.document);
    currentPage = clamp(Number(targetPage) || 0, 0, Math.max(0, docInfo.page_count - 1));
    overflowIds = new Set();
    if (!keepRegions) {
      regions = [];
      pageAdjustments = {};
      selectedId = null;
      nextRegionSeq = 1;
      nextLabelSeq = 1;
      preparedMapInfo = null;
      clearHistory();
      closeJsonModal();
    } else {
      const samePage = getPageRegions(currentPage);
      selectedId = samePage.length > 0 ? samePage[0].id : null;
    }
    syncAllUi({ forceSyncInputs: true });
    emitPageMetrics();
    refreshThumbnails();
    if (!isModeActive?.()) return;
    const settings = getRenderSettings?.() || {};
    const usingTargetSize =
      settings.page_size_preset && settings.page_size_preset !== "original";
    const hasCurrentAdj = isAdjActive(pageAdjustments[String(currentPage)]);
    if (!usingTargetSize && !hasCurrentAdj && res.page_image) {
      basePageImageCache.set(`${docInfo.path}::${currentPage}`, res.page_image);
      preview.setSingleImage(res.page_image, {
        pageIndex: currentPage,
        totalPages: docInfo.page_count,
        forceFit: true,
      });
    }
    if (
      usingTargetSize ||
      hasCurrentAdj ||
      (keepRegions && getPageRegions(currentPage).some((r) => r.text.trim()))
    ) {
      await renderCurrentPagePreview({ forceFit: true });
    }
  }

  async function askReplaceOrAppend() {
    if (!docInfo) return "replace";
    const message =
      regions.length > 0
        ? t("regions.replaceDocMessage", { count: regions.length })
        : t("regions.replaceDocNoRegionsMessage", {
            name: docInfo.name || "PDF",
            pages: docInfo.page_count || 1,
          });
    if (typeof chooseAction === "function") {
      return chooseAction(
        t("regions.replaceDocTitle"),
        message,
        {
          replaceLabel: t("regions.replaceDocBtn"),
          appendLabel: t("regions.appendAtEndBtn"),
          cancelLabel: t("common.cancel"),
        }
      );
    }
    if (typeof confirmAction === "function") {
      const ok = await confirmAction(
        t("regions.replaceDocTitle"),
        message,
        {
          confirmLabel: t("regions.replaceDocBtn"),
          cancelLabel: t("common.cancel"),
          variant: "danger",
        }
      );
      return ok ? "replace" : "cancel";
    }
    return "replace";
  }

  async function _doAppendDocumentsFromPaths(paths) {
    const a = api();
    if (!a || typeof a.append_pdf_regions_documents !== "function") return false;
    try {
      const res = await a.append_pdf_regions_documents(paths);
      if (res?.cancelled) return false;
      if (!res?.ok || !res.document) {
        showToast(formatBackendError(res, "common.error"), "error");
        return false;
      }
      const nextIdx = Number.isInteger(res.added_start_page)
        ? res.added_start_page
        : Math.max(0, (res.document.page_count || 1) - 1);
      await applyLoadedDocumentResponse(res, {
        keepRegions: true,
        targetPage: nextIdx,
      });
      onChange?.();
      showToast(
        t("regions.pagesAppendedToast", { pages: res.document.page_count }),
        "success"
      );
      return true;
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
      return false;
    }
  }

  async function _doAppendDocumentsFromBase64(files) {
    const a = api();
    if (!a || typeof a.append_pdf_regions_documents_base64 !== "function") return false;
    try {
      const res = await a.append_pdf_regions_documents_base64(files);
      if (res?.cancelled) return false;
      if (!res?.ok || !res.document) {
        showToast(formatBackendError(res, "common.error"), "error");
        return false;
      }
      const nextIdx = Number.isInteger(res.added_start_page)
        ? res.added_start_page
        : Math.max(0, (res.document.page_count || 1) - 1);
      await applyLoadedDocumentResponse(res, {
        keepRegions: true,
        targetPage: nextIdx,
      });
      onChange?.();
      showToast(
        t("regions.pagesAppendedToast", { pages: res.document.page_count }),
        "success"
      );
      return true;
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
      return false;
    }
  }

  async function loadDocumentFromDialog() {
    if (isMutatingDoc) return false;
    const choice = await askReplaceOrAppend();
    if (choice === "cancel") return false;
    if (choice === "append") return appendDocumentsFromDialog();
    return runDocMutation(async () => {
      const a = api();
      if (!a) return false;
      const loadFn =
        typeof a.load_pdf_regions_documents === "function"
          ? () => a.load_pdf_regions_documents()
          : typeof a.load_pdf_regions_document === "function"
            ? () => a.load_pdf_regions_document()
            : null;
      if (!loadFn) return false;
      try {
        const res = await loadFn();
        if (res?.cancelled) return false;
        if (!res?.ok || !res.document) {
          showToast(formatBackendError(res, "common.error"), "error");
          return false;
        }
        await applyLoadedDocumentResponse(res, { keepRegions: false });
        onChange?.();
        showToast(
          t("toast.pdfDocLoaded", {
            name: res.document.name,
            pages: res.document.page_count,
          }),
          "success"
        );
        return true;
      } catch (err) {
        showToast(err?.message || t("common.error"), "error");
        return false;
      }
    });
  }

  async function loadDocumentsFromPaths(paths) {
    if (isMutatingDoc) return false;
    if (!Array.isArray(paths) || paths.length === 0) return false;
    if (paths.length === 1) return loadDocumentFromPath(paths[0]);
    const choice = await askReplaceOrAppend();
    if (choice === "cancel") return false;
    return runDocMutation(async () => {
      if (choice === "append") {
        return _doAppendDocumentsFromPaths(paths);
      }
      const a = api();
      if (!a) return false;
      if (typeof a.load_pdf_regions_documents !== "function") {
        return _doLoadDocumentFromPath(paths[0]);
      }
      try {
        const res = await a.load_pdf_regions_documents(paths);
        if (!res?.ok || !res.document) {
          showToast(formatBackendError(res, "common.error"), "error");
          return false;
        }
        await applyLoadedDocumentResponse(res, { keepRegions: false });
        onChange?.();
        showToast(
          t("toast.pdfDocLoaded", {
            name: res.document.name,
            pages: res.document.page_count,
          }),
          "success"
        );
        return true;
      } catch (err) {
        showToast(err?.message || t("common.error"), "error");
        return false;
      }
    });
  }

  async function loadDocumentsFromBase64(files) {
    if (isMutatingDoc) return false;
    if (!Array.isArray(files) || files.length === 0) return false;
    if (files.length === 1) {
      return loadDocumentFromBase64(files[0].name, files[0].data_b64);
    }
    const choice = await askReplaceOrAppend();
    if (choice === "cancel") return false;
    return runDocMutation(async () => {
      if (choice === "append") {
        return _doAppendDocumentsFromBase64(files);
      }
      const a = api();
      if (!a) return false;
      if (typeof a.load_pdf_regions_documents_base64 !== "function") {
        return _doLoadDocumentFromBase64(files[0].name, files[0].data_b64);
      }
      try {
        const res = await a.load_pdf_regions_documents_base64(files);
        if (!res?.ok || !res.document) {
          showToast(formatBackendError(res, "common.error"), "error");
          return false;
        }
        await applyLoadedDocumentResponse(res, { keepRegions: false });
        onChange?.();
        showToast(
          t("toast.pdfDocLoaded", {
            name: res.document.name,
            pages: res.document.page_count,
          }),
          "success"
        );
        return true;
      } catch (err) {
        showToast(err?.message || t("common.error"), "error");
        return false;
      }
    });
  }

  async function appendDocumentsFromDialog() {
    if (isMutatingDoc) return false;
    return runDocMutation(async () => {
      const a = api();
      if (!a || typeof a.append_pdf_regions_documents !== "function") return false;
      try {
        const res = await a.append_pdf_regions_documents();
        if (res?.cancelled) return false;
        if (!res?.ok || !res.document) {
          showToast(formatBackendError(res, "common.error"), "error");
          return false;
        }
        const nextIdx = Number.isInteger(res.added_start_page)
          ? res.added_start_page
          : Math.max(0, (res.document.page_count || 1) - 1);
        await applyLoadedDocumentResponse(res, {
          keepRegions: true,
          targetPage: nextIdx,
        });
        onChange?.();
        showToast(
          t("regions.pagesAppendedToast", { pages: res.document.page_count }),
          "success"
        );
        return true;
      } catch (err) {
        showToast(err?.message || t("common.error"), "error");
        return false;
      }
    });
  }

  async function movePageTo(fromIdx, toIdxRaw) {
    if (isMutatingDoc) return false;
    const a = api();
    if (!a || !docInfo || typeof a.move_pdf_regions_page !== "function") return false;
    const srcIdx = clamp(Number.parseInt(fromIdx, 10) || 0, 0, Math.max(0, docInfo.page_count - 1));
    const toIdx = clamp(Number.parseInt(toIdxRaw, 10) || 0, 0, Math.max(0, docInfo.page_count - 1));
    if (toIdx === srcIdx) return false;
    return runDocMutation(async () => {
      try {
        const res = await a.move_pdf_regions_page(srcIdx, toIdx);
        if (!res?.ok || !res.document) {
          showToast(formatBackendError(res, "common.error"), "error");
          return false;
        }
        // Remap region page indices and per-page adjustments to match the new page order
        for (const reg of regions) {
          if (reg.page === srcIdx) {
            reg.page = toIdx;
          } else if (srcIdx < toIdx && reg.page > srcIdx && reg.page <= toIdx) {
            reg.page -= 1;
          } else if (srcIdx > toIdx && reg.page >= toIdx && reg.page < srcIdx) {
            reg.page += 1;
          }
        }
        remapAdjAfterMove(srcIdx, toIdx);
        await applyLoadedDocumentResponse(res, {
          keepRegions: true,
          targetPage: toIdx,
        });
        onChange?.();
        showToast(t("regions.pageMovedToast", { page: toIdx + 1 }), "success");
        return true;
      } catch (err) {
        showToast(err?.message || t("common.error"), "error");
        return false;
      }
    });
  }

  async function moveCurrentPage(delta) {
    if (!docInfo) return false;
    return movePageTo(currentPage, currentPage + delta);
  }

  async function deleteCurrentPage() {
    if (isMutatingDoc) return false;
    const a = api();
    if (!a || !docInfo || docInfo.page_count <= 1) return false;
    if (typeof a.delete_pdf_regions_page !== "function") return false;
    const pageRegs = getPageRegions(currentPage);
    if (pageRegs.length > 0 && typeof confirmAction === "function") {
      const confirmed = await confirmAction(
        t("regions.deletePageConfirmTitle"),
        t("regions.deletePageConfirm", { page: currentPage + 1 }),
        { variant: "danger" }
      );
      if (!confirmed) return false;
    }
    const delIdx = currentPage;
    return runDocMutation(async () => {
      try {
        const res = await a.delete_pdf_regions_page(delIdx);
        if (!res?.ok || !res.document) {
          showToast(formatBackendError(res, "common.error"), "error");
          return false;
        }
        regions = regions.filter((r) => r.page !== delIdx);
        for (const reg of regions) {
          if (reg.page > delIdx) reg.page -= 1;
        }
        remapAdjAfterDelete(delIdx);
        const nextIdx = Math.min(delIdx, Math.max(0, res.document.page_count - 1));
        await applyLoadedDocumentResponse(res, {
          keepRegions: true,
          targetPage: nextIdx,
        });
        onChange?.();
        showToast(
          t("regions.pageDeletedToast", { pages: res.document.page_count }),
          "info"
        );
        return true;
      } catch (err) {
        showToast(err?.message || t("common.error"), "error");
        return false;
      }
    });
  }

  async function _doLoadDocumentFromPath(path) {
    const a = api();
    if (!a || typeof a.load_pdf_regions_document !== "function") return false;
    try {
      const res = await a.load_pdf_regions_document(path);
      if (!res?.ok || !res.document) {
        showToast(formatBackendError(res, "common.error"), "error");
        return false;
      }
      await applyLoadedDocumentResponse(res, { keepRegions: false });
      onChange?.();
      showToast(
        t("toast.pdfDocLoaded", {
          name: res.document.name,
          pages: res.document.page_count,
        }),
        "success"
      );
      return true;
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
      return false;
    }
  }

  async function loadDocumentFromPath(path) {
    if (isMutatingDoc) return false;
    const choice = await askReplaceOrAppend();
    if (choice === "cancel") return false;
    return runDocMutation(async () => {
      if (choice === "append") {
        return _doAppendDocumentsFromPaths([path]);
      }
      return _doLoadDocumentFromPath(path);
    });
  }

  async function _doLoadDocumentFromBase64(filename, contentB64) {
    const a = api();
    if (!a || typeof a.load_pdf_regions_document_base64 !== "function") return false;
    try {
      const res = await a.load_pdf_regions_document_base64(filename, contentB64);
      if (!res?.ok || !res.document) {
        showToast(formatBackendError(res, "common.error"), "error");
        return false;
      }
      await applyLoadedDocumentResponse(res, { keepRegions: false });
      onChange?.();
      showToast(
        t("toast.pdfDocLoaded", {
          name: res.document.name || getBaseName(filename),
          pages: res.document.page_count,
        }),
        "success"
      );
      return true;
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
      return false;
    }
  }

  async function loadDocumentFromBase64(filename, contentB64) {
    if (isMutatingDoc) return false;
    const choice = await askReplaceOrAppend();
    if (choice === "cancel") return false;
    return runDocMutation(async () => {
      if (choice === "append") {
        return _doAppendDocumentsFromBase64([{ name: filename, data_b64: contentB64 }]);
      }
      return _doLoadDocumentFromBase64(filename, contentB64);
    });
  }

  async function renderCurrentPagePreview({
    forceFit = false,
    showOverlay = true,
  } = {}) {
    if (!isModeActive?.()) return;
    const a = api();
    if (!a || !docInfo) {
      preview.clear(t("regions.emptyPreview"), "regions.emptyPreview");
      return;
    }
    const reqId = ++renderSeq;
    const pillToken = Symbol("regions-render");
    const settings = getRenderSettings?.() || {};
    const finishMode = settings.finish_mode || (settings.modo_escaneado ? "flat_scanner" : "clean");
    const penInstrument = settings.pen_instrument || "ballpoint";
    const needsFullPageFinish =
      finishMode !== "clean" && settings.scan_effect_scope === "full_page";
    const hasContent = getPageRegions(currentPage).some((r) => r.text.trim());

    onRenderStateChange?.(true, pillToken);
    if (showOverlay) {
      preview.setLoading(true);
    }
    try {
      if (
        !hasContent &&
        !needsFullPageFinish &&
        typeof a.get_pdf_regions_page === "function"
      ) {
        const resBase = await a.get_pdf_regions_page(
          currentPage,
          120,
          null,
          settings.page_size_preset || "original",
          settings.page_width_mm ?? null,
          settings.page_height_mm ?? null,
          settings.page_orientation || "portrait",
          settings.page_fit_mode || "contain",
          pageAdjustments
        );
        if (reqId !== renderSeq || !isModeActive?.()) return;
        if (!resBase?.ok) {
          showToast(formatBackendError(resBase, "common.error"), "error");
          return;
        }
        overflowIds = new Set(
          Array.from(overflowIds).filter((id) => {
            const reg = regions.find((r) => r.id === id);
            return reg && reg.page !== currentPage;
          })
        );
        basePageImageCache.set(`${docInfo.path}::${currentPage}`, resBase.page_image);
        lastRenderedPageImage = resBase.page_image;
        if (!isComparingOriginal) {
          preview.setSingleImage(resBase.page_image, {
            pageIndex: currentPage,
            totalPages: docInfo.page_count,
            forceFit,
          });
        }
        onMissingCharsChanged?.([]);
        emitPageMetrics(resBase.page_width_mm ?? null, resBase.page_height_mm ?? null);
        syncAllUi();
        return;
      }

      const payload = {
        ...settings,
        pen_instrument: penInstrument,
        finish_mode: finishMode,
        modo_escaneado: finishMode !== "clean",
        mode: "pdf_regions",
        page_index: currentPage,
        regions,
        page_adjustments: pageAdjustments,
        pdf_document: docInfo,
      };
      const res = await a.render_pdf_regions_preview(payload);
      if (reqId !== renderSeq || !isModeActive?.()) return;
      if (!res?.ok) {
        showToast(formatBackendError(res, "common.error"), "error");
        return;
      }

      const pageRegionIds = new Set(getPageRegions(currentPage).map((r) => r.id));
      const nextOverflow = new Set(
        Array.from(overflowIds).filter((id) => !pageRegionIds.has(id))
      );
      for (const oid of res.overflow_ids || []) {
        nextOverflow.add(oid);
      }
      overflowIds = nextOverflow;

      const missingList = Array.isArray(res.ausentes) ? res.ausentes : [];
      lastRenderedPageImage = res.page_image;
      if (!isComparingOriginal) {
        preview.setSingleImage(res.page_image, {
          pageIndex: currentPage,
          totalPages: res.page_count || docInfo.page_count,
          elapsedMs: res.elapsed_ms,
          missing: missingList,
          forceFit,
        });
      }
      onMissingCharsChanged?.(missingList);
      emitPageMetrics(res.page_width_mm ?? null, res.page_height_mm ?? null);
      syncAllUi();
    } catch (err) {
      if (reqId !== renderSeq || !isModeActive?.()) return;
      showToast(err?.message || t("common.error"), "error");
    } finally {
      onRenderStateChange?.(false, pillToken);
      if (reqId === renderSeq) {
        preview.setLoading(false);
      }
    }
  }

  async function goToPage(targetIdx) {
    if (!docInfo) return;
    const clamped = clamp(Number(targetIdx) || 0, 0, Math.max(0, docInfo.page_count - 1));
    if (clamped === currentPage) return;
    currentPage = clamped;
    if (isComparingOriginal) {
      isComparingOriginal = false;
      getStageHostEl()?.classList.remove("comparing-original");
    }
    const samePage = getPageRegions(currentPage);
    selectedId = samePage.length > 0 ? samePage[0].id : null;
    syncAllUi();
    await renderCurrentPagePreview({ forceFit: true });
  }

  async function exportFilledPdf() {
    const a = api();
    if (!a || !docInfo) {
      showToast(t("toast.pdfRegionsNeedDoc"), "warning");
      return;
    }
    if (exportBtn) exportBtn.disabled = true;
    try {
      const dlg = await a.save_pdf_dialog();
      if (!dlg?.ok) {
        showToast(formatBackendError(dlg, "common.error"), "error");
        return;
      }
      if (dlg.cancelled || !dlg.path) return;

      const settings = getRenderSettings?.() || {};
      const finishMode = settings.finish_mode || (settings.modo_escaneado ? "flat_scanner" : "clean");
      const penInstrument = settings.pen_instrument || "ballpoint";
      const payload = {
        ...settings,
        pen_instrument: penInstrument,
        finish_mode: finishMode,
        modo_escaneado: finishMode !== "clean",
        mode: "pdf_regions",
        regions,
        page_adjustments: pageAdjustments,
        pdf_document: docInfo,
      };
      const invokeExport = () => a.export_pdf_regions(payload, dlg.path);
      const res = runWithProgress
        ? await runWithProgress("export_pdf", invokeExport)
        : await invokeExport();
      if (!res?.ok) {
        if (res?.cancelled || res?.error_code === "operation_cancelled") {
          showToast(formatBackendError(res, "errors.operation_cancelled"), "info");
        } else {
          showToast(formatBackendError(res, "common.error"), "error");
        }
        return;
      }

      const ovList = Array.isArray(res.overflow_ids) ? res.overflow_ids : [];
      overflowIds = new Set(ovList);
      syncAllUi();

      if (res.booklet) {
        showToast(
          t("booklet.exportedToast", {
            sheets: res.booklet_sheets || 0,
            pages: res.booklet_pages || 0,
            blanks: res.booklet_blank_pages || 0,
          }),
          ovList.length > 0 ? "warning" : "success"
        );
      } else if (ovList.length > 0) {
        showToast(
          t("toast.pdfExportedOverflow", {
            pages: res.num_pages,
            count: ovList.length,
          }),
          "warning"
        );
      } else {
        showToast(t("toast.pdfExported", { pages: res.num_pages }), "success");
      }
      onExportMissingChars?.(res);
      await a.open_in_os(res.pdf);
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
    } finally {
      if (exportBtn) exportBtn.disabled = false;
    }
  }

  async function exportRegionSprites() {
    const a = api();
    if (!a || !docInfo) {
      showToast(t("toast.pdfRegionsNeedDoc"), "warning");
      return;
    }
    if (!regions.some((reg) => String(reg.text || "").trim())) {
      showToast(t("comics.regionSpritesEmptyToast"), "warning");
      return;
    }
    if (exportSpritesBtn) exportSpritesBtn.disabled = true;
    try {
      const pick = await a.pick_export_folder();
      if (!pick?.ok) {
        showToast(pick?.error || t("common.error"), "error");
        return;
      }
      if (pick.cancelled || !pick.path) return;
      const settings = getRenderSettings?.() || {};
      const payload = {
        ...settings,
        mode: "pdf_regions",
        regions,
        page_adjustments: pageAdjustments,
        pdf_document: docInfo,
      };
      const invokeSprites = () => a.export_region_sprites(payload, pick.path);
      const res = runWithProgress
        ? await runWithProgress("export_sprites", invokeSprites)
        : await invokeSprites();
      if (!res?.ok) {
        if (res?.cancelled || res?.error_code === "operation_cancelled") {
          showToast(formatBackendError(res, "errors.operation_cancelled"), "info");
        } else {
          showToast(formatBackendError(res, "common.error"), "error");
        }
        return;
      }
      if (!res.count) {
        showToast(t("comics.regionSpritesEmptyToast"), "warning");
        return;
      }
      showToast(
        t("comics.regionSpritesExportedToast", {
          count: res.count,
          manifest: "manifest.json",
        }),
        "success"
      );
      onExportMissingChars?.(res);
      if (res.folder) await a.open_in_os(res.folder);
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
    } finally {
      if (exportSpritesBtn) exportSpritesBtn.disabled = false;
    }
  }

  exportSpritesBtn?.addEventListener("click", exportRegionSprites);

  // Formatting toolbar forwarding to selected region's textarea
  function recordTextareaSelection() {
    if (!textInputEl) return;
    lastSelection = {
      start: Number(textInputEl.selectionStart) || 0,
      end: Number(textInputEl.selectionEnd) || 0,
    };
  }

  function replaceTextareaRange(start, end, snippet, caretOffset = null) {
    const reg = getSelectedRegion();
    if (!reg || !textInputEl) return;
    const val = textInputEl.value;
    const s = clamp(start, 0, val.length);
    const e = clamp(end, s, val.length);
    const next = val.slice(0, s) + snippet + val.slice(e);
    textInputEl.value = next;
    reg.text = next.replace(/\r\n?/g, "\n");
    const pos = caretOffset !== null ? s + caretOffset : s + snippet.length;
    textInputEl.focus();
    textInputEl.setSelectionRange(pos, pos);
    lastSelection = { start: pos, end: pos };
    onChange?.();
    renderRegionsList();
    schedulePreviewRender();
  }

  function wrapSelection(openTag, closeTag) {
    if (!getSelectedRegion() || !textInputEl) return;
    const s =
      document.activeElement === textInputEl
        ? textInputEl.selectionStart
        : lastSelection.start;
    const e =
      document.activeElement === textInputEl
        ? textInputEl.selectionEnd
        : lastSelection.end;
    const selected = textInputEl.value.slice(s, e);
    const snippet = `${openTag}${selected}${closeTag}`;
    const caret = selected ? snippet.length : openTag.length;
    replaceTextareaRange(s, e, snippet, caret);
  }

  function applyColor(hexColor) {
    const norm = normalizeHex(hexColor);
    if (!norm) {
      onInvalidHex?.();
      return false;
    }
    const reg = getSelectedRegion();
    if (!reg) {
      showToast(t("regions.needSelectedRegion"), "warning");
      return false;
    }
    const s =
      document.activeElement === textInputEl && textInputEl
        ? textInputEl.selectionStart
        : lastSelection.start;
    const e =
      document.activeElement === textInputEl && textInputEl
        ? textInputEl.selectionEnd
        : lastSelection.end;
    if (e > s && textInputEl) {
      wrapSelection(`[cor=${norm}]`, "[/cor]");
      return true;
    }
    if (reg.cor_hex !== norm) {
      pushHistoryBeforeMutation();
      reg.cor_hex = norm;
      onChange?.();
    }
    renderDetailCard();
    schedulePreviewRender();
    return true;
  }

  function insertBlockSnippet(snippet) {
    const clean = String(snippet ?? "").trim();
    if (!clean) return false;
    const reg = getSelectedRegion();
    if (!reg || !textInputEl) return false;
    const s =
      document.activeElement === textInputEl
        ? textInputEl.selectionStart
        : lastSelection.start;
    const e =
      document.activeElement === textInputEl
        ? textInputEl.selectionEnd
        : lastSelection.end;
    const val = textInputEl.value;
    const beforeChar = s > 0 ? val[s - 1] : "";
    const afterChar = e < val.length ? val[e] : "";
    const prefix = beforeChar && beforeChar !== "\n" ? "\n" : "";
    const suffix = afterChar && afterChar !== "\n" ? "\n" : "";
    replaceTextareaRange(s, e, `${prefix}${clean}${suffix}`);
    return true;
  }

  function clearColors() {
    const reg = getSelectedRegion();
    if (!reg) {
      showToast(t("regions.needSelectedRegion"), "warning");
      return false;
    }
    const hadColor = reg.cor_hex !== null;
    const cleaned = reg.text.replace(/\[(?:cor|color)=[^\]]*\]|\[\/(?:cor|color)\]/gi, "");
    const textChanged = cleaned !== reg.text;
    if (hadColor || textChanged) {
      pushHistoryBeforeMutation();
      reg.cor_hex = null;
      reg.text = cleaned;
      if (textInputEl) {
        textInputEl.value = cleaned;
      }
      onChange?.();
      syncAllUi({ forceSyncInputs: true });
      schedulePreviewRender();
    } else {
      syncAllUi();
    }
    return true;
  }

  function insertLatex(kind) {
    if (!getSelectedRegion() || !textInputEl) return;
    const s =
      document.activeElement === textInputEl
        ? textInputEl.selectionStart
        : lastSelection.start;
    const e =
      document.activeElement === textInputEl
        ? textInputEl.selectionEnd
        : lastSelection.end;
    const selected = textInputEl.value.slice(s, e);
    let snippet = "";
    let caret = null;
    if (kind === "frac") {
      snippet = selected ? `\\frac{${selected}}{b}` : "\\frac{a}{b}";
    } else if (kind === "int") {
      snippet = "\\int_{a}^{b} f(x)\\,dx";
    } else if (kind === "sqrt") {
      snippet = selected ? `\\sqrt{${selected}}` : "\\sqrt{x}";
    } else if (kind === "vec") {
      snippet = selected ? `\\vec{${selected}}` : "\\vec{v}";
    } else if (kind === "block") {
      if (selected) {
        snippet = `$$\n${selected}\n$$`;
      } else {
        snippet = "$$\n\n$$";
        caret = 3;
      }
    } else if (kind === "matrix") {
      snippet = "$$\n\\begin{pmatrix}\na & b \\\\\nc & d\n\\end{pmatrix}\n$$";
    } else if (kind === "cases") {
      const condWord = t("write.latexCasesIf");
      snippet =
        `$$\nf(x) = \\begin{cases}\nx, & \\text{${condWord} } x \\ge 0 \\\\\n-x, & \\text{${condWord} } x < 0\n\\end{cases}\n$$`;
    } else if (kind === "aligned") {
      snippet =
        "$$\n\\begin{aligned}\na + b &= c \\\\\nx &= c - b\n\\end{aligned}\n$$";
    } else if (kind === "boxed") {
      snippet = selected ? `\\boxed{${selected}}` : "\\boxed{x}";
    }
    if (!snippet) return;
    replaceTextareaRange(s, e, snippet, caret);
  }

  function getPlainText() {
    const reg = getSelectedRegion();
    return reg ? reg.text : "";
  }

  function replacePlainText(text) {
    const reg = getSelectedRegion();
    if (!reg || !textInputEl) return;
    const clean = String(text ?? "").replace(/\r\n?/g, "\n");
    reg.text = clean;
    textInputEl.value = clean;
    onChange?.();
    renderRegionsList();
    schedulePreviewRender();
  }

  function getAllPresets() {
    return [
      ...(Array.isArray(builtinRegionPresets) ? builtinRegionPresets : []),
      ...customPresets,
    ];
  }

  function renderPresetOptions() {
    if (!presetSelectEl) return;
    const prevVal = presetSelectEl.value;
    const frag = document.createDocumentFragment();
    const emptyOpt = document.createElement("option");
    emptyOpt.value = "";
    emptyOpt.textContent = t("comics.presetPlaceholder");
    frag.appendChild(emptyOpt);
    for (const preset of getAllPresets()) {
      const opt = document.createElement("option");
      opt.value = preset.id;
      const displayName = translateRegionPreset(preset);
      opt.textContent = preset.builtin ? `★ ${displayName}` : displayName;
      frag.appendChild(opt);
    }
    presetSelectEl.replaceChildren(frag);
    if (prevVal && getAllPresets().some((p) => p.id === prevVal)) {
      presetSelectEl.value = prevVal;
    }
    if (deletePresetBtn) {
      const sel = getAllPresets().find((p) => p.id === presetSelectEl.value);
      deletePresetBtn.disabled = !sel || Boolean(sel.builtin);
    }
  }

  function getProjectData() {
    return {
      regions: regions.map((r) => ({ ...r })),
      region_presets: customPresets.map((p) => ({ ...p })),
      page_adjustments: { ...pageAdjustments },
      pdf_document: docInfo
        ? {
            name: docInfo.name,
            path: docInfo.path,
            is_pdf: Boolean(docInfo.is_pdf),
            page_count: docInfo.page_count,
          }
        : null,
    };
  }

  function loadProjectData(projectState, pdfDocInfo = null) {
    clearTimeout(previewTimer);
    previewTimer = null;
    renderSeq += 1;
    preview.setLoading(false);

    const rawRegions = Array.isArray(projectState?.regions) ? projectState.regions : [];
    regions = rawRegions.map((r, idx) => normalizeRegionFromBackend(r, `r_${idx + 1}`));
    const projectPresets = normalizeRegionPresetList(projectState?.region_presets);
    customPresets = mergeRegionPresets(globalRegionPresets, projectPresets);
    pageAdjustments = normalizeAdjMap(projectState?.page_adjustments);
    lastThumbs = [];
    nextRegionSeq = 1;
    nextLabelSeq = 1;
    syncSequenceCounters();
    overflowIds = new Set();
    currentPage = 0;
    basePageImageCache.clear();
    isComparingOriginal = false;
    getStageHostEl()?.classList.remove("comparing-original");
    lastRenderedPageImage = pdfDocInfo?.page_image || null;
    preparedMapInfo = null;
    clearHistory();
    closeJsonModal();
    closeReplicateModal();

    if (pdfDocInfo?.document && !pdfDocInfo.missing) {
      docInfo = buildDocInfoFromMeta(pdfDocInfo.document);
    } else if (projectState?.pdf_document) {
      docInfo = null;
      if (pdfDocInfo?.missing) {
        showToast(
          t("toast.pdfDocMissing", {
            name: projectState.pdf_document.name || "document.pdf",
          }),
          "warning"
        );
      }
    } else {
      docInfo = null;
    }

    const samePage = getPageRegions(0);
    selectedId = samePage.length > 0 ? samePage[0].id : null;
    syncAllUi({ forceSyncInputs: true });
    emitPageMetrics();

    if (isModeActive?.()) {
      if (docInfo) refreshThumbnails();
      const hasFirstAdj = isAdjActive(pageAdjustments["0"]);
      if (docInfo && !hasFirstAdj && pdfDocInfo?.page_image) {
        preview.setSingleImage(pdfDocInfo.page_image, {
          pageIndex: 0,
          totalPages: docInfo.page_count,
          forceFit: true,
        });
        if (samePage.some((r) => r.text.trim())) {
          return renderCurrentPagePreview({ forceFit: true });
        }
      } else if (docInfo && hasFirstAdj) {
        return renderCurrentPagePreview({ forceFit: true });
      } else if (!docInfo) {
        preview.clear(t("regions.emptyPreview"), "regions.emptyPreview");
      }
    }
    return undefined;
  }

  // Event bindings
  bindOverlayEvents();

  loadDocBtn?.addEventListener("click", () => {
    loadDocumentFromDialog();
  });

  appendPagesBtn?.addEventListener("click", () => {
    appendDocumentsFromDialog();
  });

  movePagePrevBtn?.addEventListener("click", () => {
    moveCurrentPage(-1);
  });

  movePageNextBtn?.addEventListener("click", () => {
    moveCurrentPage(1);
  });

  deletePageBtn?.addEventListener("click", () => {
    deleteCurrentPage();
  });

  function updateCurrentPageAdj(
    patch,
    { refreshThumbs = true, recordHistory = true } = {}
  ) {
    if (!docInfo) return;
    if (recordHistory) {
      pushHistoryBeforeMutation();
    }
    basePageImageCache.clear();
    const next = { ...getPageAdj(currentPage), ...patch };
    setPageAdj(currentPage, next);
    syncAdjustmentsUi();
    renderThumbnailsRail();
    onChange?.();
    schedulePreviewRender();
    if (refreshThumbs) refreshThumbnails([currentPage]);
  }

  rotCcwBtn?.addEventListener("click", () => {
    const cur = getPageAdj(currentPage).rotation_deg;
    updateCurrentPageAdj({ rotation_deg: (cur + 270) % 360 });
  });

  rotCwBtn?.addEventListener("click", () => {
    const cur = getPageAdj(currentPage).rotation_deg;
    updateCurrentPageAdj({ rotation_deg: (cur + 90) % 360 });
  });

  fitOverrideSelectEl?.addEventListener("change", () => {
    const val = String(fitOverrideSelectEl.value || "").trim().toLowerCase();
    updateCurrentPageAdj({ fit_mode: val || null }, { refreshThumbs: false });
  });

  for (const [el, key] of [
    [cropTopInputEl, "crop_top"],
    [cropBottomInputEl, "crop_bottom"],
    [cropLeftInputEl, "crop_left"],
    [cropRightInputEl, "crop_right"],
  ]) {
    el?.addEventListener("change", () => {
      const pct = clamp(Number.parseFloat(el.value) || 0, 0, 45);
      updateCurrentPageAdj({ [key]: pct / 100 });
    });
  }

  whitePointSliderEl?.addEventListener("pointerdown", () => {
    pendingSliderSnapshot = captureHistorySnapshot();
  });
  whitePointSliderEl?.addEventListener("input", () => {
    if (!pendingSliderSnapshot) {
      pendingSliderSnapshot = captureHistorySnapshot();
    }
    const wp = Math.round(clamp(Number.parseFloat(whitePointSliderEl.value) || 255, 180, 255));
    if (whitePointValEl) whitePointValEl.textContent = String(wp);
    updateCurrentPageAdj(
      { white_point: wp },
      { refreshThumbs: false, recordHistory: false }
    );
  });
  whitePointSliderEl?.addEventListener("change", () => {
    if (pendingSliderSnapshot) {
      pushHistorySnapshot(pendingSliderSnapshot);
      pendingSliderSnapshot = null;
    }
    refreshThumbnails([currentPage]);
  });

  blackPointSliderEl?.addEventListener("pointerdown", () => {
    pendingSliderSnapshot = captureHistorySnapshot();
  });
  blackPointSliderEl?.addEventListener("input", () => {
    if (!pendingSliderSnapshot) {
      pendingSliderSnapshot = captureHistorySnapshot();
    }
    const bp = Math.round(clamp(Number.parseFloat(blackPointSliderEl.value) || 0, 0, 120));
    if (blackPointValEl) blackPointValEl.textContent = String(bp);
    updateCurrentPageAdj(
      { black_point: bp },
      { refreshThumbs: false, recordHistory: false }
    );
  });
  blackPointSliderEl?.addEventListener("change", () => {
    if (pendingSliderSnapshot) {
      pushHistorySnapshot(pendingSliderSnapshot);
      pendingSliderSnapshot = null;
    }
    refreshThumbnails([currentPage]);
  });

  grayscaleChkEl?.addEventListener("change", () => {
    updateCurrentPageAdj({ grayscale: Boolean(grayscaleChkEl.checked) });
  });

  despeckleChkEl?.addEventListener("change", () => {
    updateCurrentPageAdj({ despeckle: Boolean(despeckleChkEl.checked) });
  });

  autoCleanBtn?.addEventListener("click", () => {
    updateCurrentPageAdj({
      white_point: 222,
      black_point: 24,
      grayscale: true,
      despeckle: true,
    });
    showToast(t("pageAdj.autoCleanToast"), "success");
  });

  adjApplyAllBtn?.addEventListener("click", () => {
    if (!docInfo) return;
    pushHistoryBeforeMutation();
    basePageImageCache.clear();
    const cur = getPageAdj(currentPage);
    const active = isAdjActive(cur);
    for (let i = 0; i < docInfo.page_count; i += 1) {
      if (active) {
        pageAdjustments[String(i)] = { ...cur };
      } else {
        delete pageAdjustments[String(i)];
      }
    }
    syncAllUi();
    onChange?.();
    refreshThumbnails();
    showToast(t("pageAdj.appliedAllToast"), "success");
  });

  adjResetBtn?.addEventListener("click", () => {
    if (!docInfo) return;
    pushHistoryBeforeMutation();
    basePageImageCache.clear();
    delete pageAdjustments[String(currentPage)];
    syncAllUi();
    onChange?.();
    schedulePreviewRender();
    refreshThumbnails([currentPage]);
    showToast(t("pageAdj.resetToast"), "info");
  });

  undoBtn?.addEventListener("click", () => {
    undo();
  });

  redoBtn?.addEventListener("click", () => {
    redo();
  });

  compareOriginalBtn?.addEventListener("click", () => {
    setCompareOriginal(!isComparingOriginal);
  });

  toggleOverlayBtn?.addEventListener("click", () => {
    showBoxes = !showBoxes;
    renderOverlayBoxes();
  });

  duplicateBtn?.addEventListener("click", () => duplicateSelectedRegion());
  deleteBtn?.addEventListener("click", () => {
    if (selectedId) deleteRegionById(selectedId);
  });

  labelInputEl?.addEventListener("input", () => {
    const reg = getSelectedRegion();
    if (!reg) return;
    reg.label = labelInputEl.value.trim().slice(0, 80) || reg.id;
    onChange?.();
    renderRegionsList();
    renderOverlayBoxes();
  });

  colorSelectEl?.addEventListener("change", () => {
    const reg = getSelectedRegion();
    if (!reg) return;
    const next = colorSelectEl.value ? normalizeHex(colorSelectEl.value) : null;
    if (next === reg.cor_hex) return;
    pushHistoryBeforeMutation();
    reg.cor_hex = next;
    onChange?.();
    schedulePreviewRender();
  });

  scaleInputEl?.addEventListener("change", () => {
    const reg = getSelectedRegion();
    if (!reg) return;
    const raw = scaleInputEl.value.trim();
    const prev = reg.escala;
    if (!raw) {
      if (prev === null) return;
      pushHistoryBeforeMutation();
      reg.escala = null;
    } else {
      const val = Number(raw);
      if (!Number.isFinite(val) || val <= 0) {
        scaleInputEl.value = prev !== null ? String(prev) : "";
        return;
      }
      const clamped = Math.min(2.5, Math.max(0.15, val));
      scaleInputEl.value = String(clamped);
      if (clamped === prev) return;
      pushHistoryBeforeMutation();
      reg.escala = clamped;
    }
    onChange?.();
    schedulePreviewRender();
  });

  lineMmInputEl?.addEventListener("change", () => {
    const reg = getSelectedRegion();
    if (!reg) return;
    const raw = lineMmInputEl.value.trim();
    const prev = reg.espacamento_linha_mm;
    if (!raw) {
      if (prev === null) return;
      pushHistoryBeforeMutation();
      reg.espacamento_linha_mm = null;
    } else {
      const val = Number(raw);
      if (!Number.isFinite(val) || val <= 0) {
        lineMmInputEl.value = prev !== null ? String(prev) : "";
        return;
      }
      const clamped = Math.min(60, Math.max(2, val));
      lineMmInputEl.value = String(clamped);
      if (clamped === prev) return;
      pushHistoryBeforeMutation();
      reg.espacamento_linha_mm = clamped;
    }
    onChange?.();
    schedulePreviewRender();
  });

  alignSelectEl?.addEventListener("change", () => {
    const reg = getSelectedRegion();
    if (!reg) return;
    const next = String(alignSelectEl.value || "left").toLowerCase();
    const norm = REGION_ALIGNS.has(next) ? next : "left";
    if (norm === reg.align) return;
    pushHistoryBeforeMutation();
    reg.align = norm;
    onChange?.();
    schedulePreviewRender();
  });

  valignSelectEl?.addEventListener("change", () => {
    const reg = getSelectedRegion();
    if (!reg) return;
    const next = String(valignSelectEl.value || "top").toLowerCase();
    const norm = REGION_VALIGNS.has(next) ? next : "top";
    if (norm === reg.valign) return;
    pushHistoryBeforeMutation();
    reg.valign = norm;
    onChange?.();
    schedulePreviewRender();
  });

  bgFillSelectEl?.addEventListener("change", () => {
    const reg = getSelectedRegion();
    if (!reg) return;
    const next = String(bgFillSelectEl.value || "transparent").toLowerCase();
    const norm = REGION_BG_FILLS.has(next) ? next : "transparent";
    if (norm === reg.bg_fill) return;
    pushHistoryBeforeMutation();
    reg.bg_fill = norm;
    onChange?.();
    schedulePreviewRender();
  });

  bgShapeSelectEl?.addEventListener("change", () => {
    const reg = getSelectedRegion();
    if (!reg) return;
    const next = String(bgShapeSelectEl.value || "rect").toLowerCase();
    const norm = REGION_BG_SHAPES.has(next) ? next : "rect";
    if (norm === reg.bg_shape) return;
    pushHistoryBeforeMutation();
    reg.bg_shape = norm;
    onChange?.();
    renderOverlayBoxes();
    schedulePreviewRender();
  });

  paddingInputEl?.addEventListener("change", () => {
    const reg = getSelectedRegion();
    if (!reg) return;
    const val = Math.round(clamp(Number.parseFloat(paddingInputEl.value) || 0, 0, 25) * 100) / 100;
    paddingInputEl.value = String(val);
    if (val === reg.padding_pct) return;
    pushHistoryBeforeMutation();
    reg.padding_pct = val;
    onChange?.();
    schedulePreviewRender();
  });

  rotationInputEl?.addEventListener("change", () => {
    const reg = getSelectedRegion();
    if (!reg) return;
    const val = Math.round(clamp(Number.parseFloat(rotationInputEl.value) || 0, -180, 180) * 100) / 100;
    rotationInputEl.value = String(val);
    if (val === reg.rotation_deg) return;
    pushHistoryBeforeMutation();
    reg.rotation_deg = val;
    onChange?.();
    renderOverlayBoxes();
    schedulePreviewRender();
  });

  outlinePxInputEl?.addEventListener("change", () => {
    const reg = getSelectedRegion();
    if (!reg) return;
    const val = Math.round(clamp(Number.parseFloat(outlinePxInputEl.value) || 0, 0, 12));
    outlinePxInputEl.value = String(val);
    if (val === reg.outline_px) return;
    pushHistoryBeforeMutation();
    reg.outline_px = val;
    onChange?.();
    schedulePreviewRender();
  });

  outlineColorInputEl?.addEventListener("change", () => {
    const reg = getSelectedRegion();
    if (!reg) return;
    const norm = normalizeHex(outlineColorInputEl.value) || "#FFFFFF";
    if (norm === reg.outline_color) return;
    pushHistoryBeforeMutation();
    reg.outline_color = norm;
    onChange?.();
    schedulePreviewRender();
  });

  presetSelectEl?.addEventListener("change", () => {
    if (!deletePresetBtn) return;
    const sel = getAllPresets().find((p) => p.id === presetSelectEl.value);
    deletePresetBtn.disabled = !sel || Boolean(sel.builtin);
  });

  applyPresetBtn?.addEventListener("click", () => {
    const reg = getSelectedRegion();
    if (!reg || !presetSelectEl?.value) return;
    const preset = getAllPresets().find((p) => p.id === presetSelectEl.value);
    if (!preset) return;
    pushHistoryBeforeMutation();
    if (preset.cor_hex !== undefined) reg.cor_hex = preset.cor_hex || null;
    if (preset.escala !== undefined) reg.escala = preset.escala;
    if (preset.espacamento_linha_mm !== undefined) {
      reg.espacamento_linha_mm = preset.espacamento_linha_mm;
    }
    if (preset.align) reg.align = REGION_ALIGNS.has(preset.align) ? preset.align : "left";
    if (preset.valign) reg.valign = REGION_VALIGNS.has(preset.valign) ? preset.valign : "top";
    if (preset.bg_fill) reg.bg_fill = REGION_BG_FILLS.has(preset.bg_fill) ? preset.bg_fill : "transparent";
    if (preset.bg_shape) reg.bg_shape = REGION_BG_SHAPES.has(preset.bg_shape) ? preset.bg_shape : "rect";
    if (preset.padding_pct !== undefined) reg.padding_pct = clamp(Number(preset.padding_pct) || 0, 0, 25);
    if (preset.rotation_deg !== undefined) reg.rotation_deg = clamp(Number(preset.rotation_deg) || 0, -180, 180);
    if (preset.outline_px !== undefined) reg.outline_px = Math.round(clamp(Number(preset.outline_px) || 0, 0, 12));
    if (preset.outline_color) reg.outline_color = normalizeHex(preset.outline_color) || "#FFFFFF";
    onChange?.();
    renderDetailCard({ forceSyncInputs: true });
    renderOverlayBoxes();
    schedulePreviewRender();
    showToast(
      t("comics.presetAppliedToast", { name: translateRegionPreset(preset) }),
      "success"
    );
  });

  savePresetBtn?.addEventListener("click", async () => {
    const reg = getSelectedRegion();
    if (!reg) return;
    if (typeof promptInput !== "function") return;
    const rawName = await promptInput({
      title: t("comics.savePresetTitle"),
      message: t("comics.presetPrompt"),
      defaultValue: reg.label || "",
      confirmLabel: t("comics.savePreset"),
      cancelLabel: t("common.cancel"),
    });
    if (rawName === null) return;
    const name = rawName.trim().slice(0, 60);
    if (!name) return;
    const slug =
      name
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, "_")
        .replace(/^_+|_+$/g, "")
        .slice(0, 32) || "preset";
    const id = `c_${slug}_${Date.now().toString(36).slice(-4)}`;
    const newPreset = {
      id,
      name,
      builtin: false,
      cor_hex: reg.cor_hex,
      escala: reg.escala,
      espacamento_linha_mm: reg.espacamento_linha_mm,
      align: reg.align,
      valign: reg.valign,
      bg_fill: reg.bg_fill,
      bg_shape: reg.bg_shape,
      padding_pct: reg.padding_pct,
      rotation_deg: reg.rotation_deg,
      outline_px: reg.outline_px,
      outline_color: reg.outline_color,
    };
    let finalId = id;
    const a = api();
    if (a && typeof a.save_global_preset === "function") {
      try {
        const res = await a.save_global_preset("regions", newPreset);
        if (res?.ok && Array.isArray(res.presets)) {
          globalRegionPresets = normalizeRegionPresetList(res.presets);
          customPresets = mergeRegionPresets(globalRegionPresets, customPresets);
          const savedItem = res.preset || customPresets.find(
            (p) => p.name.toLowerCase() === name.toLowerCase()
          );
          if (savedItem?.id) finalId = savedItem.id;
        }
      } catch (_err) {
        // Fallback to local state below
      }
    }
    const existingIdx = customPresets.findIndex(
      (p) => p.name.toLowerCase() === name.toLowerCase()
    );
    if (existingIdx >= 0) {
      finalId = customPresets[existingIdx].id || finalId;
      customPresets[existingIdx] = { ...newPreset, id: finalId };
    } else {
      customPresets.push({ ...newPreset, id: finalId });
    }
    onChange?.();
    renderPresetOptions();
    if (presetSelectEl) presetSelectEl.value = finalId;
    if (deletePresetBtn) deletePresetBtn.disabled = false;
    showToast(t("comics.presetSavedToast", { name }), "success");
  });

  deletePresetBtn?.addEventListener("click", async () => {
    const pid = presetSelectEl?.value;
    if (!pid) return;
    const idx = customPresets.findIndex((p) => p.id === pid);
    if (idx < 0) return;
    const preset = customPresets[idx];
    const confirmed = await confirmAction(
      t("comics.deletePresetTitle"),
      t("comics.deletePresetConfirm", { name: preset.name }),
      { variant: "danger" }
    );
    if (!confirmed) return;
    const [removed] = customPresets.splice(idx, 1);
    const a = api();
    if (a && typeof a.delete_global_preset === "function" && removed?.name) {
      try {
        const res = await a.delete_global_preset("regions", removed.name);
        if (res?.ok && Array.isArray(res.presets)) {
          globalRegionPresets = normalizeRegionPresetList(res.presets);
        }
      } catch (_err) {
        // Ignore persistence error and keep UI responsive
      }
    } else {
      globalRegionPresets = globalRegionPresets.filter((p) => p.id !== pid);
    }
    onChange?.();
    renderPresetOptions();
    showToast(t("comics.presetDeletedToast"), "info");
  });

  // Autofill offline workflow (Detect -> Prepare for AI -> Paste JSON -> Auto-fit all)
  function buildAutofillRenderOptions() {
    const settings = getRenderSettings?.() || {};
    return {
      cor_padrao: settings.cor_padrao,
      espacamento: settings.espacamento,
      ritmo_humano: false,
      micro_variacao: settings.micro_variacao,
      latex: settings.latex,
      centralizar_equacoes: settings.centralizar_equacoes,
      seed: settings.seed,
      figures: settings.figures,
      page_size_preset: settings.page_size_preset,
      page_width_mm: settings.page_width_mm,
      page_height_mm: settings.page_height_mm,
      page_orientation: settings.page_orientation,
    };
  }

  function showJsonModalError(message) {
    if (!autofillJsonErrorEl) return;
    if (!message) {
      autofillJsonErrorEl.textContent = "";
      autofillJsonErrorEl.classList.add("is-hidden");
      return;
    }
    autofillJsonErrorEl.textContent = String(message);
    autofillJsonErrorEl.classList.remove("is-hidden");
  }

  function openJsonModal() {
    if (!autofillModalEl || isAutofillBusy) return;
    if (!docInfo) {
      showToast(t("toast.pdfRegionsNeedDoc"), "warning");
      return;
    }
    if (regions.length === 0) {
      showToast(t("autofill.needRegionsToast"), "warning");
      return;
    }
    showJsonModalError("");
    if (autofillApplyFitChkEl) autofillApplyFitChkEl.checked = true;
    autofillModalEl.classList.remove("is-hidden");
    stopAutofillFocusTrap = trapModalFocus(autofillModalEl, {
      onEscape: () => closeJsonModal(),
    });
    syncAutofillUi();
    setTimeout(() => autofillJsonTextareaEl?.focus(), 0);
  }

  function closeJsonModal({ force = false } = {}) {
    if (!autofillModalEl) return;
    if (isAutofillBusy && !force) return;
    autofillModalEl.classList.add("is-hidden");
    stopAutofillFocusTrap?.();
    stopAutofillFocusTrap = null;
    showJsonModalError("");
  }

  async function tryCopyText(text) {
    if (!text) return false;
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      try {
        await navigator.clipboard.writeText(text);
        return true;
      } catch {
        // Fallback below for WebView2 environments without clipboard permission
      }
    }
    return false;
  }

  async function copyPromptFromBanner() {
    if (!preparedMapInfo?.prompt_text) return;
    let copied = await tryCopyText(preparedMapInfo.prompt_text);
    if (!copied && autofillPromptPreviewEl) {
      preparedMapInfo.promptExpanded = true;
      syncAutofillUi();
      try {
        autofillPromptPreviewEl.focus();
        autofillPromptPreviewEl.select();
        copied = Boolean(document.execCommand?.("copy"));
      } catch {
        copied = false;
      }
    }
    if (copied) {
      preparedMapInfo.copied = true;
      syncAutofillUi();
      showToast(t("autofill.promptCopiedToast"), "success");
    } else {
      preparedMapInfo.promptExpanded = true;
      syncAutofillUi();
      autofillPromptPreviewEl?.focus();
      autofillPromptPreviewEl?.select();
      showToast(t("autofill.promptCopyFailToast"), "warning");
    }
  }

  function formatDetectSummaryToast(count, countsBySource) {
    const parts = [];
    const acro = Number(countsBySource?.acroform || 0);
    const tbl = Number(countsBySource?.table_cell || 0);
    const lines = Number(countsBySource?.ruled_lines || 0);
    if (acro > 0) parts.push(t("autofill.sourceAcroform", { count: acro }));
    if (tbl > 0) parts.push(t("autofill.sourceTables", { count: tbl }));
    if (lines > 0) parts.push(t("autofill.sourceLines", { count: lines }));
    if (parts.length > 0) {
      return t("autofill.detectDoneDetailToast", {
        count,
        details: parts.join(", "),
      });
    }
    return t("autofill.detectDoneToast", { count });
  }

  async function detectRegionsAuto() {
    const a = api();
    if (!a || !docInfo || isAutofillBusy) return;
    if (typeof a.detectar_regioes_pdf_auto !== "function") return;

    const scope = autofillScopeSelectEl?.value === "current" ? "current" : "all";
    const affectedCount =
      scope === "current" ? getPageRegions(currentPage).length : regions.length;

    if (affectedCount > 0 && typeof confirmAction === "function") {
      const msg =
        scope === "current"
          ? t("autofill.replaceConfirmPage", {
              count: affectedCount,
              page: currentPage + 1,
            })
          : t("autofill.replaceConfirmAll", { count: affectedCount });
      const confirmed = await confirmAction(
        t("autofill.replaceConfirmTitle"),
        msg,
        { variant: "danger" }
      );
      if (!confirmed) return;
    }

    isAutofillBusy = true;
    autofillBusyAction = "detect";
    syncAutofillUi();
    try {
      const pagesArg = scope === "current" ? [currentPage] : null;
      const res = await a.detectar_regioes_pdf_auto(
        docInfo.path,
        pagesArg,
        150,
        true,
        true,
        true
      );
      if (!res?.ok) {
        showToast(formatBackendError(res, "common.error"), "error");
        return;
      }
      const detectedRaw = Array.isArray(res.regions) ? res.regions : [];
      if (detectedRaw.length === 0) {
        showToast(t("autofill.detectEmptyToast"), "info");
        return;
      }

      pushHistoryBeforeMutation();
      if (scope === "current") {
        const kept = regions.filter((r) => r.page !== currentPage);
        const usedIds = new Set(kept.map((r) => r.id));
        let qSeq = 1;
        const normalizedPage = detectedRaw.map((raw, idx) => {
          const norm = normalizeRegionFromBackend(raw, `Q${idx + 1}`);
          norm.page = currentPage;
          if (usedIds.has(norm.id)) {
            while (usedIds.has(`Q${qSeq}`)) qSeq += 1;
            const prevId = norm.id;
            norm.id = `Q${qSeq}`;
            if (norm.label === prevId) norm.label = norm.id;
          }
          usedIds.add(norm.id);
          return norm;
        });
        regions = [...kept, ...normalizedPage];
        overflowIds = new Set(
          Array.from(overflowIds).filter((id) =>
            kept.some((r) => r.id === id)
          )
        );
      } else {
        regions = detectedRaw.map((raw, idx) =>
          normalizeRegionFromBackend(raw, `Q${idx + 1}`)
        );
        overflowIds = new Set();
      }

      preparedMapInfo = null;
      nextRegionSeq = 1;
      nextLabelSeq = 1;
      syncSequenceCounters();
      showBoxes = true;

      if (scope === "all" && getPageRegions(currentPage).length === 0) {
        currentPage = regions[0].page;
      }
      const samePage = getPageRegions(currentPage);
      selectedId = samePage.length > 0 ? samePage[0].id : null;

      onChange?.();
      onAutosaveMilestone?.();
      syncAllUi({ forceSyncInputs: true });
      await renderCurrentPagePreview({ forceFit: false });
      showToast(
        formatDetectSummaryToast(detectedRaw.length, res.counts_by_source),
        "success"
      );
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
    } finally {
      isAutofillBusy = false;
      autofillBusyAction = null;
      syncAutofillUi();
    }
  }

  async function prepareAiMap() {
    const a = api();
    if (!a || !docInfo || isAutofillBusy) return;
    if (regions.length === 0) {
      showToast(t("autofill.needRegionsToast"), "warning");
      return;
    }
    if (typeof a.preparar_mapa_ia_regioes !== "function") return;

    isAutofillBusy = true;
    autofillBusyAction = "prepare";
    syncAutofillUi();
    try {
      const res = await a.preparar_mapa_ia_regioes(docInfo.path, regions, 150, true);
      if (!res?.ok) {
        showToast(formatBackendError(res, "common.error"), "error");
        return;
      }
      const images = Array.isArray(res.images) ? res.images : [];
      const ids = Array.isArray(res.ids) ? res.ids : [];
      const copied = await tryCopyText(res.prompt_text || "");
      preparedMapInfo = {
        annotated_dir: res.annotated_dir || res.out_dir || "",
        prompt_text: res.prompt_text || "",
        imagesCount: images.length,
        idsCount: ids.length,
        copied,
        promptExpanded: !copied,
      };
      syncAutofillUi();
      showToast(
        copied
          ? t("autofill.prepareCopiedToast", {
              images: images.length,
              count: ids.length,
            })
          : t("autofill.prepareManualToast", {
              images: images.length,
              count: ids.length,
            }),
        copied ? "success" : "info",
        { durationMs: 6500 }
      );
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
    } finally {
      isAutofillBusy = false;
      autofillBusyAction = null;
      syncAutofillUi();
    }
  }

  async function loadAnswersJsonFile() {
    const a = api();
    if (!a || isAutofillBusy || typeof a.carregar_respostas_json_arquivo !== "function") {
      return;
    }
    try {
      const res = await a.carregar_respostas_json_arquivo();
      if (res?.cancelled) return;
      if (!res?.ok) {
        showJsonModalError(formatBackendError(res, "common.error"));
        return;
      }
      if (autofillJsonTextareaEl) {
        autofillJsonTextareaEl.value = String(res.content || "");
      }
      showJsonModalError("");
      showToast(
        t("autofill.jsonLoadedToast", { name: res.name || "respostas.json" }),
        "info"
      );
    } catch (err) {
      showJsonModalError(err?.message || t("common.error"));
    }
  }

  async function applyPastedJson() {
    const a = api();
    if (!a || !docInfo || isAutofillBusy) return;
    if (typeof a.aplicar_respostas_json_regioes !== "function") return;
    const rawText = String(autofillJsonTextareaEl?.value || "").trim();
    if (!rawText) {
      showJsonModalError(t("autofill.emptyJsonError"));
      autofillJsonTextareaEl?.focus();
      return;
    }

    isAutofillBusy = true;
    autofillBusyAction = "apply";
    showJsonModalError("");
    syncAutofillUi();
    try {
      const settings = getRenderSettings?.() || {};
      const autoFit = Boolean(autofillApplyFitChkEl?.checked ?? true);
      const res = await a.aplicar_respostas_json_regioes(
        docInfo.path,
        regions,
        rawText,
        settings.profile || "",
        autoFit,
        pageAdjustments,
        buildAutofillRenderOptions()
      );
      if (!res?.ok) {
        showJsonModalError(formatBackendError(res, "common.error"));
        return;
      }
      const nextRegions = Array.isArray(res.regions) ? res.regions : [];
      pushHistoryBeforeMutation();
      regions = nextRegions.map((r, idx) =>
        normalizeRegionFromBackend(r, `Q${idx + 1}`)
      );
      const ovList = Array.isArray(res.overflow_ids) ? res.overflow_ids : [];
      if (autoFit) {
        overflowIds = new Set(ovList);
      }
      const matched = Number(res.matched_count || 0);
      const ignored = Array.isArray(res.ignored_ids) ? res.ignored_ids : [];

      isAutofillBusy = false;
      autofillBusyAction = null;
      closeJsonModal({ force: true });
      onChange?.();
      onAutosaveMilestone?.();
      syncAllUi({ forceSyncInputs: true });
      await renderCurrentPagePreview({ forceFit: false });

      if (matched === 0) {
        showToast(
          t("autofill.applyNoMatchToast", { ignored: ignored.length }),
          "warning"
        );
      } else if (ovList.length > 0) {
        showToast(
          t("autofill.applyOverflowToast", {
            matched,
            ids: ovList.join(", "),
          }),
          "warning",
          { durationMs: 7500 }
        );
      } else if (ignored.length > 0) {
        showToast(
          t("autofill.applyDoneIgnoredToast", {
            matched,
            ignored: ignored.length,
          }),
          "info"
        );
      } else {
        showToast(t("autofill.applyDoneToast", { matched }), "success");
      }
    } catch (err) {
      showJsonModalError(err?.message || t("common.error"));
    } finally {
      isAutofillBusy = false;
      autofillBusyAction = null;
      syncAutofillUi();
    }
  }

  async function autoFitAllRegions() {
    const a = api();
    if (!a || !docInfo || isAutofillBusy) return;
    if (regions.length === 0) {
      showToast(t("autofill.needRegionsToast"), "warning");
      return;
    }
    if (!regions.some((r) => r.text.trim())) {
      showToast(t("autofill.fitAllNeedTextToast"), "warning");
      return;
    }
    if (typeof a.auto_ajustar_todas_regioes !== "function") return;

    isAutofillBusy = true;
    autofillBusyAction = "fit_all";
    syncAutofillUi();
    try {
      const settings = getRenderSettings?.() || {};
      const res = await a.auto_ajustar_todas_regioes(
        docInfo.path,
        regions,
        settings.profile || "",
        pageAdjustments,
        buildAutofillRenderOptions()
      );
      if (!res?.ok) {
        showToast(formatBackendError(res, "common.error"), "error");
        return;
      }
      const nextRegions = Array.isArray(res.regions) ? res.regions : [];
      pushHistoryBeforeMutation();
      regions = nextRegions.map((r, idx) =>
        normalizeRegionFromBackend(r, `Q${idx + 1}`)
      );
      const ovList = Array.isArray(res.overflow_ids) ? res.overflow_ids : [];
      overflowIds = new Set(ovList);
      const count = Number(res.adjusted_count || 0);

      onChange?.();
      onAutosaveMilestone?.();
      syncAllUi({ forceSyncInputs: true });
      await renderCurrentPagePreview({ forceFit: false });

      if (ovList.length > 0) {
        showToast(
          t("autofill.fitAllOverflowToast", {
            count,
            ids: ovList.join(", "),
          }),
          "warning",
          { durationMs: 7500 }
        );
      } else {
        showToast(t("autofill.fitAllDoneToast", { count }), "success");
      }
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
    } finally {
      isAutofillBusy = false;
      autofillBusyAction = null;
      syncAutofillUi();
    }
  }

  autofillDetectBtn?.addEventListener("click", () => {
    detectRegionsAuto();
  });
  autofillPrepareBtn?.addEventListener("click", () => {
    prepareAiMap();
  });
  autofillPasteBtn?.addEventListener("click", () => {
    openJsonModal();
  });
  autofillFitAllBtn?.addEventListener("click", () => {
    autoFitAllRegions();
  });
  autofillBannerCloseBtn?.addEventListener("click", () => {
    preparedMapInfo = null;
    syncAutofillUi();
  });
  autofillBannerCopyBtn?.addEventListener("click", () => {
    copyPromptFromBanner();
  });
  autofillBannerOpenDirBtn?.addEventListener("click", async () => {
    const a = api();
    if (!a || !preparedMapInfo?.annotated_dir) return;
    try {
      const res = await a.open_in_os(preparedMapInfo.annotated_dir);
      if (!res?.ok) showToast(res?.error || t("common.error"), "error");
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
    }
  });
  autofillBannerTogglePromptBtn?.addEventListener("click", () => {
    if (!preparedMapInfo) return;
    preparedMapInfo.promptExpanded = !preparedMapInfo.promptExpanded;
    syncAutofillUi();
  });
  autofillModalCloseBtn?.addEventListener("click", () => {
    closeJsonModal();
  });
  autofillModalCancelBtn?.addEventListener("click", () => {
    closeJsonModal();
  });
  autofillModalEl?.addEventListener("click", (e) => {
    if (e.target === autofillModalEl) closeJsonModal();
  });
  autofillLoadJsonBtn?.addEventListener("click", () => {
    loadAnswersJsonFile();
  });
  autofillApplyBtn?.addEventListener("click", () => {
    applyPastedJson();
  });
  autofillJsonTextareaEl?.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
      e.preventDefault();
      applyPastedJson();
    }
  });

  // AcroForm deterministic detection (A4-04 Part 1)
  async function detectAcroformFields() {
    const a = api();
    if (!a || !docInfo || isMutatingDoc || isDetectingAcroform) return;
    if (typeof a.detect_pdf_acroform_regions !== "function") return;
    isDetectingAcroform = true;
    syncDocMutationUi();
    try {
      const res = await a.detect_pdf_acroform_regions(null);
      if (!res?.ok) {
        showToast(formatBackendError(res, "common.error"), "error");
        return;
      }
      if (!res.has_acroform || !Array.isArray(res.regions) || res.regions.length === 0) {
        showToast(t("regions.acroformNoneToast"), "info");
        return;
      }
      const added = [];
      for (const raw of res.regions) {
        const pIdx = clamp(
          Number.parseInt(raw.page_index ?? raw.page ?? 0, 10) || 0,
          0,
          Math.max(0, docInfo.page_count - 1)
        );
        const cand = normalizeRegionFromBackend(
          {
            ...raw,
            id: "tmp",
            page: pIdx,
            text: "",
          },
          "tmp"
        );
        const samePage = regions.filter((r) => r.page === pIdx);
        const alreadyInAdded = added.filter((r) => r.page === pIdx);
        if (
          samePage.some((r) => boxIoU(r, cand) > ACROFORM_DEDUP_IOU) ||
          alreadyInAdded.some((r) => boxIoU(r, cand) > ACROFORM_DEDUP_IOU)
        ) {
          continue;
        }
        added.push(cand);
      }
      if (added.length === 0) {
        showToast(t("regions.acroformAlreadyMappedToast"), "info");
        return;
      }
      pushHistoryBeforeMutation();
      const usedIds = new Set(regions.map((r) => r.id));
      for (const item of added) {
        let newId = `r_${nextRegionSeq++}`;
        while (usedIds.has(newId)) {
          newId = `r_${nextRegionSeq++}`;
        }
        usedIds.add(newId);
        item.id = newId;
        regions.push(item);
      }
      syncSequenceCounters();
      showBoxes = true;
      if (getPageRegions(currentPage).length === 0) {
        currentPage = added[0].page;
      }
      const pageRegs = getPageRegions(currentPage);
      selectedId = pageRegs.length > 0 ? pageRegs[0].id : null;
      onChange?.();
      onAutosaveMilestone?.();
      syncAllUi({ forceSyncInputs: true });
      refreshThumbnails();
      showToast(
        t("regions.acroformAddedToast", {
          count: added.length,
          pages: Array.isArray(res.pages_with_fields) ? res.pages_with_fields.length : 1,
        }),
        "success"
      );
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
    } finally {
      isDetectingAcroform = false;
      syncDocMutationUi();
    }
  }

  // Replicate regions modal (A4-04 Part 1)
  function showReplicateError(message) {
    if (!replicateErrorEl) return;
    if (!message) {
      replicateErrorEl.textContent = "";
      replicateErrorEl.classList.add("is-hidden");
      return;
    }
    replicateErrorEl.textContent = String(message);
    replicateErrorEl.classList.remove("is-hidden");
  }

  function syncReplicateModalControls() {
    if (replicateCustomRangeWrapEl && replicateTargetSelectEl) {
      replicateCustomRangeWrapEl.classList.toggle(
        "is-hidden",
        replicateTargetSelectEl.value !== "custom"
      );
    }
  }

  function openReplicateModal() {
    if (!replicateModalEl || !docInfo) return;
    if (docInfo.page_count <= 1) {
      showToast(t("regions.replicateNeedMultiPageToast"), "warning");
      return;
    }
    const pageRegs = getPageRegions(currentPage);
    if (pageRegs.length === 0) {
      showToast(t("regions.replicateNoSourceToast"), "warning");
      return;
    }
    if (replicateSourceSelectEl) {
      replicateSourceSelectEl.value = getSelectedRegion() ? "selected" : "page_all";
    }
    if (replicateTargetSelectEl) {
      replicateTargetSelectEl.value = "all";
    }
    if (replicateCustomRangeInputEl) {
      replicateCustomRangeInputEl.value = "";
    }
    if (replicateCopyTextChkEl) {
      replicateCopyTextChkEl.checked = false;
    }
    showReplicateError("");
    syncReplicateModalControls();
    replicateModalEl.classList.remove("is-hidden");
    stopReplicateFocusTrap = trapModalFocus(replicateModalEl, {
      onEscape: () => closeReplicateModal(),
    });
  }

  function closeReplicateModal() {
    if (!replicateModalEl) return;
    replicateModalEl.classList.add("is-hidden");
    stopReplicateFocusTrap?.();
    stopReplicateFocusTrap = null;
    showReplicateError("");
  }

  function confirmReplicateRegions() {
    if (!docInfo) return;
    const sourceMode =
      replicateSourceSelectEl?.value === "page_all" ? "page_all" : "selected";
    const sources =
      sourceMode === "selected"
        ? getSelectedRegion()
          ? [getSelectedRegion()]
          : []
        : getPageRegions(currentPage);
    if (sources.length === 0) {
      showReplicateError(t("regions.replicateNoSourceToast"));
      return;
    }

    const total = docInfo.page_count;
    const targetMode = replicateTargetSelectEl?.value || "all";
    let targetPages = [];
    if (targetMode === "all") {
      for (let i = 0; i < total; i += 1) {
        if (i !== currentPage) targetPages.push(i);
      }
    } else if (targetMode === "following") {
      for (let i = currentPage + 1; i < total; i += 1) {
        targetPages.push(i);
      }
    } else if (targetMode === "even") {
      for (let i = 0; i < total; i += 1) {
        if (i !== currentPage && (i + 1) % 2 === 0) targetPages.push(i);
      }
    } else if (targetMode === "odd") {
      for (let i = 0; i < total; i += 1) {
        if (i !== currentPage && (i + 1) % 2 === 1) targetPages.push(i);
      }
    } else if (targetMode === "custom") {
      const parsed = parsePageRange(
        replicateCustomRangeInputEl?.value || "",
        total,
        currentPage
      );
      if (!parsed.ok || parsed.pages.length === 0) {
        showReplicateError(t("regions.replicateInvalidRangeError", { max: total }));
        replicateCustomRangeInputEl?.focus();
        return;
      }
      targetPages = parsed.pages;
    }

    if (targetPages.length === 0) {
      showReplicateError(t("regions.replicateNoTargetToast"));
      return;
    }

    const copyText = Boolean(replicateCopyTextChkEl?.checked);
    const toCreate = [];
    for (const pIdx of targetPages) {
      const existingOnTarget = regions.filter((r) => r.page === pIdx);
      for (const src of sources) {
        if (existingOnTarget.some((r) => boxIoU(r, src) > REPLICATE_DEDUP_IOU)) {
          continue;
        }
        toCreate.push({
          ...src,
          page: pIdx,
          text: copyText ? src.text : "",
        });
      }
    }

    if (toCreate.length === 0) {
      closeReplicateModal();
      showToast(t("regions.replicateNoneAddedToast"), "info");
      return;
    }

    pushHistoryBeforeMutation();
    const usedIds = new Set(regions.map((r) => r.id));
    for (const item of toCreate) {
      let newId = `r_${nextRegionSeq++}`;
      while (usedIds.has(newId)) {
        newId = `r_${nextRegionSeq++}`;
      }
      usedIds.add(newId);
      item.id = newId;
      regions.push(item);
    }
    syncSequenceCounters();
    closeReplicateModal();
    onChange?.();
    syncAllUi();
    refreshThumbnails(targetPages);
    showToast(
      t("regions.replicateDoneToast", {
        count: toCreate.length,
        pages: targetPages.length,
      }),
      "success"
    );
  }

  detectAcroformBtn?.addEventListener("click", () => {
    detectAcroformFields();
  });
  replicateBtn?.addEventListener("click", () => {
    openReplicateModal();
  });
  replicateCloseBtn?.addEventListener("click", () => {
    closeReplicateModal();
  });
  replicateCancelBtn?.addEventListener("click", () => {
    closeReplicateModal();
  });
  replicateConfirmBtn?.addEventListener("click", () => {
    confirmReplicateRegions();
  });
  replicateTargetSelectEl?.addEventListener("change", () => {
    syncReplicateModalControls();
    showReplicateError("");
  });
  replicateModalEl?.addEventListener("click", (e) => {
    if (e.target === replicateModalEl) closeReplicateModal();
  });

  autoFitBtn?.addEventListener("click", async () => {
    const reg = getSelectedRegion();
    const a = api();
    if (!reg || !docInfo || !a || typeof a.auto_fit_region_scale !== "function") return;
    if (!reg.text.trim()) {
      showToast(t("comics.autoFitNeedTextToast"), "warning");
      return;
    }
    autoFitBtn.disabled = true;
    try {
      const settings = getRenderSettings?.() || {};
      const finishMode = settings.finish_mode || (settings.modo_escaneado ? "flat_scanner" : "clean");
      const penInstrument = settings.pen_instrument || "ballpoint";
      const payload = {
        ...settings,
        pen_instrument: penInstrument,
        finish_mode: finishMode,
        modo_escaneado: finishMode !== "clean",
        mode: "pdf_regions",
        regions,
        page_adjustments: pageAdjustments,
        pdf_document: docInfo,
      };
      const res = await a.auto_fit_region_scale(payload, reg.id);
      if (!res?.ok) {
        showToast(formatBackendError(res, "common.error"), "error");
        return;
      }
      pushHistoryBeforeMutation();
      reg.escala = Number(res.escala);
      onChange?.();
      renderDetailCard({ forceSyncInputs: true });
      await renderCurrentPagePreview({ forceFit: false });
      showToast(
        res.fits
          ? t("comics.autoFitDoneToast", { scale: Number(res.escala).toFixed(2) })
          : t("comics.autoFitTooLongToast", { scale: Number(res.escala).toFixed(2) }),
        res.fits ? "success" : "warning"
      );
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
    } finally {
      autoFitBtn.disabled = false;
    }
  });

  textInputEl?.addEventListener("input", () => {
    const reg = getSelectedRegion();
    if (!reg) return;
    reg.text = textInputEl.value.replace(/\r\n?/g, "\n");
    recordTextareaSelection();
    onChange?.();
    renderRegionsList();
    schedulePreviewRender();
  });

  textInputEl?.addEventListener("keyup", recordTextareaSelection);
  textInputEl?.addEventListener("mouseup", recordTextareaSelection);
  textInputEl?.addEventListener("select", recordTextareaSelection);

  window.addEventListener("keydown", (e) => {
    if (!isModeActive?.() || e.isComposing) return;
    if (hasOpenModal()) return;
    if (isEditableFocused()) return;

    const mod = e.ctrlKey || e.metaKey;
    if (mod && !e.altKey) {
      const key = e.key.toLowerCase();
      const isZ = e.code === "KeyZ" || key === "z";
      const isY = e.code === "KeyY" || key === "y";
      if (isZ && !e.shiftKey) {
        if (undoStack.length > 0) {
          e.preventDefault();
          undo();
        }
        return;
      }
      if (isY || (isZ && e.shiftKey)) {
        if (redoStack.length > 0) {
          e.preventDefault();
          redo();
        }
        return;
      }
    }

    if (!selectedId) return;
    if (e.key !== "Delete" && e.key !== "Backspace") return;
    e.preventDefault();
    deleteRegionById(selectedId);
  });

  return {
    hasDocument: () => Boolean(docInfo),
    isShowingBoxes: () => Boolean(showBoxes && docInfo),
    canUndo: () => undoStack.length > 0,
    canRedo: () => redoStack.length > 0,
    undo,
    redo,
    duplicateSelectedRegion,
    nudgeSelectedRegion,
    clearSelectionOrComparison,
    isComparingOriginal: () => Boolean(isComparingOriginal),
    shouldIgnorePan: (e) => {
      if (e?.button === 1 || preview?.isSpacePanActive?.()) return false;
      return Boolean(
        isModeActive?.() &&
          docInfo &&
          showBoxes &&
          overlayEl &&
          overlayEl.contains(e.target)
      );
    },
    syncOverlayLayout: () => {
      syncOverlayVisibility();
    },
    activate: () => {
      syncAllUi();
      if (docInfo) {
        refreshThumbnails();
        renderCurrentPagePreview({ forceFit: true });
      } else {
        preview.clear(t("regions.emptyPreview"), "regions.emptyPreview");
      }
    },
    deactivate: () => {
      clearTimeout(previewTimer);
      previewTimer = null;
      renderSeq += 1;
      thumbsSeq += 1;
      preview.setLoading(false);
      finishInteraction();
      isComparingOriginal = false;
      getStageHostEl()?.classList.remove("comparing-original");
      closeJsonModal({ force: true });
      closeReplicateModal();
      syncOverlayVisibility();
      thumbsRailEl?.classList.add("is-hidden");
    },
    loadDocumentFromDialog,
    loadDocumentFromPath,
    loadDocumentFromBase64,
    loadDocumentsFromPaths,
    loadDocumentsFromBase64,
    appendDocumentsFromDialog,
    moveCurrentPage,
    movePageTo,
    deleteCurrentPage,
    refreshThumbnails,
    goToPage,
    renderCurrentPagePreview,
    goToRelativePage: (delta) => goToPage(currentPage + Number(delta || 0)),
    scheduleGlobalAutoPreview,
    exportFilledPdf,
    wrapSelection,
    applyColor,
    clearColors,
    insertBlockSnippet,
    insertLatex,
    getPlainText,
    replacePlainText,
    getProjectData,
    loadProjectData,
    getLastPageMetrics: () => lastPageMetrics,
    refreshLabels: () => {
      syncAllUi();
      renderPresetOptions();
    },
  };
}
