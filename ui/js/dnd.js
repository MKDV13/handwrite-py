export function createDndHandlers(context) {
  const {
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
    writeEditorPanel,
    DND_MAX_FILES,
    DND_MAX_BATCH_BYTES,
    DND_MAX_FILE_BYTES,
    DND_DEDUP_WINDOW_MS = 2500,
    DND_PROJECT_EXTS,
    DND_LAYOUT_EXTS,
    DND_DOCUMENT_EXTS = new Set([".docx", ".md", ".markdown", ".txt"]),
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
  } = context;

  function updateDropOverlayHint() {
    if (!dropOverlayHint) return;
    if (state.activeView === "write") {
      dropOverlayHint.textContent =
        state.writeMode === "pdf_regions"
          ? t("dnd.overlayHintPdfRegions")
          : t("dnd.overlayHintWrite");
    } else if (state.activeView === "sheets") {
      dropOverlayHint.textContent = t("dnd.overlayHintSheets");
    } else {
      dropOverlayHint.textContent = t("dnd.overlayHintOther");
    }
  }

  function getBaseName(nameOrPath) {
    return String(nameOrPath || "").split(/[\\/]/).pop() || String(nameOrPath || "");
  }

  function getFileExtension(nameOrPath) {
    const base = getBaseName(nameOrPath);
    const dotIdx = base.lastIndexOf(".");
    if (dotIdx <= 0) return "";
    return base.slice(dotIdx).toLowerCase();
  }

  function isFileDragEvent(e) {
    const types = Array.from(e.dataTransfer?.types || []);
    return types.includes("Files");
  }

  function readFileAsBase64(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => {
        const result = String(reader.result || "");
        const commaIdx = result.indexOf(",");
        resolve(commaIdx >= 0 ? result.slice(commaIdx + 1) : result);
      };
      reader.onerror = () =>
        reject(reader.error || new Error(t("dnd.readFileError", { name: file.name })));
      reader.readAsDataURL(file);
    });
  }

  function applyCustomPaperPath(paperPath, displayName = null) {
    state.customPaperPath = paperPath;
    selectPaperPreset.value = "Folha personalizada (PDF/Img)";
    updateCustomPaperLabel();
    markDirty();
    showToast(
      t("dnd.paperSelected", { name: displayName || getBaseName(paperPath) }),
      "success"
    );
    runPreview();
  }

  async function handleDroppedPaths(rawPaths) {
    const paths = (Array.isArray(rawPaths) ? rawPaths : [])
      .map((p) => String(p || "").trim())
      .filter(Boolean);
    if (paths.length === 0) return;

    const hwpyPath = paths.find(
      (p) => DND_PROJECT_EXTS.has(getFileExtension(p))
    );
    if (hwpyPath) {
      try {
        await openProjectFromPath(hwpyPath);
      } catch (err) {
        showToast(err?.message || t("common.error"), "error");
      }
      return;
    }

    if (state.activeView === "sheets") {
      const scanPaths = paths.filter((p) => DND_MEDIA_EXTS.has(getFileExtension(p)));
      const layoutPaths = paths.filter((p) => DND_LAYOUT_EXTS.has(getFileExtension(p)));
      const unsupported = paths.filter(
        (p) =>
          !DND_MEDIA_EXTS.has(getFileExtension(p)) &&
          !DND_LAYOUT_EXTS.has(getFileExtension(p))
      );

      if (scanPaths.length > 0) {
        try {
          const res = await api.validate_dropped_paths(scanPaths, "scan");
          if (!res?.ok) {
            showToast(res?.error || t("common.error"), "error");
          } else if (Array.isArray(res.files) && res.files.length > 0) {
            const added = sheets.addScanFiles(res.files);
            if (added > 0) {
              showToast(t("dnd.scansAdded", { count: added }), "success");
            }
          }
        } catch (err) {
          showToast(err?.message || t("common.error"), "error");
        }
      }

      if (layoutPaths.length > 0) {
        try {
          const res = await api.validate_dropped_paths([layoutPaths[0]], "layout");
          if (!res?.ok) {
            showToast(res?.error || t("common.error"), "error");
          } else if (res.path) {
            sheets.setLayoutFile(res.path);
            showToast(
              t("dnd.layoutSelected", { name: getBaseName(res.path) }),
              "success"
            );
          }
        } catch (err) {
          showToast(err?.message || t("common.error"), "error");
        }
      }

      for (const bad of unsupported) {
        showToast(t("dnd.unsupportedFormat", { name: getBaseName(bad) }), "warning");
      }
      return;
    }

    if (state.activeView === "write") {
      if (state.writeMode === "pdf_regions") {
        const listPaths = paths.filter((p) =>
          DND_MEDIA_EXTS.has(getFileExtension(p))
        );
        const unsupported = paths.filter(
          (p) => !DND_MEDIA_EXTS.has(getFileExtension(p))
        );
        if (listPaths.length > 0) {
          if (
            listPaths.length > 1 &&
            typeof pdfRegions.loadDocumentsFromPaths === "function"
          ) {
            await pdfRegions.loadDocumentsFromPaths(listPaths);
          } else {
            await pdfRegions.loadDocumentFromPath(listPaths[0]);
          }
        }
        for (const bad of unsupported) {
          showToast(t("dnd.unsupportedFormat", { name: getBaseName(bad) }), "warning");
        }
        return;
      }
      if (state.writeMode !== "pdf_regions") {
        const docPaths = paths.filter((p) =>
          DND_DOCUMENT_EXTS.has(getFileExtension(p))
        );
        if (docPaths.length > 0 && typeof importDocumentFromPath === "function") {
          try {
            const res = await api.validate_dropped_paths([docPaths[0]], "document");
            if (!res?.ok) {
              showToast(res?.error || t("common.error"), "error");
            } else if (res.path) {
              await importDocumentFromPath(res.path);
            }
          } catch (err) {
            showToast(err?.message || t("common.error"), "error");
          }
          const others = paths.filter(
            (p) => !DND_DOCUMENT_EXTS.has(getFileExtension(p))
          );
          for (const bad of others) {
            showToast(t("dnd.unsupportedFormat", { name: getBaseName(bad) }), "warning");
          }
          return;
        }
      }
      if (lastDropInEditorPanel && typeof api.attach_figure === "function") {
        const figPaths = paths.filter((p) =>
          DND_IMAGE_EXTS.has(getFileExtension(p))
        );
        if (figPaths.length > 0) {
          for (const figPath of figPaths) {
            try {
              const res = await api.attach_figure(figPath);
              if (!res?.ok) {
                showToast(res?.error || t("common.error"), "error");
              } else {
                state.figures = Array.isArray(res.figures) ? res.figures : [];
                renderFiguresStrip();
                if (res.figure?.id) {
                  editor.insertBlockSnippet(`[img:${res.figure.id}|largura=75%]`);
                  markDirty();
                  showToast(
                    t("toast.figureAttached", {
                      id: res.figure.id,
                      name: res.figure.name || res.figure.id,
                    }),
                    "success"
                  );
                }
              }
            } catch (err) {
              showToast(err?.message || t("common.error"), "error");
            }
          }
          const others = paths.filter(
            (p) => !DND_IMAGE_EXTS.has(getFileExtension(p))
          );
          for (const bad of others) {
            showToast(t("dnd.unsupportedFormat", { name: getBaseName(bad) }), "warning");
          }
          return;
        }
      }
      const paperPaths = paths.filter((p) => DND_MEDIA_EXTS.has(getFileExtension(p)));
      const unsupported = paths.filter(
        (p) => !DND_MEDIA_EXTS.has(getFileExtension(p))
      );
      if (paperPaths.length > 0) {
        try {
          const res = await api.validate_dropped_paths([paperPaths[0]], "paper");
          if (!res?.ok) {
            showToast(res?.error || t("common.error"), "error");
          } else if (res.path) {
            applyCustomPaperPath(res.path);
          }
        } catch (err) {
          showToast(err?.message || t("common.error"), "error");
        }
      }
      for (const bad of unsupported) {
        showToast(t("dnd.unsupportedFormat", { name: getBaseName(bad) }), "warning");
      }
      return;
    }

    for (const bad of paths) {
      showToast(t("dnd.unsupportedFormat", { name: getBaseName(bad) }), "warning");
    }
  }

  async function handleDroppedBrowserFiles(fileList) {
    const files = Array.from(fileList || []);
    if (files.length === 0) return;

    if (files.length > DND_MAX_FILES) {
      showToast(t("dnd.tooManyFiles", { max: DND_MAX_FILES }), "warning");
      return;
    }

    const totalBytes = files.reduce((sum, f) => sum + (Number(f?.size) || 0), 0);
    if (totalBytes > DND_MAX_BATCH_BYTES) {
      const maxBatchMb = Math.round(DND_MAX_BATCH_BYTES / (1024 * 1024));
      showToast(t("dnd.batchTooLarge", { maxMb: maxBatchMb }), "warning");
      return;
    }

    const maxMb = Math.round(DND_MAX_FILE_BYTES / (1024 * 1024));
    const checkSize = (file) => {
      if (file.size > DND_MAX_FILE_BYTES) {
        showToast(t("dnd.fileTooLarge", { maxMb, name: file.name }), "warning");
        return false;
      }
      return true;
    };

    const hwpyFile = files.find((f) => DND_PROJECT_EXTS.has(getFileExtension(f.name)));
    if (hwpyFile) {
      if (!checkSize(hwpyFile)) return;
      if (!(await confirmDiscardUnsavedChanges())) return;
      try {
        const b64 = await readFileAsBase64(hwpyFile);
        const loaded = await api.receive_dropped_project(hwpyFile.name, b64);
        if (!loaded?.ok) {
          showToast(loaded?.error || t("common.error"), "error");
          return;
        }
        const displayName = loaded.display_name || hwpyFile.name;
        await applyLoadedProject(
          loaded.state,
          loaded.path || null,
          displayName,
          loaded.figures_meta || null,
          loaded.pdf_document_info || null
        );
        showToast(t("toast.projectLoaded", { name: displayName }), "success");
      } catch (err) {
        showToast(err?.message || t("common.error"), "error");
      }
      return;
    }

    if (state.activeView === "sheets") {
      const scanFiles = files.filter((f) => DND_MEDIA_EXTS.has(getFileExtension(f.name)));
      const layoutFiles = files.filter((f) => DND_LAYOUT_EXTS.has(getFileExtension(f.name)));
      const unsupported = files.filter(
        (f) =>
          !DND_MEDIA_EXTS.has(getFileExtension(f.name)) &&
          !DND_LAYOUT_EXTS.has(getFileExtension(f.name))
      );

      const validScans = scanFiles.filter(checkSize);
      if (validScans.length > 0) {
        const batchId = `scan_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
        const stagedFiles = [];
        try {
          for (const file of validScans) {
            const b64 = await readFileAsBase64(file);
            const res = await api.receive_dropped_files(
              [{ name: file.name, data_b64: b64 }],
              "scan",
              batchId
            );
            if (!res?.ok) {
              showToast(res?.error || t("common.error"), "error");
              break;
            }
            if (Array.isArray(res.files) && res.files.length > 0) {
              stagedFiles.push(...res.files);
            }
          }
          if (stagedFiles.length > 0) {
            const added = sheets.addScanFiles(stagedFiles);
            if (added > 0) {
              showToast(t("dnd.scansAdded", { count: added }), "success");
            }
          }
        } catch (err) {
          showToast(err?.message || t("common.error"), "error");
        }
      }

      if (layoutFiles.length > 0 && checkSize(layoutFiles[0])) {
        try {
          const b64 = await readFileAsBase64(layoutFiles[0]);
          const res = await api.receive_dropped_files(
            [{ name: layoutFiles[0].name, data_b64: b64 }],
            "layout"
          );
          if (!res?.ok) {
            showToast(res?.error || t("common.error"), "error");
          } else if (res.path) {
            sheets.setLayoutFile(res.path);
            showToast(
              t("dnd.layoutSelected", { name: layoutFiles[0].name }),
              "success"
            );
          }
        } catch (err) {
          showToast(err?.message || t("common.error"), "error");
        }
      }

      for (const bad of unsupported) {
        showToast(t("dnd.unsupportedFormat", { name: bad.name }), "warning");
      }
      return;
    }

    if (state.activeView === "write") {
      if (state.writeMode === "pdf_regions") {
        const listFiles = files.filter((f) =>
          DND_MEDIA_EXTS.has(getFileExtension(f.name))
        );
        const unsupported = files.filter(
          (f) => !DND_MEDIA_EXTS.has(getFileExtension(f.name))
        );
        const validLists = listFiles.filter(checkSize);
        if (validLists.length > 0) {
          try {
            if (
              validLists.length > 1 &&
              typeof pdfRegions.loadDocumentsFromBase64 === "function"
            ) {
              const items = [];
              for (const lf of validLists) {
                const b64 = await readFileAsBase64(lf);
                items.push({ name: lf.name, data_b64: b64 });
              }
              await pdfRegions.loadDocumentsFromBase64(items);
            } else {
              const b64 = await readFileAsBase64(validLists[0]);
              await pdfRegions.loadDocumentFromBase64(validLists[0].name, b64);
            }
          } catch (err) {
            showToast(err?.message || t("common.error"), "error");
          }
        }
        for (const bad of unsupported) {
          showToast(t("dnd.unsupportedFormat", { name: bad.name }), "warning");
        }
        return;
      }
      if (state.writeMode !== "pdf_regions") {
        const docFiles = files.filter((f) =>
          DND_DOCUMENT_EXTS.has(getFileExtension(f.name))
        );
        if (docFiles.length > 0 && typeof importDocumentFromBase64 === "function") {
          if (checkSize(docFiles[0])) {
            try {
              const b64 = await readFileAsBase64(docFiles[0]);
              await importDocumentFromBase64(docFiles[0].name, b64);
            } catch (err) {
              showToast(err?.message || t("common.error"), "error");
            }
          }
          const others = files.filter(
            (f) => !DND_DOCUMENT_EXTS.has(getFileExtension(f.name))
          );
          for (const bad of others) {
            showToast(t("dnd.unsupportedFormat", { name: bad.name }), "warning");
          }
          return;
        }
      }
      if (lastDropInEditorPanel && typeof api.attach_figure_base64 === "function") {
        const figFiles = files.filter((f) =>
          DND_IMAGE_EXTS.has(getFileExtension(f.name))
        );
        if (figFiles.length > 0) {
          for (const figFile of figFiles) {
            if (!checkSize(figFile)) continue;
            try {
              const b64 = await readFileAsBase64(figFile);
              const res = await api.attach_figure_base64(figFile.name, b64);
              if (!res?.ok) {
                showToast(res?.error || t("common.error"), "error");
              } else {
                state.figures = Array.isArray(res.figures) ? res.figures : [];
                renderFiguresStrip();
                if (res.figure?.id) {
                  editor.insertBlockSnippet(`[img:${res.figure.id}|largura=75%]`);
                  markDirty();
                  showToast(
                    t("toast.figureAttached", {
                      id: res.figure.id,
                      name: res.figure.name || res.figure.id,
                    }),
                    "success"
                  );
                }
              }
            } catch (err) {
              showToast(err?.message || t("common.error"), "error");
            }
          }
          const others = files.filter(
            (f) => !DND_IMAGE_EXTS.has(getFileExtension(f.name))
          );
          for (const bad of others) {
            showToast(t("dnd.unsupportedFormat", { name: bad.name }), "warning");
          }
          return;
        }
      }
      const paperFiles = files.filter((f) => DND_MEDIA_EXTS.has(getFileExtension(f.name)));
      const unsupported = files.filter(
        (f) => !DND_MEDIA_EXTS.has(getFileExtension(f.name))
      );
      if (paperFiles.length > 0 && checkSize(paperFiles[0])) {
        try {
          const b64 = await readFileAsBase64(paperFiles[0]);
          const res = await api.receive_dropped_files(
            [{ name: paperFiles[0].name, data_b64: b64 }],
            "paper"
          );
          if (!res?.ok) {
            showToast(res?.error || t("common.error"), "error");
          } else if (res.path) {
            applyCustomPaperPath(res.path, paperFiles[0].name);
          }
        } catch (err) {
          showToast(err?.message || t("common.error"), "error");
        }
      }
      for (const bad of unsupported) {
        showToast(t("dnd.unsupportedFormat", { name: bad.name }), "warning");
      }
      return;
    }

    for (const bad of files) {
      showToast(t("dnd.unsupportedFormat", { name: bad.name }), "warning");
    }
  }

  let dragDepth = 0;
  let pendingDrop = null;
  let lastHandledDrop = null;
  let nextDropId = 0;
  let lastDropInEditorPanel = false;

  function computeDropSignature(items) {
    const names = (Array.isArray(items) ? items : [])
      .map((item) => {
        if (typeof item === "string") return getBaseName(item).trim().toLowerCase();
        return getBaseName(item?.name || "").trim().toLowerCase();
      })
      .filter(Boolean)
      .sort();
    return `${names.length}:${names.join("|")}`;
  }

  function clearPendingDrop() {
    if (pendingDrop && pendingDrop.timerId !== null) {
      clearTimeout(pendingDrop.timerId);
    }
    pendingDrop = null;
  }

  function markDropHandled(signature, dropId = null) {
    lastHandledDrop = {
      id: dropId,
      signature: signature || "",
      timestamp: Date.now(),
    };
  }

  function isDuplicateRecentDrop(signature) {
    if (!lastHandledDrop || !signature) return false;
    if (Date.now() - lastHandledDrop.timestamp > DND_DEDUP_WINDOW_MS) {
      return false;
    }
    return lastHandledDrop.signature === signature;
  }

  function showDropOverlay() {
    if (!dropOverlay) return;
    updateDropOverlayHint();
    dropOverlay.classList.remove("is-hidden");
  }

  function hideDropOverlay() {
    dragDepth = 0;
    if (dropOverlay) {
      dropOverlay.classList.add("is-hidden");
    }
  }

  window.__handwriteOnNativeDrop = (paths) => {
    hideDropOverlay();
    const cleanPaths = (Array.isArray(paths) ? paths : [])
      .map((p) => String(p || "").trim())
      .filter(Boolean);
    if (cleanPaths.length === 0) return;

    const signature = computeDropSignature(cleanPaths);
    if (
      pendingDrop &&
      (!signature || !pendingDrop.signature || pendingDrop.signature === signature)
    ) {
      const current = pendingDrop;
      clearPendingDrop();
      if (current.handled) return;
      current.handled = true;
      markDropHandled(signature || current.signature, current.id);
      handleDroppedPaths(cleanPaths);
      return;
    }

    if (isDuplicateRecentDrop(signature)) {
      return;
    }

    markDropHandled(signature);
    handleDroppedPaths(cleanPaths);
  };

  window.addEventListener("dragenter", (e) => {
    if (!isFileDragEvent(e)) return;
    e.preventDefault();
    dragDepth += 1;
    showDropOverlay();
  });

  window.addEventListener("dragover", (e) => {
    if (!isFileDragEvent(e)) return;
    e.preventDefault();
    if (e.dataTransfer) {
      e.dataTransfer.dropEffect = "copy";
    }
    showDropOverlay();
  });

  window.addEventListener("dragleave", (e) => {
    if (!isFileDragEvent(e) && dragDepth === 0) return;
    dragDepth = Math.max(0, dragDepth - 1);
    if (dragDepth === 0) {
      hideDropOverlay();
    }
  });

  window.addEventListener("dragend", () => hideDropOverlay());
  window.addEventListener("blur", () => hideDropOverlay());

  window.addEventListener("drop", (e) => {
    const files = Array.from(e.dataTransfer?.files || []);
    const hasFileDrag = files.length > 0 || isFileDragEvent(e);
    lastDropInEditorPanel = Boolean(
      writeEditorPanel && e.target && writeEditorPanel.contains(e.target)
    );
    hideDropOverlay();
    if (!hasFileDrag) return;

    e.preventDefault();
    if (files.length === 0) return;

    const signature = computeDropSignature(files);
    if (isDuplicateRecentDrop(signature)) {
      return;
    }

    const directPaths = files
      .map((f) => f.pywebviewFullPath || f.path || "")
      .filter((p) => typeof p === "string" && p.length > 0);
    if (directPaths.length === files.length) {
      clearPendingDrop();
      markDropHandled(computeDropSignature(directPaths));
      handleDroppedPaths(directPaths);
      return;
    }

    if (Boolean(window.__handwriteNativeDropReady || initRes.native_drop_enabled)) {
      clearPendingDrop();
      const token = {
        id: ++nextDropId,
        signature,
        timerId: null,
        handled: false,
      };
      token.timerId = setTimeout(() => {
        if (pendingDrop !== token || token.handled) return;
        token.handled = true;
        pendingDrop = null;
        if (isDuplicateRecentDrop(token.signature)) return;
        markDropHandled(token.signature, token.id);
        handleDroppedBrowserFiles(files);
      }, 350);
      pendingDrop = token;
      return;
    }

    clearPendingDrop();
    markDropHandled(signature);
    handleDroppedBrowserFiles(files);
  });

  return { updateDropOverlayHint };
}
