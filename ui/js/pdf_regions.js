import { t } from "./i18n.js";

const MIN_DRAW_W = 0.015;
const MIN_DRAW_H = 0.015;
const MIN_BOX_W = 0.02;
const MIN_BOX_H = 0.015;
const PREVIEW_DEBOUNCE_MS = 280;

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
  api,
  preview,
  showToast,
  confirmAction = null,
  onChange,
  onPageMetrics = null,
  getRenderSettings,
  isModeActive,
  onInvalidHex = null,
  isAnyModalOpen = null,
}) {
  const {
    loadDocBtn,
    appendPagesBtn,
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
  } = elements;

  let docInfo = null; // { name, path, is_pdf, page_count, has_mixed_sizes, pages }
  let currentPage = 0;
  let lastPageMetrics = null;
  let regions = [];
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

  function hasOpenModal() {
    if (isAnyModalOpen?.()) return true;
    for (const id of ["modal-confirm", "modal-new-profile", "modal-digital-pad"]) {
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
    if (movePagePrevBtn) movePagePrevBtn.disabled = !hasDoc || currentPage <= 0;
    if (movePageNextBtn)
      movePageNextBtn.disabled = !hasDoc || currentPage >= total - 1;
    if (deletePageBtn) deletePageBtn.disabled = !hasDoc || total <= 1;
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
    regionsEmptyEl.classList.toggle("is-hidden", pageRegs.length > 0);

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

      const lbl = document.createElement("span");
      lbl.className = "region-box-label";
      lbl.textContent = overflowIds.has(reg.id)
        ? `${reg.label} · ${t("regions.overflowBadge")}`
        : reg.label;
      box.appendChild(lbl);

      for (const dir of ["nw", "ne", "sw", "se"]) {
        const handle = document.createElement("div");
        handle.className = `region-handle is-${dir}`;
        handle.dataset.handle = dir;
        handle.dataset.regionId = reg.id;
        box.appendChild(handle);
      }

      overlayEl.appendChild(box);
    }
  }

  function syncAllUi(options = {}) {
    updateDocLabel();
    renderRegionsList();
    renderOverlayBoxes();
    renderDetailCard(options);
  }

  function schedulePreviewRender() {
    clearTimeout(previewTimer);
    if (!docInfo || !isModeActive?.()) return;
    previewTimer = setTimeout(() => {
      renderCurrentPagePreview({ forceFit: false });
    }, PREVIEW_DEBOUNCE_MS);
  }

  function deleteRegionById(regId) {
    const idx = regions.findIndex((r) => r.id === regId);
    if (idx < 0) return;
    regions.splice(idx, 1);
    overflowIds.delete(regId);
    if (selectedId === regId) {
      const samePage = getPageRegions(currentPage);
      selectedId = samePage.length > 0 ? samePage[samePage.length - 1].id : null;
    }
    onChange?.();
    syncAllUi();
    schedulePreviewRender();
  }

  function duplicateSelectedRegion() {
    const reg = getSelectedRegion();
    if (!reg) return;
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
      const x0 = Math.min(state.startX, state.curX);
      const y0 = Math.min(state.startY, state.curY);
      const w = Math.abs(state.curX - state.startX);
      const h = Math.abs(state.curY - state.startY);
      if (w >= MIN_DRAW_W && h >= MIN_DRAW_H) {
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
      onChange?.();
      syncAllUi();
      schedulePreviewRender();
    }
  }

  function bindOverlayEvents() {
    if (!overlayEl) return;

    overlayEl.addEventListener("pointerdown", (e) => {
      if (e.button !== 0 || !isModeActive?.() || !docInfo || !showBoxes) return;
      e.preventDefault();
      e.stopPropagation();

      const pt = toNormalizedPoint(e);
      const handleEl = e.target.closest?.(".region-handle");
      if (handleEl && handleEl.dataset.regionId) {
        const reg = regions.find((r) => r.id === handleEl.dataset.regionId);
        if (!reg) return;
        selectedId = reg.id;
        renderRegionsList();
        renderOverlayBoxes();
        renderDetailCard();
        activeInteraction = {
          mode: "resize",
          pointerId: e.pointerId,
          regionId: reg.id,
          handle: handleEl.dataset.handle,
          startX: pt.x,
          startY: pt.y,
          origRect: { x: reg.x, y: reg.y, w: reg.w, h: reg.h },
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
          moved: false,
        };
        try {
          overlayEl.setPointerCapture?.(e.pointerId);
        } catch {
          // Ignore capture errors
        }
        return;
      }

      // Start drawing a new region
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
        let x0 = o.x;
        let y0 = o.y;
        let x1 = o.x + o.w;
        let y1 = o.y + o.h;
        const h = activeInteraction.handle;
        if (h.includes("w")) x0 = clamp(pt.x, 0, x1 - MIN_BOX_W);
        if (h.includes("e")) x1 = clamp(pt.x, x0 + MIN_BOX_W, 1);
        if (h.includes("n")) y0 = clamp(pt.y, 0, y1 - MIN_BOX_H);
        if (h.includes("s")) y1 = clamp(pt.y, y0 + MIN_BOX_H, 1);

        reg.x = round6(x0);
        reg.y = round6(y0);
        reg.w = round6(Math.max(MIN_BOX_W, x1 - x0));
        reg.h = round6(Math.max(MIN_BOX_H, y1 - y0));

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
    docInfo = buildDocInfoFromMeta(res.document);
    currentPage = clamp(Number(targetPage) || 0, 0, Math.max(0, docInfo.page_count - 1));
    overflowIds = new Set();
    if (!keepRegions) {
      regions = [];
      selectedId = null;
      nextRegionSeq = 1;
      nextLabelSeq = 1;
    } else {
      const samePage = getPageRegions(currentPage);
      selectedId = samePage.length > 0 ? samePage[0].id : null;
    }
    syncAllUi({ forceSyncInputs: true });
    emitPageMetrics();
    if (!isModeActive?.()) return;
    const settings = getRenderSettings?.() || {};
    const usingTargetSize =
      settings.page_size_preset && settings.page_size_preset !== "original";
    if (!usingTargetSize && res.page_image) {
      preview.setSingleImage(res.page_image, {
        pageIndex: currentPage,
        totalPages: docInfo.page_count,
        forceFit: true,
      });
    }
    if (usingTargetSize || (keepRegions && getPageRegions(currentPage).some((r) => r.text.trim()))) {
      await renderCurrentPagePreview({ forceFit: true });
    }
  }

  async function loadDocumentFromDialog() {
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
        showToast(res?.error || t("common.error"), "error");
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

  async function loadDocumentsFromPaths(paths) {
    const a = api();
    if (!a || !Array.isArray(paths) || paths.length === 0) return false;
    if (paths.length === 1) return loadDocumentFromPath(paths[0]);
    if (typeof a.load_pdf_regions_documents !== "function") {
      return loadDocumentFromPath(paths[0]);
    }
    try {
      const res = await a.load_pdf_regions_documents(paths);
      if (!res?.ok || !res.document) {
        showToast(res?.error || t("common.error"), "error");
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

  async function loadDocumentsFromBase64(files) {
    const a = api();
    if (!a || !Array.isArray(files) || files.length === 0) return false;
    if (files.length === 1) {
      return loadDocumentFromBase64(files[0].name, files[0].data_b64);
    }
    if (typeof a.load_pdf_regions_documents_base64 !== "function") {
      return loadDocumentFromBase64(files[0].name, files[0].data_b64);
    }
    try {
      const res = await a.load_pdf_regions_documents_base64(files);
      if (!res?.ok || !res.document) {
        showToast(res?.error || t("common.error"), "error");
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

  async function appendDocumentsFromDialog() {
    const a = api();
    if (!a || typeof a.append_pdf_regions_documents !== "function") return false;
    try {
      const res = await a.append_pdf_regions_documents();
      if (res?.cancelled) return false;
      if (!res?.ok || !res.document) {
        showToast(res?.error || t("common.error"), "error");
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

  async function moveCurrentPage(delta) {
    const a = api();
    if (!a || !docInfo || typeof a.move_pdf_regions_page !== "function") return false;
    const fromIdx = currentPage;
    const toIdx = clamp(fromIdx + delta, 0, Math.max(0, docInfo.page_count - 1));
    if (toIdx === fromIdx) return false;
    try {
      const res = await a.move_pdf_regions_page(fromIdx, toIdx);
      if (!res?.ok || !res.document) {
        showToast(res?.error || t("common.error"), "error");
        return false;
      }
      // Remap region page indices to match the new page order
      for (const reg of regions) {
        if (reg.page === fromIdx) {
          reg.page = toIdx;
        } else if (fromIdx < toIdx && reg.page > fromIdx && reg.page <= toIdx) {
          reg.page -= 1;
        } else if (fromIdx > toIdx && reg.page >= toIdx && reg.page < fromIdx) {
          reg.page += 1;
        }
      }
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
  }

  async function deleteCurrentPage() {
    const a = api();
    if (!a || !docInfo || docInfo.page_count <= 1) return false;
    if (typeof a.delete_pdf_regions_page !== "function") return false;
    const pageRegs = getPageRegions(currentPage);
    if (pageRegs.length > 0 && typeof confirmAction === "function") {
      const confirmed = await confirmAction(
        t("regions.deletePageConfirmTitle"),
        t("regions.deletePageConfirm", { page: currentPage + 1 })
      );
      if (!confirmed) return false;
    }
    const delIdx = currentPage;
    try {
      const res = await a.delete_pdf_regions_page(delIdx);
      if (!res?.ok || !res.document) {
        showToast(res?.error || t("common.error"), "error");
        return false;
      }
      regions = regions.filter((r) => r.page !== delIdx);
      for (const reg of regions) {
        if (reg.page > delIdx) reg.page -= 1;
      }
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
  }

  async function loadDocumentFromPath(path) {
    const a = api();
    if (!a || typeof a.load_pdf_regions_document !== "function") return false;
    try {
      const res = await a.load_pdf_regions_document(path);
      if (!res?.ok || !res.document) {
        showToast(res?.error || t("common.error"), "error");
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

  async function loadDocumentFromBase64(filename, contentB64) {
    const a = api();
    if (!a || typeof a.load_pdf_regions_document_base64 !== "function") return false;
    try {
      const res = await a.load_pdf_regions_document_base64(filename, contentB64);
      if (!res?.ok || !res.document) {
        showToast(res?.error || t("common.error"), "error");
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

  async function renderCurrentPagePreview({ forceFit = false } = {}) {
    if (!isModeActive?.()) return;
    const a = api();
    if (!a || !docInfo) {
      preview.clear(t("regions.emptyPreview"), "regions.emptyPreview");
      return;
    }
    const reqId = ++renderSeq;
    const settings = getRenderSettings?.() || {};
    const hasContent = getPageRegions(currentPage).some((r) => r.text.trim());

    preview.setLoading(true);
    try {
      if (!hasContent && typeof a.get_pdf_regions_page === "function") {
        const resBase = await a.get_pdf_regions_page(
          currentPage,
          120,
          null,
          settings.page_size_preset || "original",
          settings.page_width_mm ?? null,
          settings.page_height_mm ?? null,
          settings.page_orientation || "portrait",
          settings.page_fit_mode || "contain"
        );
        if (reqId !== renderSeq || !isModeActive?.()) return;
        if (!resBase?.ok) {
          showToast(resBase?.error || t("common.error"), "error");
          return;
        }
        overflowIds = new Set(
          Array.from(overflowIds).filter((id) => {
            const reg = regions.find((r) => r.id === id);
            return reg && reg.page !== currentPage;
          })
        );
        preview.setSingleImage(resBase.page_image, {
          pageIndex: currentPage,
          totalPages: docInfo.page_count,
          forceFit,
        });
        emitPageMetrics(resBase.page_width_mm ?? null, resBase.page_height_mm ?? null);
        syncAllUi();
        return;
      }

      const payload = {
        ...settings,
        mode: "pdf_regions",
        page_index: currentPage,
        regions,
        pdf_document: docInfo,
      };
      const res = await a.render_pdf_regions_preview(payload);
      if (reqId !== renderSeq || !isModeActive?.()) return;
      if (!res?.ok) {
        showToast(res?.error || t("common.error"), "error");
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

      preview.setSingleImage(res.page_image, {
        pageIndex: currentPage,
        totalPages: res.page_count || docInfo.page_count,
        elapsedMs: res.elapsed_ms,
        missing: res.ausentes || [],
        forceFit,
      });
      emitPageMetrics(res.page_width_mm ?? null, res.page_height_mm ?? null);
      syncAllUi();
    } catch (err) {
      if (reqId !== renderSeq || !isModeActive?.()) return;
      showToast(err?.message || t("common.error"), "error");
    } finally {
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
      const dlg = await a.save_pdf_dialog("lista_preenchida.pdf");
      if (!dlg?.ok) {
        showToast(dlg?.error || t("common.error"), "error");
        return;
      }
      if (dlg.cancelled || !dlg.path) return;

      const settings = getRenderSettings?.() || {};
      const payload = {
        ...settings,
        mode: "pdf_regions",
        regions,
        pdf_document: docInfo,
      };
      const res = await a.export_pdf_regions(payload, dlg.path);
      if (!res?.ok) {
        if (!res?.cancelled) {
          showToast(res?.error || t("common.error"), "error");
        }
        return;
      }

      const ovList = Array.isArray(res.overflow_ids) ? res.overflow_ids : [];
      overflowIds = new Set(ovList);
      syncAllUi();

      if (ovList.length > 0) {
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
      await a.open_in_os(res.pdf);
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
    } finally {
      if (exportBtn) exportBtn.disabled = false;
    }
  }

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
    reg.cor_hex = norm;
    onChange?.();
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
    reg.cor_hex = null;
    reg.text = cleaned;
    if (textInputEl) {
      textInputEl.value = cleaned;
    }
    if (hadColor || textChanged) {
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

  function getProjectData() {
    return {
      regions: regions.map((r) => ({ ...r })),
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
    nextRegionSeq = 1;
    nextLabelSeq = 1;
    syncSequenceCounters();
    overflowIds = new Set();
    currentPage = 0;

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
      if (docInfo && pdfDocInfo?.page_image) {
        preview.setSingleImage(pdfDocInfo.page_image, {
          pageIndex: 0,
          totalPages: docInfo.page_count,
          forceFit: true,
        });
        if (samePage.some((r) => r.text.trim())) {
          return renderCurrentPagePreview({ forceFit: true });
        }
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
    reg.cor_hex = colorSelectEl.value ? normalizeHex(colorSelectEl.value) : null;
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
      reg.espacamento_linha_mm = clamped;
    }
    onChange?.();
    schedulePreviewRender();
  });

  alignSelectEl?.addEventListener("change", () => {
    const reg = getSelectedRegion();
    if (!reg) return;
    const next = String(alignSelectEl.value || "left").toLowerCase();
    reg.align = REGION_ALIGNS.has(next) ? next : "left";
    onChange?.();
    schedulePreviewRender();
  });

  valignSelectEl?.addEventListener("change", () => {
    const reg = getSelectedRegion();
    if (!reg) return;
    const next = String(valignSelectEl.value || "top").toLowerCase();
    reg.valign = REGION_VALIGNS.has(next) ? next : "top";
    onChange?.();
    schedulePreviewRender();
  });

  bgFillSelectEl?.addEventListener("change", () => {
    const reg = getSelectedRegion();
    if (!reg) return;
    const next = String(bgFillSelectEl.value || "transparent").toLowerCase();
    reg.bg_fill = REGION_BG_FILLS.has(next) ? next : "transparent";
    onChange?.();
    schedulePreviewRender();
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
    if (!isModeActive?.() || !selectedId) return;
    if (e.key !== "Delete" && e.key !== "Backspace") return;
    if (hasOpenModal()) return;
    if (isEditableFocused()) return;
    e.preventDefault();
    deleteRegionById(selectedId);
  });

  return {
    hasDocument: () => Boolean(docInfo),
    isShowingBoxes: () => Boolean(showBoxes && docInfo),
    shouldIgnorePan: (e) =>
      Boolean(
        isModeActive?.() &&
          docInfo &&
          showBoxes &&
          overlayEl &&
          overlayEl.contains(e.target)
      ),
    activate: () => {
      syncAllUi();
      if (docInfo) {
        renderCurrentPagePreview({ forceFit: true });
      } else {
        preview.clear(t("regions.emptyPreview"), "regions.emptyPreview");
      }
    },
    deactivate: () => {
      clearTimeout(previewTimer);
      previewTimer = null;
      renderSeq += 1;
      preview.setLoading(false);
      finishInteraction();
      syncOverlayVisibility();
    },
    loadDocumentFromDialog,
    loadDocumentFromPath,
    loadDocumentFromBase64,
    loadDocumentsFromPaths,
    loadDocumentsFromBase64,
    appendDocumentsFromDialog,
    moveCurrentPage,
    deleteCurrentPage,
    goToPage,
    renderCurrentPagePreview,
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
    refreshLabels: () => syncAllUi(),
  };
}
