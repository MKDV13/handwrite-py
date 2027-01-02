function isTextEntryTarget(target) {
  if (!target || typeof target.tagName !== "string") return false;
  const tag = target.tagName.toUpperCase();
  return (
    tag === "INPUT" ||
    tag === "TEXTAREA" ||
    tag === "SELECT" ||
    Boolean(target.isContentEditable)
  );
}

function isMultilineTextTarget(target) {
  if (!target || typeof target.tagName !== "string") return false;
  return (
    target.tagName.toUpperCase() === "TEXTAREA" ||
    Boolean(target.isContentEditable)
  );
}

export function createShortcuts({
  getActiveView,
  getWriteMode,
  isModalOpen,
  isPopoverOpen,
  closePopover,
  openProject,
  saveAs,
  exportPdf,
  refreshPreview,
  zoomIn,
  zoomOut,
  fitPreview,
  duplicateRegion,
  nudgeRegion,
  navigatePage,
  clearRegionSelection,
}) {
  function onKeyDown(event) {
    if (event.key === "Escape") {
      if (isModalOpen?.()) return;
      if (isPopoverOpen?.()) {
        event.preventDefault();
        event.stopPropagation();
        closePopover?.();
        return;
      }
      if (
        getActiveView?.() === "write" &&
        getWriteMode?.() === "pdf_regions" &&
        clearRegionSelection?.()
      ) {
        event.preventDefault();
        event.stopPropagation();
      }
      return;
    }

    const regionArrows = {
      ArrowUp: [0, -1],
      ArrowDown: [0, 1],
      ArrowLeft: [-1, 0],
      ArrowRight: [1, 0],
    };
    if (
      getActiveView?.() === "write" &&
      getWriteMode?.() === "pdf_regions" &&
      !event.ctrlKey &&
      !event.metaKey &&
      !event.altKey &&
      !isTextEntryTarget(event.target) &&
      regionArrows[event.key]
    ) {
      event.preventDefault();
      const step = event.shiftKey ? 10 : 1;
      const [dx, dy] = regionArrows[event.key];
      nudgeRegion?.(dx * step, dy * step);
      return;
    }

    const control = (event.ctrlKey || event.metaKey) && !event.altKey;
    if (!control || isModalOpen?.() || isPopoverOpen?.()) return;

    if (event.code === "Enter") {
      if (getActiveView?.() !== "write") return;
      event.preventDefault();
      refreshPreview?.();
      return;
    }

    if (isTextEntryTarget(event.target)) return;
    const key = event.key.toLowerCase();
    const inWriteView = getActiveView?.() === "write";
    const inRegionsMode =
      inWriteView && getWriteMode?.() === "pdf_regions";

    if ((event.code === "KeyO" || key === "o") && !event.shiftKey) {
      event.preventDefault();
      openProject?.();
    } else if (
      (event.code === "KeyE" || key === "e") &&
      !event.shiftKey &&
      inWriteView
    ) {
      event.preventDefault();
      exportPdf?.();
    } else if (event.code === "KeyS" && event.shiftKey) {
      event.preventDefault();
      saveAs?.();
    } else if (
      inWriteView &&
      (key === "+" || key === "=" || event.code === "NumpadAdd")
    ) {
      event.preventDefault();
      zoomIn?.();
    } else if (
      inWriteView &&
      (key === "-" || event.code === "NumpadSubtract")
    ) {
      event.preventDefault();
      zoomOut?.();
    } else if (inWriteView && key === "0") {
      event.preventDefault();
      fitPreview?.();
    } else if (inRegionsMode && event.code === "KeyD" && !event.shiftKey) {
      event.preventDefault();
      duplicateRegion?.();
    }
  }

  function onPageKeyDown(event) {
    if (event.key !== "PageUp" && event.key !== "PageDown") return;
    if (
      getActiveView?.() !== "write" ||
      isModalOpen?.() ||
      isPopoverOpen?.() ||
      isMultilineTextTarget(event.target)
    ) {
      return;
    }
    const direction = event.key === "PageUp" ? -1 : 1;
    if (getWriteMode?.() === "pdf_regions") {
      if (!event.ctrlKey && !event.metaKey && !event.altKey) {
        event.preventDefault();
        navigatePage?.(direction);
      }
      return;
    }
    if (!event.ctrlKey && !event.metaKey && !event.altKey) {
      event.preventDefault();
      navigatePage?.(direction);
    }
  }

  document.addEventListener("keydown", onKeyDown, true);
  document.addEventListener("keydown", onPageKeyDown, true);
  return () => {
    document.removeEventListener("keydown", onKeyDown, true);
    document.removeEventListener("keydown", onPageKeyDown, true);
  };
}
