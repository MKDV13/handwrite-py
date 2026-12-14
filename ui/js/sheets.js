import { t } from "./i18n.js";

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

export function createSheets({
  elements,
  api,
  onProfilesChanged,
  onGuideLanguageChange,
  showToast,
}) {
  let lastGeneratedPdfPath = "";
  let selectedScanFiles = [];
  let baseOutSep = "/";
  let cleanBaseDir = "";
  let manualLayoutSelected = false;
  let guideStatusState = { key: "sheets.guideReady", vars: {}, raw: null, kind: "normal" };
  let scanStatusState = { key: "sheets.scanReady", vars: {}, raw: null, kind: "normal" };

  function defaultLayoutFilename(tipo) {
    if (tipo === "matematica" || tipo === "math") {
      return "layout_matematica.json";
    }
    if (["pt", "en", "es", "ru", "all"].includes(tipo)) {
      return `layout_${tipo}.json`;
    }
    return "layout_texto.json";
  }

  function setBaseDir(baseDir) {
    if (!baseDir) return;
    baseOutSep = baseDir.includes("\\") ? "\\" : "/";
    cleanBaseDir = baseDir.replace(/[\\/]+$/, "");
    if (!elements.guideOutputDir.value) {
      elements.guideOutputDir.value = `${cleanBaseDir}${baseOutSep}saida`;
    }
    if (!elements.scanLayoutInput.value) {
      const tipo = elements.guideTypeSelect.value || "pt";
      elements.scanLayoutInput.value = `${cleanBaseDir}${baseOutSep}saida${baseOutSep}${defaultLayoutFilename(tipo)}`;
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
      return;
    }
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
  }

  function refreshLabels() {
    renderBoxStatus(elements.guideStatusBox, guideStatusState);
    renderBoxStatus(elements.scanStatusBox, scanStatusState);
    updateScanFilesDisplay();
  }

  function addScanFiles(files) {
    const incoming = Array.isArray(files)
      ? files.map((f) => String(f || "").trim()).filter(Boolean)
      : [];
    if (incoming.length === 0) return 0;

    const existingLower = new Set(selectedScanFiles.map((p) => p.toLowerCase()));
    let added = 0;
    const merged = [...selectedScanFiles];
    for (const filePath of incoming) {
      const key = filePath.toLowerCase();
      if (!existingLower.has(key)) {
        existingLower.add(key);
        merged.push(filePath);
        added += 1;
      }
    }
    selectedScanFiles = sortScanFilesNaturally(merged);
    updateScanFilesDisplay();
    return added;
  }

  function setLayoutFile(path) {
    const clean = String(path || "").trim();
    if (!clean) return;
    elements.scanLayoutInput.value = clean;
    manualLayoutSelected = true;
  }

  // Bloco 1: Gerar Folha-Guia
  elements.guideTypeSelect.addEventListener("change", () => {
    const tipo = elements.guideTypeSelect.value || "pt";
    if (!manualLayoutSelected && cleanBaseDir) {
      elements.scanLayoutInput.value = `${cleanBaseDir}${baseOutSep}saida${baseOutSep}${defaultLayoutFilename(tipo)}`;
    }
    if (["pt", "en", "es", "ru"].includes(tipo)) {
      onGuideLanguageChange?.(tipo);
    }
  });

  elements.pickGuideDirBtn.addEventListener("click", async () => {
    try {
      const res = await api().pick_folder(elements.guideOutputDir.value || null);
      if (!res?.ok) {
        showToast(res?.error || t("common.error"), "error");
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
        const msg = res?.error || t("common.error");
        setGuideStatusRaw(msg, "error");
        showToast(msg, "error");
        return;
      }

      lastGeneratedPdfPath = res.pdf_path;
      elements.openGuidePdfBtn.disabled = false;
      if (res.layout_path) {
        elements.scanLayoutInput.value = res.layout_path;
        manualLayoutSelected = false;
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
        showToast(res?.error || t("common.error"), "error");
        return;
      }
      if (!res.cancelled && Array.isArray(res.files) && res.files.length > 0) {
        selectedScanFiles = sortScanFilesNaturally(res.files);
        updateScanFilesDisplay();
      }
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
    }
  });

  elements.pickLayoutFileBtn.addEventListener("click", async () => {
    try {
      const res = await api().pick_layout_file();
      if (!res?.ok) {
        showToast(res?.error || t("common.error"), "error");
        return;
      }
      if (!res.cancelled && res.path) {
        elements.scanLayoutInput.value = res.path;
        manualLayoutSelected = true;
      }
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
    }
  });

  elements.extractGlyphsBtn.addEventListener("click", async () => {
    if (selectedScanFiles.length === 0) {
      showToast(t("sheets.needFiles"), "warning");
      return;
    }
    const layoutPath = elements.scanLayoutInput.value.trim();
    if (!layoutPath) {
      showToast(t("sheets.needLayout"), "warning");
      return;
    }

    const selectedOpt =
      elements.scanProfileSelect.selectedOptions?.[0] || null;
    if (selectedOpt?.dataset.readonly === "true") {
      showToast(t("sheets.readonlyTarget"), "warning");
      return;
    }

    const profile = elements.scanProfileSelect.value;
    const acumular = Boolean(elements.accumulateCheckbox.checked);

    elements.extractGlyphsBtn.disabled = true;
    elements.scanProgressBar.classList.remove("is-hidden");
    setScanStatusKey("sheets.extracting");

    try {
      const res = await api().import_scan(
        selectedScanFiles,
        layoutPath,
        profile,
        acumular
      );
      if (!res?.ok) {
        const msg = res?.error || t("common.error");
        setScanStatusRaw(msg, "error");
        showToast(msg, "error");
        return;
      }

      setScanStatusKey(
        "sheets.scanDone",
        {
          vars: res.total_variacoes,
          chars: res.caracteres_unicos,
        },
        "success"
      );
      await onProfilesChanged?.(res.profile_dir || profile);
    } catch (err) {
      const msg = err?.message || t("common.error");
      setScanStatusRaw(msg, "error");
      showToast(msg, "error");
    } finally {
      elements.extractGlyphsBtn.disabled = false;
      elements.scanProgressBar.classList.add("is-hidden");
    }
  });

  refreshLabels();

  return {
    setBaseDir,
    setProfiles,
    refreshLabels,
    addScanFiles,
    setLayoutFile,
  };
}
