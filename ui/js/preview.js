import { t } from "./i18n.js";

const MIN_ZOOM = 0.25;
const MAX_ZOOM = 3.0;
const ZOOM_STEP = 0.15;

function isInteractiveSpaceTarget(el) {
  if (!el || typeof el.tagName !== "string") return false;
  const tag = el.tagName.toUpperCase();
  if (
    tag === "INPUT" ||
    tag === "TEXTAREA" ||
    tag === "SELECT" ||
    tag === "BUTTON" ||
    tag === "SUMMARY" ||
    tag === "A"
  ) {
    return true;
  }
  return Boolean(el.isContentEditable);
}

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
  isRegionsMode = () => false,
  isAnyModalOpen = () => false,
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
  let isSpacePressed = false;
  let activePanPointerId = null;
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

  function hasOverflow() {
    if (pages.length === 0 || !imgEl.naturalWidth || !imgEl.naturalHeight) {
      return false;
    }
    const imgW = imgEl.naturalWidth * zoom;
    const imgH = imgEl.naturalHeight * zoom;
    return (
      imgW > viewportEl.clientWidth + 4 || imgH > viewportEl.clientHeight + 4
    );
  }

  function clampPan(nextX, nextY) {
    const imgW = (imgEl.naturalWidth || 0) * zoom;
    const imgH = (imgEl.naturalHeight || 0) * zoom;
    const slackX = isSpacePressed || isDragging ? 48 : 0;
    const slackY = isSpacePressed || isDragging ? 72 : 0;
    const maxPanX = Math.max(
      slackX,
      Math.max(0, (imgW - viewportEl.clientWidth) / 2) + 48
    );
    const maxPanY = Math.max(
      slackY,
      Math.max(0, (imgH - viewportEl.clientHeight) / 2) + 72
    );
    const x =
      imgW <= viewportEl.clientWidth + 4 && !isSpacePressed && !isDragging
        ? 0
        : Math.max(-maxPanX, Math.min(maxPanX, nextX));
    const y =
      imgH <= viewportEl.clientHeight + 4 && !isSpacePressed && !isDragging
        ? 0
        : Math.max(-maxPanY, Math.min(maxPanY, nextY));
    return { x, y };
  }

  function updatePanClasses() {
    const overflows = hasOverflow();
    const regionsMode = Boolean(isRegionsMode?.());
    const canLeftDrag = pages.length > 0 && !regionsMode && overflows;
    const canSpaceDrag = pages.length > 0 && isSpacePressed;
    const canPan = canLeftDrag || canSpaceDrag;
    viewportEl.classList.toggle("can-pan", canPan);
    viewportEl.classList.toggle("is-pannable", canPan);
    viewportEl.classList.toggle("is-space-pan", canSpaceDrag);
  }

  function updateTransform() {
    stageEl.style.transform = `translate(${panX}px, ${panY}px) scale(${zoom})`;
    stageEl.style.setProperty("--preview-zoom", String(zoom));
    zoomLabelEl.textContent = `${Math.round(zoom * 100)}%`;
    updatePanClasses();
  }

  function fitToViewport(options = {}) {
    if (!imgEl.naturalWidth || !imgEl.naturalHeight) return;
    const force = Boolean(options?.force);
    const preserveManualZoom =
      options?.preserveManualZoom !== undefined
        ? Boolean(options.preserveManualZoom)
        : !force;
    const padX = 36;
    const padY = 84;
    const availW = Math.max(120, viewportEl.clientWidth - padX);
    const availH = Math.max(120, viewportEl.clientHeight - padY);
    const ratio = Math.min(availW / imgEl.naturalWidth, availH / imgEl.naturalHeight);
    fitScale = clampZoom(ratio);
    if (preserveManualZoom && isManualZoom) {
      const clamped = clampPan(panX, panY);
      panX = clamped.x;
      panY = clamped.y;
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
      viewportEl.classList.remove("can-pan", "is-pannable", "is-space-pan");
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
    zoom = 1.0;
    panX = 0;
    panY = 0;
    stageEl.style.setProperty("--preview-zoom", "1");
    lastElapsedMs = null;
    lastMissing = [];
    if (externalNavHandler) {
      externalTotalPages = 0;
      externalPageIndex = 0;
    }
    const messageEl = emptyEl.querySelector(".preview-empty-message");
    const setEmptyMessage = (text) => {
      if (messageEl) {
        messageEl.textContent = text;
      } else {
        emptyEl.textContent = text;
      }
    };
    if (key) {
      emptyKey = key;
      emptyRawMessage = null;
      setEmptyMessage(t(emptyKey));
    } else if (message) {
      emptyKey = null;
      emptyRawMessage = message;
      setEmptyMessage(message);
    } else {
      emptyKey = "preview.empty";
      emptyRawMessage = null;
      setEmptyMessage(t(emptyKey));
    }
    renderPage();
    updateFooter();
  }

  function setZoom(nextZoom, anchor = null) {
    if (pages.length === 0) return;
    const prevZoom = zoom;
    const clampedZoom = clampZoom(nextZoom);
    isManualZoom = true;
    zoom = clampedZoom;

    if (clampedZoom <= fitScale * 1.02) {
      panX = 0;
      panY = 0;
    } else if (anchor && prevZoom > 0) {
      const rect = viewportEl.getBoundingClientRect();
      const relX = anchor.clientX - (rect.left + rect.width / 2);
      const relY = anchor.clientY - (rect.top + rect.height / 2);
      const ratio = clampedZoom / prevZoom;
      const nextPan = clampPan(
        relX - (relX - panX) * ratio,
        relY - (relY - panY) * ratio
      );
      panX = nextPan.x;
      panY = nextPan.y;
    } else {
      const nextPan = clampPan(panX, panY);
      panX = nextPan.x;
      panY = nextPan.y;
    }
    updateTransform();
  }

  prevBtn.disabled = true;
  nextBtn.disabled = true;
  stageEl.style.setProperty("--preview-zoom", String(zoom));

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

  // Smooth Ctrl + mouse wheel zoom & vertical/horizontal scroll when zoomed
  viewportEl.addEventListener(
    "wheel",
    (e) => {
      if (pages.length === 0) return;
      if (e.ctrlKey) {
        e.preventDefault();
        const clampedDelta = Math.max(-160, Math.min(160, -e.deltaY));
        const scaleFactor =
          Math.abs(e.deltaY) < 40
            ? Math.exp(clampedDelta * 0.003)
            : Math.exp(clampedDelta * 0.0012);
        const nextZoom = Math.round(zoom * scaleFactor * 1000) / 1000;
        setZoom(nextZoom, { clientX: e.clientX, clientY: e.clientY });
        return;
      }

      if (!hasOverflow()) return;
      e.preventDefault();
      const dx = e.shiftKey ? -e.deltaY : -e.deltaX;
      const dy = e.shiftKey ? 0 : -e.deltaY;
      const nextPan = clampPan(panX + dx, panY + dy);
      panX = nextPan.x;
      panY = nextPan.y;
      updateTransform();
    },
    { passive: false }
  );

  // Space-to-pan keyboard toggle (ignored inside editable/interactive controls)
  window.addEventListener("keydown", (e) => {
    if (
      e.code !== "Space" ||
      e.ctrlKey ||
      e.metaKey ||
      e.altKey ||
      pages.length === 0 ||
      isAnyModalOpen?.()
    ) {
      return;
    }
    if (
      isInteractiveSpaceTarget(document.activeElement) ||
      isInteractiveSpaceTarget(e.target)
    ) {
      return;
    }
    e.preventDefault();
    if (!isSpacePressed) {
      isSpacePressed = true;
      updatePanClasses();
    }
  });

  window.addEventListener("keyup", (e) => {
    if (e.code === "Space" && isSpacePressed) {
      isSpacePressed = false;
      updatePanClasses();
    }
  });

  // Prevent browser/WebView2 middle-click autoscroll icon over the preview stage
  viewportEl.addEventListener("mousedown", (e) => {
    if (e.button === 1 && pages.length > 0) {
      e.preventDefault();
    }
  });

  // Ergonomic pointer pan:
  // - Continuous mode: left drag when zoomed, Space + drag, or middle button
  // - Regions mode: Space + drag or middle button ONLY (never intercepts plain left click)
  viewportEl.addEventListener("pointerdown", (e) => {
    if (pages.length === 0) return;
    const isMiddle = e.button === 1;
    const isLeft = e.button === 0;
    if (!isMiddle && !isLeft) return;

    const regionsMode = Boolean(isRegionsMode?.());
    const spacePan = isLeft && isSpacePressed;

    if (isLeft && !spacePan) {
      if (regionsMode) return;
      if (typeof shouldIgnorePan === "function" && shouldIgnorePan(e)) return;
      if (!viewportEl.classList.contains("is-pannable")) return;
    }

    e.preventDefault();
    viewportEl.focus?.({ preventScroll: true });
    isDragging = true;
    activePanPointerId = e.pointerId;
    dragStartX = e.clientX;
    dragStartY = e.clientY;
    dragOriginPanX = panX;
    dragOriginPanY = panY;
    try {
      viewportEl.setPointerCapture?.(e.pointerId);
    } catch {
      // Ignore capture errors
    }
    viewportEl.classList.add("is-panning", "is-dragging");
  });

  viewportEl.addEventListener("pointermove", (e) => {
    if (!isDragging) return;
    if (activePanPointerId !== null && e.pointerId !== activePanPointerId) {
      return;
    }
    const nextPan = clampPan(
      dragOriginPanX + (e.clientX - dragStartX),
      dragOriginPanY + (e.clientY - dragStartY)
    );
    panX = nextPan.x;
    panY = nextPan.y;
    updateTransform();
  });

  function finishPan(pointerId = null) {
    const isBlurOrReset =
      pointerId === null || pointerId === undefined || pointerId instanceof Event;
    if (isBlurOrReset && isSpacePressed) {
      isSpacePressed = false;
    }
    if (!isDragging) {
      if (isBlurOrReset) updatePanClasses();
      return;
    }
    if (
      !isBlurOrReset &&
      activePanPointerId !== null &&
      pointerId !== activePanPointerId
    ) {
      return;
    }
    const releasedId = activePanPointerId;
    isDragging = false;
    activePanPointerId = null;
    try {
      if (releasedId !== null && viewportEl.hasPointerCapture?.(releasedId)) {
        viewportEl.releasePointerCapture(releasedId);
      }
    } catch {
      // Ignore release errors
    }
    viewportEl.classList.remove("is-panning", "is-dragging");
    updatePanClasses();
  }

  viewportEl.addEventListener("pointerup", (e) => finishPan(e.pointerId));
  viewportEl.addEventListener("pointercancel", (e) => finishPan(e.pointerId));
  viewportEl.addEventListener("lostpointercapture", (e) =>
    finishPan(e.pointerId)
  );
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
    zoomIn: () => setZoom(zoom + ZOOM_STEP),
    zoomOut: () => setZoom(zoom - ZOOM_STEP),
    resetZoom: () => fitToViewport({ force: true }),
    getZoom: () => zoom,
    isSpacePanActive: () => isSpacePressed,
    syncInteractionMode: () => updatePanClasses(),
    refreshLabels: () => {
      if (pages.length === 0) {
        const message = emptyKey
          ? t(emptyKey)
          : emptyRawMessage || t("preview.empty");
        const messageEl = emptyEl.querySelector(".preview-empty-message");
        if (messageEl) messageEl.textContent = message;
        else emptyEl.textContent = message;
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
