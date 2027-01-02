import { formatBackendError, t } from "./i18n.js";

const NATURAL_COLLATOR = new Intl.Collator(undefined, {
  numeric: true,
  sensitivity: "base",
});

function sortScanFilesNaturally(files) {
  return [...files].sort((a, b) => {
    const nameA = String(a).split(/[\\/]/).pop() || String(a);
    const nameB = String(b).split(/[\\/]/).pop() || String(b);
    const cmp = NATURAL_COLLATOR.compare(nameA, nameB);
    return cmp !== 0 ? cmp : NATURAL_COLLATOR.compare(String(a), String(b));
  });
}

function isDropTempPath(filePath) {
  return /(?:^|[\\/])handwrite_drop_[^\\/]*(?:[\\/]|$)/i.test(String(filePath || ""));
}

function getPathBaseNameLower(filePath) {
  return (String(filePath || "").split(/[\\/]/).pop() || "").trim().toLowerCase();
}

export function createSheets({
  elements,
  api,
  onProfilesChanged,
  onGuideLanguageChange,
  onOpenNewProfile,
  runWithProgress = null,
  showToast,
}) {
  let lastGeneratedPdfPath = "";
  let selectedScanFiles = [];
  let guideStatusState = { key: "sheets.guideReady", vars: {}, raw: null, kind: "normal" };
  let scanStatusState = { key: "sheets.scanReady", vars: {}, raw: null, kind: "normal" };

  function setLayoutHighlight(active) {
    const on = Boolean(active);
    elements.scanLayoutField?.classList.toggle("is-attention", on);
    elements.pickLayoutFileBtn?.classList.toggle("is-attention", on);
  }

  function updateLayoutModeUI() {
    const hasManual = Boolean(elements.scanLayoutInput.value.trim());
    if (elements.clearLayoutFileBtn) {
      elements.clearLayoutFileBtn.classList.toggle("is-hidden", !hasManual);
    }
    elements.scanLayoutInput.title = hasManual
      ? elements.scanLayoutInput.value
      : t("sheets.layoutAutoPlaceholder");
  }

  function setBaseDir(baseDir) {
    if (!baseDir) return;
    const baseOutSep = baseDir.includes("\\") ? "\\" : "/";
    const cleanBaseDir = baseDir.replace(/[\\/]+$/, "");
    if (!elements.guideOutputDir.value) {
      elements.guideOutputDir.value = `${cleanBaseDir}${baseOutSep}saida`;
    }
  }

  function setProfiles(profiles, activePath) {
    const prevVal = elements.scanProfileSelect.value || activePath;
    elements.scanProfileSelect.replaceChildren();

    let firstEditable = "";
    for (const p of profiles) {
      const opt = document.createElement("option");
      opt.value = p.caminho;
      opt.dataset.readonly = p.readonly ? "true" : "false";
      opt.textContent = p.readonly
        ? `${p.nome} (${t("profiles.readonly")})`
        : p.nome;
      elements.scanProfileSelect.appendChild(opt);
      if (!p.readonly && !firstEditable) {
        firstEditable = p.caminho;
      }
    }

    const chosen = profiles.find((p) => p.caminho === prevVal && !p.readonly);
    if (chosen) {
      elements.scanProfileSelect.value = chosen.caminho;
    } else if (firstEditable) {
      elements.scanProfileSelect.value = firstEditable;
    } else if (activePath) {
      elements.scanProfileSelect.value = activePath;
    }
  }

  function renderBoxStatus(boxEl, stateObj) {
    const text = stateObj.key ? t(stateObj.key, stateObj.vars || {}) : stateObj.raw || "";
    boxEl.textContent = text;
    boxEl.classList.remove("is-success", "is-error");
    if (stateObj.kind === "success") boxEl.classList.add("is-success");
    if (stateObj.kind === "error") boxEl.classList.add("is-error");
  }

  function setGuideStatusKey(key, vars = {}, kind = "normal") {
    guideStatusState = { key, vars, raw: null, kind };
    renderBoxStatus(elements.guideStatusBox, guideStatusState);
  }

  function setGuideStatusRaw(raw, kind = "error") {
    guideStatusState = { key: null, vars: {}, raw: String(raw || ""), kind };
    renderBoxStatus(elements.guideStatusBox, guideStatusState);
  }

  function setScanStatusKey(key, vars = {}, kind = "normal") {
    scanStatusState = { key, vars, raw: null, kind };
    renderBoxStatus(elements.scanStatusBox, scanStatusState);
  }

  function setScanStatusRaw(raw, kind = "error") {
    scanStatusState = { key: null, vars: {}, raw: String(raw || ""), kind };
    renderBoxStatus(elements.scanStatusBox, scanStatusState);
  }

  function updateScanFilesDisplay() {
    if (selectedScanFiles.length === 0) {
      elements.scanFilesDisplay.value = "";
      elements.scanFilesDisplay.title = "";
      elements.scanDropzone?.classList.remove("has-files");
      if (elements.clearScanFilesBtn) {
        elements.clearScanFilesBtn.classList.add("is-hidden");
      }
      return;
    }
    elements.scanDropzone?.classList.add("has-files");
    const names = selectedScanFiles
      .slice(0, 3)
      .map((p) => p.split(/[\\/]/).pop())
      .join(", ");
    const suffix =
      selectedScanFiles.length > 3 ? ` (+${selectedScanFiles.length - 3})` : "";
    elements.scanFilesDisplay.value = t("sheets.filesSelected", {
      count: selectedScanFiles.length,
      names: `${names}${suffix}`,
    });
    elements.scanFilesDisplay.title = selectedScanFiles.join("\n");
    if (elements.clearScanFilesBtn) {
      elements.clearScanFilesBtn.classList.remove("is-hidden");
    }
  }

  function clearScanFiles({ cleanupTemp = true } = {}) {
    selectedScanFiles = [];
    updateScanFilesDisplay();
    if (cleanupTemp && typeof api()?.clear_dropped_temp_files === "function") {
      api().clear_dropped_temp_files("scan").catch(() => {});
    }
  }

  function updateOmrVarsNotice() {
    if (!elements.omrVarsNotice || !elements.guideVariationsInput) return;
    const vars = Number.parseInt(elements.guideVariationsInput.value, 10);
    const isOmrDefault = Number.isInteger(vars) && vars === 3;
    elements.omrVarsNotice.classList.toggle("is-warning", !isOmrDefault);
    elements.omrVarsNotice.textContent = isOmrDefault
      ? t("sheets.omrVarsOk")
      : t("sheets.omrVarsWarn");
  }

  function setSelectedProfile(profilePath) {
    if (!profilePath || !elements.scanProfileSelect) return;
    if (
      Array.from(elements.scanProfileSelect.options).some(
        (opt) => opt.value === profilePath
      )
    ) {
      elements.scanProfileSelect.value = profilePath;
    }
  }

  function refreshLabels() {
    renderBoxStatus(elements.guideStatusBox, guideStatusState);
    renderBoxStatus(elements.scanStatusBox, scanStatusState);
    updateScanFilesDisplay();
    updateLayoutModeUI();
    updateOmrVarsNotice();
  }

  function addScanFiles(files) {
    const incoming = Array.isArray(files)
      ? files.map((f) => String(f || "").trim()).filter(Boolean)
      : [];
    if (incoming.length === 0) return 0;

    const existingLower = new Set(selectedScanFiles.map((p) => p.toLowerCase()));
    const existingBaseNames = new Set(
      selectedScanFiles.map(getPathBaseNameLower).filter(Boolean)
    );
    const existingTempBaseNames = new Set(
      selectedScanFiles
        .filter(isDropTempPath)
        .map(getPathBaseNameLower)
        .filter(Boolean)
    );
    let added = 0;
    const merged = [...selectedScanFiles];
    for (const filePath of incoming) {
      const key = filePath.toLowerCase();
      if (existingLower.has(key)) continue;

      const baseName = getPathBaseNameLower(filePath);
      const fromTemp = isDropTempPath(filePath);
      if (baseName) {
        if (fromTemp && existingBaseNames.has(baseName)) continue;
        if (!fromTemp && existingTempBaseNames.has(baseName)) continue;
      }

      existingLower.add(key);
      if (baseName) {
        existingBaseNames.add(baseName);
        if (fromTemp) {
          existingTempBaseNames.add(baseName);
        }
      }
      merged.push(filePath);
      added += 1;
    }
    selectedScanFiles = sortScanFilesNaturally(merged);
    updateScanFilesDisplay();
    return added;
  }

  function setLayoutFile(path) {
    const clean = String(path || "").trim();
    if (!clean) return;
    elements.scanLayoutInput.value = clean;
    setLayoutHighlight(false);
    updateLayoutModeUI();
  }

  function clearLayoutFile() {
    elements.scanLayoutInput.value = "";
    setLayoutHighlight(false);
    updateLayoutModeUI();
    if (typeof api()?.clear_dropped_temp_files === "function") {
      api().clear_dropped_temp_files("layout").catch(() => {});
    }
  }

  // Bloco 1: Gerar Folha-Guia
  elements.guideTypeSelect.addEventListener("change", () => {
    const tipo = elements.guideTypeSelect.value || "pt";
    if (["pt", "en", "es", "ru", "fr"].includes(tipo)) {
      onGuideLanguageChange?.(tipo);
    }
  });

  elements.guideVariationsInput?.addEventListener("input", updateOmrVarsNotice);
  elements.guideVariationsInput?.addEventListener("change", updateOmrVarsNotice);
  elements.newProfileBtn?.addEventListener("click", () => {
    onOpenNewProfile?.();
  });

  elements.pickGuideDirBtn.addEventListener("click", async () => {
    try {
      const res = await api().pick_folder(elements.guideOutputDir.value || null);
      if (!res?.ok) {
        showToast(formatBackendError(res, "common.error"), "error");
        return;
      }
      if (!res.cancelled && res.path) {
        elements.guideOutputDir.value = res.path;
      }
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
    }
  });

  elements.generateGuideBtn.addEventListener("click", async () => {
    const variacoes = Number.parseInt(elements.guideVariationsInput.value, 10);
    if (!Number.isInteger(variacoes) || variacoes < 1) {
      showToast(t("sheets.invalidVariations"), "warning");
      return;
    }

    const tipo = elements.guideTypeSelect.value || "texto";
    const outputDir = elements.guideOutputDir.value.trim() || null;

    elements.generateGuideBtn.disabled = true;
    setGuideStatusKey("sheets.generating");

    try {
      const res = await api().generate_guide(tipo, variacoes, outputDir);
      if (!res?.ok) {
        const msg = formatBackendError(res, "common.error");
        setGuideStatusRaw(msg, "error");
        showToast(msg, "error");
        return;
      }

      lastGeneratedPdfPath = res.pdf_path;
      elements.openGuidePdfBtn.disabled = false;
      if (res.has_omr === false && res.layout_path) {
        setLayoutFile(res.layout_path);
      }
      setGuideStatusKey(
        "sheets.guideDone",
        {
          pages: res.num_pages,
          cells: res.num_cells,
          path: res.pdf_path,
        },
        "success"
      );
    } catch (err) {
      const msg = err?.message || t("common.error");
      setGuideStatusRaw(msg, "error");
      showToast(msg, "error");
    } finally {
      elements.generateGuideBtn.disabled = false;
    }
  });

  elements.openGuidePdfBtn.addEventListener("click", async () => {
    if (!lastGeneratedPdfPath) return;
    try {
      const res = await api().open_in_os(lastGeneratedPdfPath);
      if (!res?.ok) {
        showToast(res?.error || t("common.error"), "error");
      }
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
    }
  });

  // Bloco 2: Importar Scan
  elements.pickScanFilesBtn.addEventListener("click", async () => {
    try {
      const res = await api().pick_scan_files(true);
      if (!res?.ok) {
        showToast(formatBackendError(res, "common.error"), "error");
        return;
      }
      if (!res.cancelled && Array.isArray(res.files) && res.files.length > 0) {
        if (typeof api()?.clear_dropped_temp_files === "function") {
          api().clear_dropped_temp_files("scan").catch(() => {});
        }
        selectedScanFiles = sortScanFilesNaturally(res.files);
        updateScanFilesDisplay();
      }
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
    }
  });

  if (elements.clearScanFilesBtn) {
    elements.clearScanFilesBtn.addEventListener("click", () => {
      clearScanFiles({ cleanupTemp: true });
      setScanStatusKey("sheets.scanReady");
    });
  }

  elements.pickLayoutFileBtn.addEventListener("click", async () => {
    try {
      const res = await api().pick_layout_file();
      if (!res?.ok) {
        showToast(formatBackendError(res, "common.error"), "error");
        return;
      }
      if (!res.cancelled && res.path) {
        if (typeof api()?.clear_dropped_temp_files === "function") {
          api().clear_dropped_temp_files("layout").catch(() => {});
        }
        setLayoutFile(res.path);
      }
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
    }
  });

  if (elements.clearLayoutFileBtn) {
    elements.clearLayoutFileBtn.addEventListener("click", () => {
      clearLayoutFile();
    });
  }

  elements.extractGlyphsBtn.addEventListener("click", async () => {
    if (selectedScanFiles.length === 0) {
      showToast(t("sheets.needFiles"), "warning");
      return;
    }
    const layoutPath = elements.scanLayoutInput.value.trim();

    const selectedOpt =
      elements.scanProfileSelect.selectedOptions?.[0] || null;
    if (selectedOpt?.dataset.readonly === "true") {
      showToast(t("sheets.readonlyTarget"), "warning");
      return;
    }

    const profile = elements.scanProfileSelect.value;
    const acumular = Boolean(elements.accumulateCheckbox.checked);

    setLayoutHighlight(false);
    elements.extractGlyphsBtn.disabled = true;
    elements.scanProgressBar.classList.remove("is-hidden");
    setScanStatusKey("sheets.extracting");

    try {
      const invokeScan = () =>
        api().import_scan(
          selectedScanFiles,
          layoutPath || null,
          profile,
          acumular
        );
      const res = runWithProgress
        ? await runWithProgress("import_scan", invokeScan)
        : await invokeScan();
      if (!res?.ok) {
        if (res?.cancelled || res?.error_code === "operation_cancelled") {
          const cancelMsg = formatBackendError(res, "errors.operation_cancelled");
          setScanStatusRaw(cancelMsg, "normal");
          showToast(cancelMsg, "info");
          return;
        }
        if (res?.auto_detect_failed) {
          let errKey = "sheets.autoDetectFailed";
          if (res.omr_error_code === "mixed_types") {
            errKey = "sheets.autoDetectMixedTypes";
          } else if (
            res.omr_error_code === "duplicate_pages" ||
            res.omr_error_code === "incomplete_pages"
          ) {
            errKey = "sheets.autoDetectPagesMismatch";
          }
          setScanStatusKey(errKey, {}, "error");
          showToast(t(errKey), "warning");
          setLayoutHighlight(true);
          return;
        }
        const msg = formatBackendError(res, "common.error");
        setScanStatusRaw(msg, "error");
        showToast(msg, "error");
        return;
      }

      if (res.auto_detected && res.detected_sheet_type) {
        setScanStatusKey(
          "sheets.scanDoneAuto",
          {
            sheetType: res.detected_sheet_type,
            vars: res.total_variacoes,
            chars: res.caracteres_unicos,
          },
          "success"
        );
      } else {
        setScanStatusKey(
          "sheets.scanDone",
          {
            vars: res.total_variacoes,
            chars: res.caracteres_unicos,
          },
          "success"
        );
      }
      await onProfilesChanged?.(res.profile_dir || profile);
      clearScanFiles({ cleanupTemp: true });
    } catch (err) {
      const msg = err?.message || t("common.error");
      setScanStatusRaw(msg, "error");
      showToast(msg, "error");
    } finally {
      elements.extractGlyphsBtn.disabled = false;
      elements.scanProgressBar.classList.add("is-hidden");
    }
  });

  if (elements.scanDropzone) {
    let dropzoneDragDepth = 0;
    const clearDropzoneHighlight = () => {
      dropzoneDragDepth = 0;
      elements.scanDropzone.classList.remove("is-dragover");
    };
    const isFileDrag = (e) =>
      Array.from(e.dataTransfer?.types || []).includes("Files");

    elements.scanDropzone.addEventListener("dragenter", (e) => {
      if (!isFileDrag(e)) return;
      dropzoneDragDepth += 1;
      elements.scanDropzone.classList.add("is-dragover");
    });
    elements.scanDropzone.addEventListener("dragleave", () => {
      dropzoneDragDepth = Math.max(0, dropzoneDragDepth - 1);
      if (dropzoneDragDepth === 0) {
        elements.scanDropzone.classList.remove("is-dragover");
      }
    });
    elements.scanDropzone.addEventListener("drop", clearDropzoneHighlight);
    window.addEventListener("drop", clearDropzoneHighlight);
    window.addEventListener("blur", clearDropzoneHighlight);
  }

  refreshLabels();

  return {
    setBaseDir,
    setProfiles,
    setSelectedProfile,
    refreshLabels,
    addScanFiles,
    clearScanFiles,
    setLayoutFile,
    clearLayoutFile,
  };
}
