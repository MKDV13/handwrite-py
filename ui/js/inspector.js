import { t } from "./i18n.js";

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

function calcBaselinePercent(variation) {
  const h = Number(variation.altura) || 1;
  const bo = Number(variation.baseline_offset) || 0;
  const pct = (bo / h) * 100;
  return Math.max(0, Math.min(100, pct));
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
      const msg = document.createElement("div");
      msg.style.color = "var(--success)";
      msg.textContent = t("profiles.noMissing");
      elements.missingGrid.appendChild(msg);
      return;
    }

    if (filtered.length === 0) {
      const msg = document.createElement("div");
      msg.style.color = "var(--text-muted)";
      msg.textContent = t("profiles.emptyGlyphs");
      elements.missingGrid.appendChild(msg);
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
    elements.missingGrid.classList.add("is-hidden");
    elements.glyphGrid.classList.remove("is-hidden");
    elements.glyphGrid.replaceChildren();

    const glyphs = (currentData?.glifos || []).filter((g) =>
      matchesQuery(g.char, g.label, g.unicode)
    );
    const readonly = Boolean(currentData?.readonly);

    if (glyphs.length === 0) {
      const empty = document.createElement("div");
      empty.className = "status-box";
      empty.textContent = t("profiles.emptyGlyphs");
      elements.glyphGrid.appendChild(empty);
      return;
    }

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
      countSpan.className = "glyph-unicode";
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

        const stage = document.createElement("div");
        stage.className = "glyph-stage";

        const imgWrap = document.createElement("div");
        imgWrap.className = "glyph-img-wrap";

        if (variation.preview_data_url) {
          const img = document.createElement("img");
          img.src = variation.preview_data_url;
          img.alt = glyph.label || glyph.char;
          imgWrap.appendChild(img);
        }

        const baseline = document.createElement("div");
        baseline.className = "baseline-line";
        baseline.style.top = `${calcBaselinePercent(variation)}%`;
        imgWrap.appendChild(baseline);
        stage.appendChild(imgWrap);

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
        btnMinus.disabled = readonly;

        const btnPlus = document.createElement("button");
        btnPlus.type = "button";
        btnPlus.className = "btn btn-sm";
        btnPlus.textContent = "+1 px";
        btnPlus.disabled = readonly;

        const btnDelete = document.createElement("button");
        btnDelete.type = "button";
        btnDelete.className = "btn btn-sm btn-danger-ghost";
        btnDelete.textContent = t("profiles.deleteVar");
        btnDelete.disabled = readonly;

        const rowButtons = [btnMinus, btnPlus, btnDelete];

        btnMinus.addEventListener("click", async () => {
          await adjustOffset(glyph.char, variation, -1, offsetLabel, baseline, rowButtons);
        });

        btnPlus.addEventListener("click", async () => {
          await adjustOffset(glyph.char, variation, +1, offsetLabel, baseline, rowButtons);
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

  async function adjustOffset(char, variation, deltaPx, offsetLabel, baselineEl, rowButtons = []) {
    setRowDisabled(rowButtons, true);
    try {
      const res = await api().update_glyph_offset(
        currentProfile,
        char,
        variation.index,
        deltaPx
      );
      if (!res?.ok) {
        showToast(res?.error || t("common.error"), "error");
        return;
      }
      variation.baseline_offset = res.variation.baseline_offset;
      offsetLabel.textContent = t("profiles.baseline", {
        val: variation.baseline_offset,
      });
      baselineEl.style.top = `${calcBaselinePercent(variation)}%`;
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
    } finally {
      setRowDisabled(rowButtons, false);
    }
  }

  async function handleDeleteVariation(glyph, index, rowButtons = []) {
    const confirmed = await confirmAction(
      t("profiles.deleteTitle"),
      t("profiles.deleteConfirm", { label: glyph.label || glyph.char })
    );
    if (!confirmed) return;

    setRowDisabled(rowButtons, true);
    try {
      const res = await api().delete_glyph_variation(currentProfile, glyph.char, index);
      if (!res?.ok) {
        showToast(res?.error || t("common.error"), "error");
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
    const reqId = ++glyphsRequestId;
    currentProfile = profilePath;
    elements.profileSelect.value = profilePath;
    try {
      const res = await api().list_glyphs(profilePath);
      if (reqId !== glyphsRequestId) return;
      if (!res?.ok) {
        showToast(res?.error || t("common.error"), "error");
        return;
      }
      currentData = res;
      render();
    } catch (err) {
      if (reqId !== glyphsRequestId) return;
      showToast(err?.message || t("common.error"), "error");
    }
  }

  function onNewProfileEscape(e) {
    if (e.key === "Escape") {
      closeNewProfileModal();
    }
  }

  function openNewProfileModal(onCreated = null) {
    onNewProfileCreatedCallback = typeof onCreated === "function" ? onCreated : null;
    elements.newProfileNameInput.value = "";
    elements.modalNewProfile.classList.remove("is-hidden");
    window.addEventListener("keydown", onNewProfileEscape);
    elements.newProfileNameInput.focus();
  }

  function closeNewProfileModal() {
    onNewProfileCreatedCallback = null;
    elements.modalNewProfile.classList.add("is-hidden");
    window.removeEventListener("keydown", onNewProfileEscape);
  }

  async function submitNewProfile() {
    const name = elements.newProfileNameInput.value.trim();
    if (!name) {
      showToast(t("profiles.emptyNameError"), "warning");
      return;
    }
    const cloneFrom = elements.cloneSelect.value || null;
    const callback = onNewProfileCreatedCallback;
    elements.confirmNewProfileBtn.disabled = true;
    try {
      const res = await api().create_profile(name, cloneFrom);
      if (!res?.ok) {
        showToast(res?.error || t("common.error"), "error");
        return;
      }
      closeNewProfileModal();
      showToast(t("profiles.createdToast", { name: res.profile.nome }), "success");
      await onProfilesChanged?.(res.profile.caminho);
      await loadGlyphs(res.profile.caminho);
      await callback?.(res.profile);
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
    } finally {
      elements.confirmNewProfileBtn.disabled = false;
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
    render();
  });

  elements.filterMissingBtn.addEventListener("click", () => {
    filterMode = "missing";
    elements.filterMissingBtn.classList.add("is-active");
    elements.filterAllBtn.classList.remove("is-active");
    render();
  });

  elements.newProfileBtn.addEventListener("click", openNewProfileModal);
  elements.cancelNewProfileBtn.addEventListener("click", closeNewProfileModal);
  elements.confirmNewProfileBtn.addEventListener("click", submitNewProfile);
  elements.newProfileNameInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      submitNewProfile();
    } else if (e.key === "Escape") {
      closeNewProfileModal();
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
