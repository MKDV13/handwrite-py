import { t } from "./i18n.js";

const MIN_ZOOM = 0.25;
const MAX_ZOOM = 3.0;
const ZOOM_STEP = 0.15;

export function createPreview({
  viewportEl,
  stageEl,
  imgEl,
  emptyEl,
  loadingEl,
  pageLabelEl,
  prevBtn,
  nextBtn,
  zoomOutBtn,
  zoomInBtn,
  zoomLabelEl,
  fitBtn,
  refreshBtn,
  statusTimeEl,
  missingBadgeEl,
  onRefresh,
  shouldIgnorePan = null,
}) {
  let pages = [];
  let currentIndex = 0;
  let externalTotalPages = null;
  let externalPageIndex = 0;
  let externalNavHandler = null;
  let zoom = 1.0;
  let fitScale = 1.0;
  let isManualZoom = false;
  let panX = 0;
  let panY = 0;
  let isDragging = false;
  let dragStartX = 0;
  let dragStartY = 0;
  let dragOriginPanX = 0;
  let dragOriginPanY = 0;
  let lastElapsedMs = null;
  let lastMissing = [];
  let emptyKey = "preview.empty";
  let emptyRawMessage = null;

  function clampZoom(val) {
    return Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, val));
  }

  function updateTransform() {
    stageEl.style.transform = `translate(${panX}px, ${panY}px) scale(${zoom})`;
    zoomLabelEl.textContent = `${Math.round(zoom * 100)}%`;

    const imgW = (imgEl.naturalWidth || 0) * zoom;
    const imgH = (imgEl.naturalHeight || 0) * zoom;
    const overflows =
      pages.length > 0 &&
      (imgW > viewportEl.clientWidth + 4 || imgH > viewportEl.clientHeight + 4);
    viewportEl.classList.toggle("is-pannable", overflows);
  }

  function fitToViewport(options = {}) {
    if (!imgEl.naturalWidth || !imgEl.naturalHeight) return;
    const force = Boolean(options?.force);
    const preserveManualZoom =
      options?.preserveManualZoom !== undefined
        ? Boolean(options.preserveManualZoom)
        : !force;
    const pad = 28;
    const availW = Math.max(120, viewportEl.clientWidth - pad);
    const availH = Math.max(120, viewportEl.clientHeight - pad);
    const ratio = Math.min(availW / imgEl.naturalWidth, availH / imgEl.naturalHeight);
    fitScale = clampZoom(ratio);
    if (preserveManualZoom && isManualZoom) {
      updateTransform();
      return;
    }
    isManualZoom = false;
    zoom = fitScale;
    panX = 0;
    panY = 0;
    updateTransform();
  }

  function renderPage(options = {}) {
    const forceFit = options?.forceFit !== undefined ? Boolean(options.forceFit) : true;
    const total = externalNavHandler ? (externalTotalPages || 0) : pages.length;
    const activeIdx = externalNavHandler ? externalPageIndex : currentIndex;

    if (total === 0 || pages.length === 0) {
      stageEl.classList.add("is-hidden");
      emptyEl.classList.remove("is-hidden");
      pageLabelEl.textContent = t("preview.pageCounter", { current: 0, total: 0 });
      prevBtn.disabled = true;
      nextBtn.disabled = true;
      viewportEl.classList.remove("is-pannable");
      return;
    }

    currentIndex = externalNavHandler
      ? 0
      : Math.max(0, Math.min(currentIndex, pages.length - 1));
    emptyEl.classList.add("is-hidden");
    stageEl.classList.remove("is-hidden");

    const src = pages[currentIndex];
    if (imgEl.src !== src) {
      imgEl.onload = () => {
        if (forceFit) {
          fitToViewport({ force: true });
        } else {
          fitToViewport({ preserveManualZoom: true });
        }
      };
      imgEl.src = src;
    } else if (forceFit) {
      fitToViewport({ force: true });
    } else {
      updateTransform();
    }

    pageLabelEl.textContent = t("preview.pageCounter", {
      current: activeIdx + 1,
      total,
    });
    prevBtn.disabled = activeIdx <= 0;
    nextBtn.disabled = activeIdx >= total - 1;
  }

  function updateFooter() {
    statusTimeEl.textContent =
      lastElapsedMs !== null
        ? t("preview.elapsed", { ms: Math.round(lastElapsedMs) })
        : "—";

    if (lastMissing.length > 0) {
      const sample = lastMissing.slice(0, 8).join(" ");
      const suffix = lastMissing.length > 8 ? "…" : "";
      missingBadgeEl.textContent = t("preview.missingChars", {
        count: lastMissing.length,
        chars: `${sample}${suffix}`,
      });
      missingBadgeEl.title = lastMissing.join(" ");
      missingBadgeEl.classList.remove("is-hidden");
    } else {
      missingBadgeEl.classList.add("is-hidden");
    }
  }

  function setLoading(loading) {
    loadingEl.classList.toggle("is-hidden", !loading);
    refreshBtn.disabled = loading;
  }

  function setResult(result) {
    if (result?.cancelled) return;
    if (Array.isArray(result?.pages)) {
      pages = result.pages;
    } else if (result?.image) {
      pages = [result.image];
    } else {
      pages = [];
    }
    currentIndex = 0;
    lastElapsedMs =
      typeof result?.elapsed_ms === "number" ? result.elapsed_ms : null;
    lastMissing = Array.isArray(result?.ausentes) ? result.ausentes : [];
    renderPage({ forceFit: true });
    updateFooter();
  }

  function setSingleImage(
    src,
    {
      pageIndex = 0,
      totalPages = 1,
      elapsedMs = null,
      missing = [],
      forceFit = false,
    } = {}
  ) {
    pages = src ? [src] : [];
    currentIndex = 0;
    externalPageIndex = Math.max(0, Number(pageIndex) || 0);
    externalTotalPages = Math.max(0, Number(totalPages) || 0);
    lastElapsedMs = typeof elapsedMs === "number" ? elapsedMs : null;
    lastMissing = Array.isArray(missing) ? missing : [];
    renderPage({ forceFit });
    updateFooter();
  }

  function setExternalNavHandler(handler) {
    externalNavHandler = typeof handler === "function" ? handler : null;
    if (!externalNavHandler) {
      externalTotalPages = null;
      externalPageIndex = 0;
    }
  }

  function clear(message = null, key = null) {
    pages = [];
    currentIndex = 0;
    isManualZoom = false;
    lastElapsedMs = null;
    lastMissing = [];
    if (externalNavHandler) {
      externalTotalPages = 0;
      externalPageIndex = 0;
    }
    if (key) {
      emptyKey = key;
      emptyRawMessage = null;
      emptyEl.textContent = t(emptyKey);
    } else if (message) {
      emptyKey = null;
      emptyRawMessage = message;
      emptyEl.textContent = message;
    } else {
      emptyKey = "preview.empty";
      emptyRawMessage = null;
      emptyEl.textContent = t(emptyKey);
    }
    renderPage();
    updateFooter();
  }

  function setZoom(nextZoom) {
    if (pages.length === 0) return;
    isManualZoom = true;
    zoom = clampZoom(nextZoom);
    if (zoom <= fitScale * 1.02) {
      panX = 0;
      panY = 0;
    }
    updateTransform();
  }

  prevBtn.disabled = true;
  nextBtn.disabled = true;

  // Controls
  prevBtn.addEventListener("click", () => {
    if (externalNavHandler) {
      if (externalPageIndex > 0) {
        externalNavHandler(externalPageIndex - 1);
      }
      return;
    }
    if (currentIndex > 0) {
      currentIndex -= 1;
      renderPage();
    }
  });

  nextBtn.addEventListener("click", () => {
    if (externalNavHandler) {
      const total = externalTotalPages || 0;
      if (externalPageIndex < total - 1) {
        externalNavHandler(externalPageIndex + 1);
      }
      return;
    }
    if (currentIndex < pages.length - 1) {
      currentIndex += 1;
      renderPage();
    }
  });

  zoomOutBtn.addEventListener("click", () => setZoom(zoom - ZOOM_STEP));
  zoomInBtn.addEventListener("click", () => setZoom(zoom + ZOOM_STEP));
  fitBtn.addEventListener("click", () => fitToViewport({ force: true }));
  refreshBtn.addEventListener("click", () => onRefresh?.());

  // Ctrl + mouse wheel zoom
  viewportEl.addEventListener(
    "wheel",
    (e) => {
      if (!e.ctrlKey || pages.length === 0) return;
      e.preventDefault();
      const delta = e.deltaY < 0 ? ZOOM_STEP : -ZOOM_STEP;
      setZoom(zoom + delta);
    },
    { passive: false }
  );

  // Drag to pan when zoomed
  viewportEl.addEventListener("mousedown", (e) => {
    if (e.button !== 0 || pages.length === 0) return;
    if (typeof shouldIgnorePan === "function" && shouldIgnorePan(e)) return;
    if (!viewportEl.classList.contains("is-pannable")) return;
    isDragging = true;
    dragStartX = e.clientX;
    dragStartY = e.clientY;
    dragOriginPanX = panX;
    dragOriginPanY = panY;
    viewportEl.classList.add("is-dragging");
  });

  window.addEventListener("mousemove", (e) => {
    if (!isDragging) return;
    panX = dragOriginPanX + (e.clientX - dragStartX);
    panY = dragOriginPanY + (e.clientY - dragStartY);
    updateTransform();
  });

  function finishPan() {
    if (!isDragging) return;
    isDragging = false;
    viewportEl.classList.remove("is-dragging");
  }

  window.addEventListener("mouseup", finishPan);
  window.addEventListener("blur", finishPan);

  window.addEventListener("resize", () => {
    if (pages.length > 0) {
      fitToViewport();
    }
  });

  return {
    setLoading,
    setResult,
    setSingleImage,
    setExternalNavHandler,
    clear,
    fitToViewport,
    refreshLabels: () => {
      if (pages.length === 0) {
        emptyEl.textContent = emptyKey
          ? t(emptyKey)
          : emptyRawMessage || t("preview.empty");
      }
      const total = externalNavHandler ? (externalTotalPages || 0) : pages.length;
      const activeIdx = externalNavHandler ? externalPageIndex : currentIndex;
      pageLabelEl.textContent = t("preview.pageCounter", {
        current: total > 0 ? activeIdx + 1 : 0,
        total,
      });
      updateFooter();
    },
  };
}
