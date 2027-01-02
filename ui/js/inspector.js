import { formatBackendError, t } from "./i18n.js";
import { trapModalFocus } from "./modals.js";

const SPECIAL_GLYPH_LABELS = {
  "\uE001": "2L (",
  "\uE002": "2L )",
  "\uE003": "2L [",
  "\uE004": "2L ]",
  "\uE005": "2L {",
  "\uE006": "2L }",
  "\uE007": "2L |",
  "\u20d7": "vec →",
};

function formatUnicode(ch) {
  return `U+${ch.codePointAt(0).toString(16).toUpperCase().padStart(4, "0")}`;
}

const STAGE_HEIGHT_PX = 92;
const STAGE_WIDTH_PX = 108;
const UPPERCASE_REF_RE = /^[A-Z]$/;
const UPPERCASE_CYR_REF_RE = /^[А-Я]$/;
const XHEIGHT_REF_CHARS = new Set([..."acemnorsuvwxz"]);
const XHEIGHT_CYR_REF_CHARS = new Set([..."аеимнопрстухчшщъыьэюя"]);
const DESCENDER_REF_CHARS = new Set([..."gjpqyдруфцщ"]);

function computeMedian(values) {
  if (!Array.isArray(values) || values.length === 0) return null;
  const sorted = [...values].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  if (sorted.length % 2 === 1) return sorted[mid];
  return (sorted[mid - 1] + sorted[mid]) * 0.5;
}

function computeProfileMetrics(glyphs) {
  const capVals = [];
  const capCyrVals = [];
  const xVals = [];
  const xCyrVals = [];
  const descVals = [];
  const allBaseAbove = [];
  const centerHeights = [];

  let maxBaseAbove = 0;
  let maxBaseBelow = 0;
  let maxCenterExtent = 0;

  for (const glyph of glyphs || []) {
    const ch = glyph?.char || "";
    for (const variation of glyph?.variacoes || []) {
      const h = Number(variation?.altura) || 0;
      const bo = Number(variation?.baseline_offset) || 0;
      const below = h - bo;

      if (variation?.alinhamento === "centro") {
        if (h > 0) centerHeights.push(h);
        maxCenterExtent = Math.max(maxCenterExtent, Math.abs(bo), Math.abs(below));
        continue;
      }

      if (bo > 0) {
        allBaseAbove.push(bo);
        if (UPPERCASE_REF_RE.test(ch)) capVals.push(bo);
        else if (UPPERCASE_CYR_REF_RE.test(ch)) capCyrVals.push(bo);

        if (XHEIGHT_REF_CHARS.has(ch)) xVals.push(bo);
        else if (XHEIGHT_CYR_REF_CHARS.has(ch)) xCyrVals.push(bo);
      }

      if (below > 4 && DESCENDER_REF_CHARS.has(ch)) {
        descVals.push(below);
      }

      maxBaseAbove = Math.max(maxBaseAbove, bo);
      maxBaseBelow = Math.max(maxBaseBelow, below);
    }
  }

  const medCap = computeMedian(capVals.length > 0 ? capVals : capCyrVals);
  const medX = computeMedian(xVals.length > 0 ? xVals : xCyrVals);
  const medDesc = computeMedian(descVals);
  const medAllBase = computeMedian(allBaseAbove);

  let refCapH;
  if (medCap !== null) {
    refCapH = Math.max(12, medCap);
  } else if (medX !== null) {
    refCapH = Math.max(18, medX / 0.65);
  } else {
    refCapH = Math.max(78, medAllBase ?? 90);
  }

  const refXH =
    medX !== null
      ? Math.max(8, Math.min(medX, refCapH * 0.85))
      : refCapH * 0.65;
  const refDescH =
    medDesc !== null
      ? Math.max(refCapH * 0.25, Math.min(medDesc, refCapH * 0.7))
      : refCapH * 0.42;

  const aboveVirtual = Math.max(
    refCapH * 1.55,
    Math.min(Math.max(0, maxBaseAbove) * 1.08, refCapH * 2.2)
  );
  const belowVirtual = Math.max(
    refDescH * 1.55,
    refCapH * 0.65,
    Math.min(Math.max(0, maxBaseBelow) * 1.06, refCapH * 1.1)
  );
  const stageVirtualH = Math.max(24, aboveVirtual + belowVirtual);
  const pxScale = STAGE_HEIGHT_PX / stageVirtualH;
  const baselineY = aboveVirtual * pxScale;

  const refCenterH = computeMedian(centerHeights) ?? refCapH * 1.9;
  const centerVirtualH = Math.max(
    stageVirtualH,
    refCenterH / 0.76,
    Math.min(Math.max(0, maxCenterExtent) * 2.08, refCenterH * 1.6)
  );
  const centerPxScale = STAGE_HEIGHT_PX / Math.max(24, centerVirtualH);
  const centerY = STAGE_HEIGHT_PX * 0.5;

  return {
    refCapH,
    refXH,
    refDescH,
    stageVirtualH,
    pxScale,
    baselineY,
    centerVirtualH,
    centerPxScale,
    centerY,
  };
}

function createGuideLine(className, topPx, labelText) {
  const line = document.createElement("div");
  line.className = `glyph-guide ${className}`;
  line.style.top = `${topPx.toFixed(2)}px`;
  if (labelText) {
    line.title = labelText;
    const label = document.createElement("span");
    label.className = "glyph-guide-label";
    label.textContent = labelText;
    line.appendChild(label);
  }
  return line;
}

function createEmptyState(message, actionLabel = null, onAction = null, actionId = null) {
  const container = document.createElement("div");
  container.className = "empty-state inspector-empty-state";
  const icon = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  icon.setAttribute("class", "empty-state-icon");
  icon.setAttribute("viewBox", "0 0 24 24");
  icon.setAttribute("fill", "none");
  icon.setAttribute("stroke", "currentColor");
  icon.setAttribute("stroke-width", "1.7");
  icon.setAttribute("stroke-linecap", "round");
  icon.setAttribute("stroke-linejoin", "round");
  icon.setAttribute("aria-hidden", "true");
  const outline = document.createElementNS("http://www.w3.org/2000/svg", "rect");
  outline.setAttribute("x", "4");
  outline.setAttribute("y", "3");
  outline.setAttribute("width", "16");
  outline.setAttribute("height", "18");
  outline.setAttribute("rx", "2");
  const line = document.createElementNS("http://www.w3.org/2000/svg", "path");
  line.setAttribute("d", "M8 8h8M8 12h5M8 16h3");
  icon.append(outline, line);
  const description = document.createElement("p");
  description.textContent = message;
  container.append(icon, description);
  if (actionLabel && onAction) {
    const action = document.createElement("button");
    action.type = "button";
    action.className = "btn btn-sm btn-secondary";
    if (actionId) action.id = actionId;
    action.textContent = actionLabel;
    action.addEventListener("click", onAction);
    container.appendChild(action);
  }
  return container;
}

export function createInspector({
  elements,
  api,
  onProfilesChanged,
  onSelectProfile,
  onDrawGlyph,
  confirmAction,
  showToast,
}) {
  let currentProfile = "";
  let currentData = null;
  let filterMode = "all"; // 'all' | 'missing'
  let searchQuery = "";
  let glyphsRequestId = 0;
  let onNewProfileCreatedCallback = null;
  let stopNewProfileFocusTrap = null;
  let isCreatingNewProfile = false;

  function setLoadingState(loading) {
    const busy = Boolean(loading);
    if (elements.loadingState) {
      elements.loadingState.hidden = !busy;
      elements.loadingState.classList.toggle("is-hidden", !busy);
    }
    elements.glyphGrid?.setAttribute("aria-busy", String(busy));
    elements.missingGrid?.setAttribute("aria-busy", String(busy));
  }

  function getMissingLabel(ch) {
    return currentData?.ausentes_labels?.[ch] || SPECIAL_GLYPH_LABELS[ch] || ch;
  }

  function setProfiles(profiles, activePath) {
    currentProfile = activePath || currentProfile;
    elements.profileSelect.replaceChildren();
    elements.cloneSelect.replaceChildren();

    const noneOpt = document.createElement("option");
    noneOpt.value = "";
    noneOpt.textContent = t("modals.cloneNone");
    elements.cloneSelect.appendChild(noneOpt);

    for (const p of profiles) {
      const opt = document.createElement("option");
      opt.value = p.caminho;
      opt.textContent = p.readonly
        ? `${p.nome} (${t("profiles.readonly")})`
        : `${p.nome} (${p.caracteres_unicos})`;
      elements.profileSelect.appendChild(opt);

      const cloneOpt = document.createElement("option");
      cloneOpt.value = p.caminho;
      cloneOpt.textContent = p.nome;
      elements.cloneSelect.appendChild(cloneOpt);
    }

    if (currentProfile) {
      elements.profileSelect.value = currentProfile;
    }
  }

  function setCoverageCard(statsEl, barEl, cov) {
    if (!statsEl || !barEl) return;
    const data = cov || { presentes: 0, total: 0, percentual: 0 };
    statsEl.textContent = `${data.presentes} / ${data.total} (${data.percentual}%)`;
    barEl.style.width = `${data.percentual}%`;
  }

  function updateCoverage() {
    const cob = currentData?.cobertura || {};
    setCoverageCard(elements.covTextStats, elements.covTextBar, cob.pt || cob.texto);
    setCoverageCard(elements.covEnStats, elements.covEnBar, cob.en);
    setCoverageCard(elements.covEsStats, elements.covEsBar, cob.es);
    setCoverageCard(elements.covRuStats, elements.covRuBar, cob.ru);
    setCoverageCard(elements.covFrStats, elements.covFrBar, cob.fr);
    setCoverageCard(elements.covMathStats, elements.covMathBar, cob.math || cob.matematica);

    elements.readonlyBadge.classList.toggle("is-hidden", !currentData?.readonly);
    elements.demoCallout?.classList.toggle("is-hidden", !currentData?.readonly);
  }

  function matchesQuery(itemChar, itemLabel, itemUnicode) {
    if (!searchQuery) return true;
    const q = searchQuery.toLowerCase();
    return (
      itemChar.toLowerCase().includes(q) ||
      (itemLabel && itemLabel.toLowerCase().includes(q)) ||
      (itemUnicode && itemUnicode.toLowerCase().includes(q))
    );
  }

  function renderMissingGrid() {
    elements.glyphGrid.replaceChildren();
    elements.glyphGrid.classList.add("is-hidden");
    elements.missingGrid.classList.remove("is-hidden");
    elements.missingGrid.replaceChildren();

    const ausentes = currentData?.ausentes || {};
    const setsMissing = [
      ...(ausentes.pt || ausentes.texto || []),
      ...(ausentes.en || []),
      ...(ausentes.es || []),
      ...(ausentes.ru || []),
      ...(ausentes.fr || []),
      ...(ausentes.math || ausentes.matematica || []),
    ];
    const seen = new Set();
    const combined = [];
    for (const ch of setsMissing) {
      if (!seen.has(ch)) {
        seen.add(ch);
        combined.push(ch);
      }
    }

    const filtered = combined.filter((ch) =>
      matchesQuery(ch, getMissingLabel(ch), formatUnicode(ch))
    );

    if (combined.length === 0) {
      if (searchQuery) {
        elements.missingGrid.appendChild(
          createEmptyState(
            t("profiles.searchNoResults"),
            t("profiles.clearSearchCta"),
            () => {
              searchQuery = "";
              elements.searchInput.value = "";
              render();
            },
            "btn-empty-clear-glyph-search"
          )
        );
        return;
      }
      const msg = document.createElement("div");
      msg.style.color = "var(--success)";
      msg.textContent = t("profiles.noMissing");
      elements.missingGrid.appendChild(msg);
      return;
    }

    if (filtered.length === 0) {
      const empty = createEmptyState(
        t("profiles.searchNoResults"),
        t("profiles.clearSearchCta"),
        () => {
          searchQuery = "";
          elements.searchInput.value = "";
          render();
        },
        "btn-empty-clear-glyph-search"
      );
      elements.missingGrid.appendChild(empty);
      return;
    }

    const readonly = Boolean(currentData?.readonly);
    for (const ch of filtered) {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = "missing-chip missing-chip-btn";
      chip.disabled = readonly;
      chip.title = readonly ? t("profiles.readonly") : t("profiles.drawVariation");
      const charSpan = document.createElement("span");
      charSpan.textContent = getMissingLabel(ch);
      const codeEl = document.createElement("code");
      codeEl.textContent = formatUnicode(ch);
      chip.append(charSpan, codeEl);
      chip.addEventListener("click", () => {
        onDrawGlyph?.({
          profilePath: currentProfile,
          char: ch,
          label: getMissingLabel(ch),
          unicode: formatUnicode(ch),
          savedCount: 0,
          readonly,
        });
      });
      elements.missingGrid.appendChild(chip);
    }
  }

  function renderGlyphGrid() {
    elements.missingGrid.replaceChildren();
    elements.missingGrid.classList.add("is-hidden");
    elements.glyphGrid.classList.remove("is-hidden");
    elements.glyphGrid.replaceChildren();

    const glyphs = (currentData?.glifos || []).filter((g) =>
      matchesQuery(g.char, g.label, g.unicode)
    );
    const readonly = Boolean(currentData?.readonly);

    if (glyphs.length === 0) {
      const isDemo = Boolean(currentData?.readonly);
      const onEmptyAction = () => {
        if (!currentData || !currentProfile) {
          elements.newProfileBtn?.click();
        } else if (isDemo) {
          elements.demoCreateProfileBtn?.click();
        } else {
          elements.digitalPadButton?.click();
        }
      };
      const empty = createEmptyState(
        searchQuery ? t("profiles.searchNoResults") : t("profiles.emptyGlyphsHint"),
        searchQuery
          ? t("profiles.clearSearchCta")
          : isDemo
            ? t("profiles.emptyGlyphsDemoCta")
            : t("profiles.emptyGlyphsCta"),
        searchQuery
          ? () => {
              searchQuery = "";
              elements.searchInput.value = "";
              render();
            }
          : onEmptyAction,
        searchQuery ? "btn-empty-clear-glyph-search" : "btn-empty-open-pad"
      );
      elements.glyphGrid.appendChild(empty);
      return;
    }

    const metrics = computeProfileMetrics(currentData?.glifos || []);
    const frag = document.createDocumentFragment();

    for (const glyph of glyphs) {
      const card = document.createElement("div");
      card.className = "glyph-card";

      const header = document.createElement("div");
      header.className = "glyph-card-header";

      const title = document.createElement("div");
      title.className = "glyph-char-title";
      const labelSpan = document.createElement("span");
      labelSpan.textContent = glyph.label || glyph.char;
      const uniSpan = document.createElement("span");
      uniSpan.className = "glyph-unicode";
      uniSpan.textContent = glyph.unicode;
      title.append(labelSpan, uniSpan);

      const rightGroup = document.createElement("div");
      rightGroup.className = "glyph-card-actions";

      const countSpan = document.createElement("span");
      countSpan.className = "glyph-unicode glyph-vars-badge";
      countSpan.textContent = t("profiles.variationsCount", {
        count: glyph.variacoes.length,
      });

      const drawBtn = document.createElement("button");
      drawBtn.type = "button";
      drawBtn.className = "btn btn-sm";
      drawBtn.textContent = t("profiles.drawVariation");
      drawBtn.disabled = readonly;
      drawBtn.addEventListener("click", () => {
        onDrawGlyph?.({
          profilePath: currentProfile,
          char: glyph.char,
          label: glyph.label || glyph.char,
          unicode: glyph.unicode,
          savedCount: glyph.variacoes.length,
          readonly,
        });
      });

      rightGroup.append(countSpan, drawBtn);
      header.append(title, rightGroup);
      card.appendChild(header);

      const list = document.createElement("div");
      list.className = "variation-list";

      for (const variation of glyph.variacoes) {
        const row = document.createElement("div");
        row.className = "variation-row";

        const isCenter = variation.alinhamento === "centro";
        const scale = isCenter ? metrics.centerPxScale : metrics.pxScale;
        const refY = isCenter ? metrics.centerY : metrics.baselineY;

        const stage = document.createElement("div");
        stage.className = "glyph-stage";
        stage.dataset.align = isCenter ? "centro" : "base";

        const guides = document.createElement("div");
        guides.className = "glyph-guides";
        guides.setAttribute("aria-hidden", "true");

        if (isCenter) {
          guides.append(
            createGuideLine("glyph-guide--top", 0.12 * STAGE_HEIGHT_PX, t("regions.valignTop")),
            createGuideLine("glyph-guide--center", metrics.centerY, t("digital.guideCenter")),
            createGuideLine("glyph-guide--bottom", 0.88 * STAGE_HEIGHT_PX, t("regions.valignBottom"))
          );
        } else {
          guides.append(
            createGuideLine(
              "glyph-guide--asc",
              metrics.baselineY - metrics.refCapH * metrics.pxScale,
              t("digital.guideAsc")
            ),
            createGuideLine(
              "glyph-guide--x",
              metrics.baselineY - metrics.refXH * metrics.pxScale,
              t("digital.guideX")
            ),
            createGuideLine("glyph-guide--base", metrics.baselineY, t("digital.guideBase")),
            createGuideLine(
              "glyph-guide--desc",
              metrics.baselineY + metrics.refDescH * metrics.pxScale,
              t("digital.guideDesc")
            )
          );
        }
        stage.appendChild(guides);

        let glyphImg = null;
        const updateGlyphPosition = () => {
          if (!glyphImg) return;
          const wPx = Math.max(1, (Number(variation.largura) || 1) * scale);
          const hPx = Math.max(1, (Number(variation.altura) || 1) * scale);
          const bo = Number(variation.baseline_offset) || 0;
          const topPx = refY - bo * scale;
          glyphImg.style.width = `${wPx.toFixed(2)}px`;
          glyphImg.style.height = `${hPx.toFixed(2)}px`;
          glyphImg.style.top = `${topPx.toFixed(2)}px`;
          glyphImg.style.left = wPx > STAGE_WIDTH_PX - 24 ? "50%" : "58%";
        };

        if (variation.preview_data_url) {
          glyphImg = document.createElement("img");
          glyphImg.className = "glyph-stage-img";
          glyphImg.src = variation.preview_data_url;
          glyphImg.alt = glyph.label || glyph.char;
          updateGlyphPosition();
          stage.appendChild(glyphImg);
        }

        const meta = document.createElement("div");
        meta.className = "variation-meta";

        const offsetLabel = document.createElement("span");
        offsetLabel.className = "variation-offset";
        offsetLabel.textContent = t("profiles.baseline", {
          val: variation.baseline_offset,
        });

        const actions = document.createElement("div");
        actions.className = "variation-actions";

        const btnMinus = document.createElement("button");
        btnMinus.type = "button";
        btnMinus.className = "btn btn-sm";
        btnMinus.textContent = "-1 px";
        btnMinus.title = isCenter
          ? t("profiles.nudgeDownCenter")
          : t("profiles.nudgeDownBase");
        btnMinus.disabled = readonly;

        const btnPlus = document.createElement("button");
        btnPlus.type = "button";
        btnPlus.className = "btn btn-sm";
        btnPlus.textContent = "+1 px";
        btnPlus.title = isCenter
          ? t("profiles.nudgeUpCenter")
          : t("profiles.nudgeUpBase");
        btnPlus.disabled = readonly;

        const btnDelete = document.createElement("button");
        btnDelete.type = "button";
        btnDelete.className = "btn btn-sm btn-danger-ghost";
        btnDelete.textContent = t("profiles.deleteVar");
        btnDelete.disabled = readonly;

        const rowButtons = [btnMinus, btnPlus, btnDelete];

        btnMinus.addEventListener("click", async () => {
          await adjustOffset(glyph.char, variation, -1, offsetLabel, updateGlyphPosition, rowButtons);
        });

        btnPlus.addEventListener("click", async () => {
          await adjustOffset(glyph.char, variation, +1, offsetLabel, updateGlyphPosition, rowButtons);
        });

        btnDelete.addEventListener("click", async () => {
          await handleDeleteVariation(glyph, variation.index, rowButtons);
        });

        actions.append(btnMinus, btnPlus, btnDelete);
        meta.append(offsetLabel, actions);
        row.append(stage, meta);
        list.appendChild(row);
      }

      card.appendChild(list);
      frag.appendChild(card);
    }

    elements.glyphGrid.appendChild(frag);
  }

  function render() {
    updateCoverage();
    if (filterMode === "missing") {
      renderMissingGrid();
    } else {
      renderGlyphGrid();
    }
  }

  function setRowDisabled(rowButtons, disabled) {
    const readonly = Boolean(currentData?.readonly);
    for (const btn of rowButtons || []) {
      btn.disabled = Boolean(disabled) || readonly;
    }
  }

  async function adjustOffset(char, variation, deltaPx, offsetLabel, updateGlyphPosition, rowButtons = []) {
    setRowDisabled(rowButtons, true);
    try {
      const res = await api().update_glyph_offset(
        currentProfile,
        char,
        variation.index,
        deltaPx
      );
      if (!res?.ok) {
        showToast(formatBackendError(res, "common.error"), "error");
        return;
      }
      variation.baseline_offset = res.variation.baseline_offset;
      offsetLabel.textContent = t("profiles.baseline", {
        val: variation.baseline_offset,
      });
      updateGlyphPosition?.();
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
    } finally {
      setRowDisabled(rowButtons, false);
    }
  }

  async function handleDeleteVariation(glyph, index, rowButtons = []) {
    const confirmed = await confirmAction(
      t("profiles.deleteTitle"),
      t("profiles.deleteConfirm", { label: glyph.label || glyph.char }),
      { variant: "danger" }
    );
    if (!confirmed) return;

    setRowDisabled(rowButtons, true);
    try {
      const res = await api().delete_glyph_variation(currentProfile, glyph.char, index);
      if (!res?.ok) {
        showToast(formatBackendError(res, "common.error"), "error");
        return;
      }
      showToast(t("profiles.deletedToast"), "success");
      await loadGlyphs(currentProfile);
      await onProfilesChanged?.();
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
    } finally {
      setRowDisabled(rowButtons, false);
    }
  }

  async function loadGlyphs(profilePath) {
    if (!profilePath) return;
    const requestId = ++glyphsRequestId;
    currentProfile = profilePath;
    elements.profileSelect.value = profilePath;
    setLoadingState(true);
    try {
      const res = await api().list_glyphs(profilePath);
      if (requestId !== glyphsRequestId) return;
      if (!res?.ok) {
        showToast(formatBackendError(res, "common.error"), "error");
        return;
      }
      currentData = res;
      render();
    } catch (err) {
      if (requestId !== glyphsRequestId) return;
      showToast(err?.message || t("common.error"), "error");
    } finally {
      if (requestId === glyphsRequestId) {
        setLoadingState(false);
      }
    }
  }

  function openNewProfileModal(onCreated = null) {
    onNewProfileCreatedCallback = typeof onCreated === "function" ? onCreated : null;
    elements.newProfileNameInput.value = "";
    elements.modalNewProfile.classList.remove("is-hidden");
    stopNewProfileFocusTrap = trapModalFocus(elements.modalNewProfile, {
      onEscape: onNewProfileEscape,
    });
    elements.newProfileNameInput.focus();
  }

  function onNewProfileEscape() {
    if (!isCreatingNewProfile) closeNewProfileModal();
  }

  function closeNewProfileModal() {
    if (isCreatingNewProfile) return;
    onNewProfileCreatedCallback = null;
    elements.modalNewProfile.classList.add("is-hidden");
    stopNewProfileFocusTrap?.();
    stopNewProfileFocusTrap = null;
  }

  async function submitNewProfile() {
    if (isCreatingNewProfile) return;
    const name = elements.newProfileNameInput.value.trim();
    if (!name) {
      showToast(t("profiles.emptyNameError"), "warning");
      return;
    }
    const cloneFrom = elements.cloneSelect.value || null;
    const callback = onNewProfileCreatedCallback;
    isCreatingNewProfile = true;
    elements.confirmNewProfileBtn.disabled = true;
    elements.cancelNewProfileBtn.disabled = true;
    try {
      const res = await api().create_profile(name, cloneFrom);
      if (!res?.ok) {
        showToast(formatBackendError(res, "common.error"), "error");
        return;
      }
      isCreatingNewProfile = false;
      closeNewProfileModal();
      showToast(t("profiles.createdToast", { name: res.profile.nome }), "success");
      await onProfilesChanged?.(res.profile.caminho);
      await loadGlyphs(res.profile.caminho);
      await callback?.(res.profile);
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
    } finally {
      isCreatingNewProfile = false;
      elements.confirmNewProfileBtn.disabled = false;
      elements.cancelNewProfileBtn.disabled = false;
    }
  }

  // Events
  elements.profileSelect.addEventListener("change", () => {
    const val = elements.profileSelect.value;
    onSelectProfile?.(val);
    loadGlyphs(val);
  });

  elements.searchInput.addEventListener("input", () => {
    searchQuery = elements.searchInput.value.trim();
    render();
  });

  elements.filterAllBtn.addEventListener("click", () => {
    filterMode = "all";
    elements.filterAllBtn.classList.add("is-active");
    elements.filterMissingBtn.classList.remove("is-active");
    elements.filterAllBtn.setAttribute("aria-pressed", "true");
    elements.filterMissingBtn.setAttribute("aria-pressed", "false");
    render();
  });

  elements.filterMissingBtn.addEventListener("click", () => {
    filterMode = "missing";
    elements.filterMissingBtn.classList.add("is-active");
    elements.filterAllBtn.classList.remove("is-active");
    elements.filterMissingBtn.setAttribute("aria-pressed", "true");
    elements.filterAllBtn.setAttribute("aria-pressed", "false");
    render();
  });

  elements.newProfileBtn.addEventListener("click", () => openNewProfileModal());
  elements.demoCreateProfileBtn?.addEventListener("click", () => openNewProfileModal());
  elements.cancelNewProfileBtn.addEventListener("click", closeNewProfileModal);
  elements.confirmNewProfileBtn.addEventListener("click", submitNewProfile);
  elements.newProfileNameInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      submitNewProfile();
    } else if (e.key === "Escape") {
      onNewProfileEscape();
    }
  });

  return {
    setProfiles,
    loadGlyphs,
    openNewProfileModal,
    refreshLabels: () => {
      if (currentData) render();
    },
  };
}
