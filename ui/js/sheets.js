import { t } from "./i18n.js";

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

  function setBoxStatus(boxEl, text, kind = "normal") {
    boxEl.textContent = text;
    boxEl.classList.remove("is-success", "is-error");
    if (kind === "success") boxEl.classList.add("is-success");
    if (kind === "error") boxEl.classList.add("is-error");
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
    const res = await api().pick_folder(elements.guideOutputDir.value || null);
    if (!res?.ok) {
      showToast(res?.error || t("common.error"), "error");
      return;
    }
    if (!res.cancelled && res.path) {
      elements.guideOutputDir.value = res.path;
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
    setBoxStatus(elements.guideStatusBox, t("sheets.generating"));

    try {
      const res = await api().generate_guide(tipo, variacoes, outputDir);
      if (!res?.ok) {
        setBoxStatus(elements.guideStatusBox, res?.error || t("common.error"), "error");
        showToast(res?.error || t("common.error"), "error");
        return;
      }

      lastGeneratedPdfPath = res.pdf_path;
      elements.openGuidePdfBtn.disabled = false;
      if (res.layout_path) {
        elements.scanLayoutInput.value = res.layout_path;
        manualLayoutSelected = false;
      }
      setBoxStatus(
        elements.guideStatusBox,
        t("sheets.guideDone", {
          pages: res.num_pages,
          cells: res.num_cells,
          path: res.pdf_path,
        }),
        "success"
      );
    } finally {
      elements.generateGuideBtn.disabled = false;
    }
  });

  elements.openGuidePdfBtn.addEventListener("click", async () => {
    if (!lastGeneratedPdfPath) return;
    const res = await api().open_in_os(lastGeneratedPdfPath);
    if (!res?.ok) {
      showToast(res?.error || t("common.error"), "error");
    }
  });

  // Bloco 2: Importar Scan
  elements.pickScanFilesBtn.addEventListener("click", async () => {
    const res = await api().pick_scan_files(true);
    if (!res?.ok) {
      showToast(res?.error || t("common.error"), "error");
      return;
    }
    if (!res.cancelled && Array.isArray(res.files) && res.files.length > 0) {
      selectedScanFiles = res.files;
      const names = selectedScanFiles
        .slice(0, 3)
        .map((p) => p.split(/[\\/]/).pop())
        .join(", ");
      const suffix =
        selectedScanFiles.length > 3
          ? ` (+${selectedScanFiles.length - 3})`
          : "";
      elements.scanFilesDisplay.value = t("sheets.filesSelected", {
        count: selectedScanFiles.length,
        names: `${names}${suffix}`,
      });
    }
  });

  elements.pickLayoutFileBtn.addEventListener("click", async () => {
    const res = await api().pick_layout_file();
    if (!res?.ok) {
      showToast(res?.error || t("common.error"), "error");
      return;
    }
    if (!res.cancelled && res.path) {
      elements.scanLayoutInput.value = res.path;
      manualLayoutSelected = true;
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
    setBoxStatus(elements.scanStatusBox, t("sheets.extracting"));

    try {
      const res = await api().import_scan(
        selectedScanFiles,
        layoutPath,
        profile,
        acumular
      );
      if (!res?.ok) {
        setBoxStatus(elements.scanStatusBox, res?.error || t("common.error"), "error");
        showToast(res?.error || t("common.error"), "error");
        return;
      }

      setBoxStatus(
        elements.scanStatusBox,
        t("sheets.scanDone", {
          vars: res.total_variacoes,
          chars: res.caracteres_unicos,
        }),
        "success"
      );
      await onProfilesChanged?.(res.profile_dir || profile);
    } finally {
      elements.extractGlyphsBtn.disabled = false;
      elements.scanProgressBar.classList.add("is-hidden");
    }
  });

  return {
    setBaseDir,
    setProfiles,
  };
}
