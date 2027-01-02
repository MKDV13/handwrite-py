import { formatBackendError, t } from "./i18n.js";
import { trapModalFocus } from "./modals.js";

const LOGICAL_SIZE = 480;
const BASELINE_RATIO_BASE = 0.72;
const BASELINE_RATIO_CENTER = 0.50;
const DEFAULT_STROKE_WIDTH = 9;

const CENTER_ALIGNED_CHARS = new Set([
  "∫",
  "∬",
  "∭",
  "∮",
  "∑",
  "∏",
  "\uE001",
  "\uE002",
  "\uE003",
  "\uE004",
  "\uE005",
  "\uE006",
  "\uE007",
]);

const EXACT_HINT_KEYS = {
  "0": "digital.hint.zero",
  O: "digital.hint.upperO",
  o: "digital.hint.lowerO",
  "1": "digital.hint.one",
  I: "digital.hint.upperI",
  l: "digital.hint.lowerL",
  "|": "digital.hint.pipe",
  "'": "digital.hint.apostrophe",
  '"': "digital.hint.quote",
  ",": "digital.hint.comma",
  ".": "digital.hint.period",
  "-": "digital.hint.hyphen",
  "ª": "digital.hint.ordFem",
  "º": "digital.hint.ordMasc",
  "°": "digital.hint.degree",
  "·": "digital.hint.cdot",
  "×": "digital.hint.times",
  "\u20d7": "digital.hint.vecArrow",
  "œ": "digital.hint.ligatureLower",
  "æ": "digital.hint.ligatureLower",
  "Œ": "digital.hint.ligatureUpper",
  "Æ": "digital.hint.ligatureUpper",
  "«": "digital.hint.guillemet",
  "»": "digital.hint.guillemet",
  "€": "digital.hint.euro",
  "’": "digital.hint.apostrophe",
};

const DESCENDERS = new Set([..."gjpqyÿçдруфцщ"]);
const DELIMITERS_2L = new Set([
  "\uE001",
  "\uE002",
  "\uE003",
  "\uE004",
  "\uE005",
  "\uE006",
  "\uE007",
]);
const TALL_OPS = new Set(["∫", "∬", "∭", "∮", "∑", "∏"]);
const DIGITAL_MATH_SET = new Set([
  ..."+=±×·÷<>≤≥≠≈≡∝°[]{}|%∂∇∫∬∭∮∑∏√∞→⇒\u20d7ℝℕℤ∈∪∩αβγδεηθλμνπρστφψωΔΣΦΨΩ",
  ...DELIMITERS_2L,
]);
const MATH_FALLBACK_NAMES = {
  "±": "+/-",
  "×": "x",
  "·": "cdot",
  "÷": "div",
  "≤": "<=",
  "≥": ">=",
  "≠": "!=",
  "≈": "approx",
  "≡": "equiv",
  "∝": "propto",
  "°": "deg",
  "∂": "partial",
  "∇": "nabla",
  "∫": "int",
  "∬": "iint",
  "∭": "iiint",
  "∮": "oint",
  "∑": "sum",
  "∏": "prod",
  "√": "sqrt",
  "∞": "infty",
  "→": "->",
  "⇒": "=>",
  "\u20d7": "vec ->",
  "ℝ": "R_real",
  "ℕ": "N_nat",
  "ℤ": "Z_int",
  "∈": "in",
  "∪": "cup",
  "∩": "cap",
  "α": "alpha",
  "β": "beta",
  "γ": "gamma",
  "δ": "delta",
  "ε": "epsilon",
  "η": "eta",
  "θ": "theta",
  "λ": "lambda",
  "μ": "mu",
  "ν": "nu",
  "π": "pi",
  "ρ": "rho",
  "σ": "sigma",
  "τ": "tau",
  "φ": "phi",
  "ψ": "psi",
  "ω": "omega",
  "Δ": "Delta",
  "Σ": "Sigma",
  "Φ": "Phi",
  "Ψ": "Psi",
  "Ω": "Omega",
  "\uE001": "2L (",
  "\uE002": "2L )",
  "\uE003": "2L [",
  "\uE004": "2L ]",
  "\uE005": "2L {",
  "\uE006": "2L }",
  "\uE007": "2L |",
};

function getHintKeyForChar(ch) {
  if (!ch) return "digital.hint.punctuation";
  if (EXACT_HINT_KEYS[ch]) return EXACT_HINT_KEYS[ch];
  if (DELIMITERS_2L.has(ch)) return "digital.hint.delim2L";
  if (TALL_OPS.has(ch)) return "digital.hint.tallOp";
  if (DESCENDERS.has(ch)) return "digital.hint.descender";
  const code = ch.codePointAt(0) || 0;
  if (code >= 0x0400 && code <= 0x04ff) {
    return ch === ch.toUpperCase() && ch !== ch.toLowerCase()
      ? "digital.hint.cyrillicUpper"
      : "digital.hint.cyrillicLower";
  }
  const isGreek =
    (code >= 0x0370 && code <= 0x03ff) || (code >= 0x1f00 && code <= 0x1fff);
  if (
    isGreek ||
    (DIGITAL_MATH_SET.has(ch) && (code > 127 || Boolean(MATH_FALLBACK_NAMES[ch])))
  ) {
    return "digital.hint.mathSymbol";
  }
  if (/^[0-9]$/.test(ch)) return "digital.hint.digit";
  if (ch !== ch.toLowerCase() && ch === ch.toUpperCase()) {
    return "digital.hint.latinUpper";
  }
  if (ch !== ch.toUpperCase() && ch === ch.toLowerCase()) {
    return "digital.hint.latinLower";
  }
  return "digital.hint.punctuation";
}

function formatHintText(hintKey, mathName = "") {
  const base = t(hintKey || "digital.hint.punctuation");
  if (mathName && hintKey === "digital.hint.mathSymbol") {
    return `${base} (${mathName})`;
  }
  return base;
}

function getEffectiveDpr() {
  return Math.min(Math.max(window.devicePixelRatio || 1, 1), 3);
}

function evalQuadratic(p0, p1, p2, s) {
  const inv = 1 - s;
  return inv * inv * p0 + 2 * inv * s * p1 + s * s * p2;
}

function renderStrokeToContext(ctx, stroke, color = "#141414") {
  const pts = stroke?.points || [];
  if (pts.length === 0) return;

  ctx.save();
  ctx.fillStyle = color;
  ctx.strokeStyle = color;
  ctx.lineCap = "round";
  ctx.lineJoin = "round";

  if (pts.length === 1) {
    const p = pts[0];
    ctx.beginPath();
    ctx.arc(p.x, p.y, Math.max(0.75, p.w * 0.5), 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();
    return;
  }

  if (pts.length === 2) {
    const a = pts[0];
    const b = pts[1];
    ctx.beginPath();
    ctx.lineWidth = Math.max(1, (a.w + b.w) * 0.5);
    ctx.moveTo(a.x, a.y);
    ctx.lineTo(b.x, b.y);
    ctx.stroke();
    ctx.restore();
    return;
  }

  // Smooth quadratic midpoint spline with variable width subdivision
  let prevMidX = (pts[0].x + pts[1].x) * 0.5;
  let prevMidY = (pts[0].y + pts[1].y) * 0.5;
  let prevMidW = (pts[0].w + pts[1].w) * 0.5;

  // Initial segment from p0 to first midpoint
  ctx.beginPath();
  ctx.lineWidth = Math.max(1, (pts[0].w + prevMidW) * 0.5);
  ctx.moveTo(pts[0].x, pts[0].y);
  ctx.lineTo(prevMidX, prevMidY);
  ctx.stroke();

  for (let i = 1; i < pts.length - 1; i += 1) {
    const curr = pts[i];
    const next = pts[i + 1];
    const midX = (curr.x + next.x) * 0.5;
    const midY = (curr.y + next.y) * 0.5;
    const midW = (curr.w + next.w) * 0.5;

    if (Math.abs(midW - prevMidW) < 0.35 && Math.abs(curr.w - prevMidW) < 0.35) {
      ctx.beginPath();
      ctx.lineWidth = Math.max(1, (prevMidW + curr.w + midW) / 3);
      ctx.moveTo(prevMidX, prevMidY);
      ctx.quadraticCurveTo(curr.x, curr.y, midX, midY);
      ctx.stroke();
    } else {
      const dist =
        Math.hypot(curr.x - prevMidX, curr.y - prevMidY) +
        Math.hypot(midX - curr.x, midY - curr.y);
      const steps = Math.max(3, Math.min(12, Math.ceil(dist / 2.2)));
      let sx = prevMidX;
      let sy = prevMidY;
      for (let s = 1; s <= steps; s += 1) {
        const u = s / steps;
        const ex = evalQuadratic(prevMidX, curr.x, midX, u);
        const ey = evalQuadratic(prevMidY, curr.y, midY, u);
        const ew = evalQuadratic(prevMidW, curr.w, midW, u);
        ctx.beginPath();
        ctx.lineWidth = Math.max(1, ew);
        ctx.moveTo(sx, sy);
        ctx.lineTo(ex, ey);
        ctx.stroke();
        sx = ex;
        sy = ey;
      }
    }

    prevMidX = midX;
    prevMidY = midY;
    prevMidW = midW;
  }

  // Final segment from last midpoint to last point
  const last = pts[pts.length - 1];
  ctx.beginPath();
  ctx.lineWidth = Math.max(1, (prevMidW + last.w) * 0.5);
  ctx.moveTo(prevMidX, prevMidY);
  ctx.lineTo(last.x, last.y);
  ctx.stroke();

  ctx.restore();
}

export function createDrawingCanvas({ inkCanvas, guideCanvas, onChange }) {
  const inkCtx = inkCanvas.getContext("2d");
  const guideCtx = guideCanvas.getContext("2d");

  let dpr = getEffectiveDpr();
  let baseWidth = DEFAULT_STROKE_WIDTH;
  let strokes = [];
  let redoStack = [];
  let activeStroke = null;
  let activePointerId = null;
  let lastPoint = null;
  let smoothPressure = 0.5;
  let smoothSpeedFactor = 1.0;
  let currentGuide = { alinhamento: "base", baselineRatio: BASELINE_RATIO_BASE };
  let isReadonly = false;

  function configureCanvasDpr() {
    dpr = getEffectiveDpr();
    const px = Math.round(LOGICAL_SIZE * dpr);
    for (const c of [inkCanvas, guideCanvas]) {
      if (c.width !== px || c.height !== px) {
        c.width = px;
        c.height = px;
      }
    }
    inkCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
    guideCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }

  function redrawInk() {
    inkCtx.clearRect(0, 0, LOGICAL_SIZE, LOGICAL_SIZE);
    for (const st of strokes) {
      renderStrokeToContext(inkCtx, st, "#141414");
    }
    if (activeStroke) {
      renderStrokeToContext(inkCtx, activeStroke, "#141414");
    }
  }

  function drawGuides(guide = currentGuide) {
    currentGuide = {
      alinhamento: guide?.alinhamento === "centro" ? "centro" : "base",
      baselineRatio:
        typeof guide?.baselineRatio === "number" &&
        Number.isFinite(guide.baselineRatio) &&
        guide.baselineRatio > 0 &&
        guide.baselineRatio < 1
          ? guide.baselineRatio
          : guide?.alinhamento === "centro"
            ? BASELINE_RATIO_CENTER
            : BASELINE_RATIO_BASE,
    };

    guideCtx.clearRect(0, 0, LOGICAL_SIZE, LOGICAL_SIZE);

    // Subtle vertical center reference
    guideCtx.save();
    guideCtx.strokeStyle = "rgba(100, 116, 139, 0.18)";
    guideCtx.lineWidth = 1;
    guideCtx.setLineDash([4, 6]);
    guideCtx.beginPath();
    guideCtx.moveTo(LOGICAL_SIZE / 2, 16);
    guideCtx.lineTo(LOGICAL_SIZE / 2, LOGICAL_SIZE - 16);
    guideCtx.stroke();
    guideCtx.restore();

    const drawHLine = (ratio, color, width, dash, label) => {
      const y = Math.round(ratio * LOGICAL_SIZE) + 0.5;
      guideCtx.save();
      guideCtx.strokeStyle = color;
      guideCtx.lineWidth = width;
      guideCtx.setLineDash(dash);
      guideCtx.beginPath();
      guideCtx.moveTo(14, y);
      guideCtx.lineTo(LOGICAL_SIZE - 14, y);
      guideCtx.stroke();
      guideCtx.setLineDash([]);
      if (label) {
        guideCtx.font = "500 11px -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif";
        guideCtx.fillStyle = color;
        guideCtx.textBaseline = "bottom";
        guideCtx.fillText(label, 18, y - 4);
      }
      guideCtx.restore();
    };

    if (currentGuide.alinhamento === "centro") {
      drawHLine(0.12, "rgba(100, 116, 139, 0.35)", 1, [6, 5], "");
      drawHLine(
        currentGuide.baselineRatio,
        "#0ea5e9",
        2,
        [],
        t("digital.guideCenter")
      );
      drawHLine(0.88, "rgba(100, 116, 139, 0.35)", 1, [6, 5], "");
    } else {
      drawHLine(0.24, "rgba(100, 116, 139, 0.36)", 1, [6, 5], t("digital.guideAsc"));
      drawHLine(0.42, "rgba(100, 116, 139, 0.42)", 1, [4, 4], t("digital.guideX"));
      drawHLine(
        currentGuide.baselineRatio,
        "#0ea5e9",
        2,
        [],
        t("digital.guideBase")
      );
      drawHLine(0.92, "rgba(100, 116, 139, 0.36)", 1, [6, 5], t("digital.guideDesc"));
    }
  }

  function toLogicalCoords(e) {
    const rect = inkCanvas.getBoundingClientRect();
    const w = rect.width || LOGICAL_SIZE;
    const h = rect.height || LOGICAL_SIZE;
    const x = Math.max(0, Math.min(LOGICAL_SIZE, ((e.clientX - rect.left) / w) * LOGICAL_SIZE));
    const y = Math.max(0, Math.min(LOGICAL_SIZE, ((e.clientY - rect.top) / h) * LOGICAL_SIZE));
    return { x, y, time: Number.isFinite(e.timeStamp) ? e.timeStamp : performance.now() };
  }

  function computePointWidth(e, pt, isFirst) {
    const hasPenPressure =
      e.pointerType === "pen" && Number.isFinite(e.pressure) && e.pressure > 0;
    if (hasPenPressure) {
      const clampedP = Math.max(0.05, Math.min(1.0, e.pressure));
      smoothPressure = isFirst ? clampedP : smoothPressure * 0.55 + clampedP * 0.45;
      const mult = 0.42 + smoothPressure * 0.96; // [0.42 .. 1.38]
      return Math.max(1.5, baseWidth * mult);
    }

    if (isFirst || !lastPoint) {
      smoothSpeedFactor = 1.0;
      return baseWidth;
    }

    const dt = Math.max(4, pt.time - lastPoint.time);
    const dist = Math.hypot(pt.x - lastPoint.x, pt.y - lastPoint.y);
    const speed = dist / dt; // logical px per ms
    // Faster strokes become subtly thinner for an organic pen feel
    const targetFactor = Math.max(0.74, Math.min(1.12, 1.12 - speed * 0.22));
    smoothSpeedFactor = smoothSpeedFactor * 0.65 + targetFactor * 0.35;
    return Math.max(1.5, baseWidth * smoothSpeedFactor);
  }

  function notifyChange() {
    onChange?.({
      hasInk: strokes.length > 0,
      canUndo: strokes.length > 0,
      canRedo: redoStack.length > 0,
    });
  }

  function finishStroke(pointerId = null) {
    if (!activeStroke) return;
    if (pointerId !== null && activePointerId !== null && pointerId !== activePointerId) {
      return;
    }
    const capturedId = activePointerId;
    if (capturedId !== null) {
      try {
        if (inkCanvas.hasPointerCapture?.(capturedId)) {
          inkCanvas.releasePointerCapture(capturedId);
        }
      } catch {
        // Ignore release errors
      }
    }
    strokes.push(activeStroke);
    redoStack = [];
    activeStroke = null;
    activePointerId = null;
    lastPoint = null;
    redrawInk();
    notifyChange();
  }

  function blurActivePadControl() {
    const active = document.activeElement;
    if (!active || active === inkCanvas) return;
    const tag = String(active.tagName || "").toUpperCase();
    const isRange = tag === "INPUT" && String(active.type || "").toLowerCase() === "range";
    if (tag === "BUTTON" || tag === "SELECT" || isRange) {
      active.blur?.();
    }
  }

  function onPointerDown(e) {
    if (isReadonly) return;
    if (e.pointerType === "mouse" && e.button !== 0) return;
    if (activePointerId !== null) return;
    blurActivePadControl();
    e.preventDefault();

    activePointerId = e.pointerId;
    try {
      inkCanvas.setPointerCapture?.(e.pointerId);
    } catch {
      // Ignore capture errors
    }

    const pt = toLogicalCoords(e);
    const w = computePointWidth(e, pt, true);
    activeStroke = {
      pointerType: e.pointerType || "mouse",
      points: [{ x: pt.x, y: pt.y, w }],
    };
    lastPoint = pt;
    redrawInk();
  }

  function onPointerMove(e) {
    if (!activeStroke || e.pointerId !== activePointerId) return;
    e.preventDefault();

    const events =
      typeof e.getCoalescedEvents === "function" ? e.getCoalescedEvents() : [e];
    const batch = events && events.length > 0 ? events : [e];

    let added = false;
    for (const ev of batch) {
      const pt = toLogicalCoords(ev);
      if (lastPoint && Math.hypot(pt.x - lastPoint.x, pt.y - lastPoint.y) < 0.8) {
        continue;
      }
      const w = computePointWidth(ev, pt, false);
      activeStroke.points.push({ x: pt.x, y: pt.y, w });
      lastPoint = pt;
      added = true;
    }

    if (added) {
      redrawInk();
    }
  }

  function onPointerUp(e) {
    finishStroke(e.pointerId);
  }

  function onPointerCancel(e) {
    finishStroke(e.pointerId);
  }

  function onLostPointerCapture(e) {
    finishStroke(e.pointerId);
  }

  inkCanvas.addEventListener("pointerdown", onPointerDown);
  inkCanvas.addEventListener("pointermove", onPointerMove);
  inkCanvas.addEventListener("pointerup", onPointerUp);
  inkCanvas.addEventListener("pointercancel", onPointerCancel);
  inkCanvas.addEventListener("lostpointercapture", onLostPointerCapture);

  configureCanvasDpr();
  drawGuides(currentGuide);
  redrawInk();

  return {
    drawGuides,
    refreshDpr() {
      configureCanvasDpr();
      drawGuides(currentGuide);
      redrawInk();
    },
    setBaseWidth(width) {
      const parsed = Number.parseFloat(width);
      if (Number.isFinite(parsed)) {
        baseWidth = Math.max(3, Math.min(20, parsed));
      }
    },
    setReadonly(flag) {
      isReadonly = Boolean(flag);
      inkCanvas.classList.toggle("is-readonly", isReadonly);
    },
    undo() {
      if (strokes.length === 0) return false;
      redoStack.push(strokes.pop());
      redrawInk();
      notifyChange();
      return true;
    },
    redo() {
      if (redoStack.length === 0) return false;
      strokes.push(redoStack.pop());
      redrawInk();
      notifyChange();
      return true;
    },
    clear() {
      if (strokes.length === 0 && redoStack.length === 0 && !activeStroke) {
        return false;
      }
      activeStroke = null;
      activePointerId = null;
      lastPoint = null;
      strokes = [];
      redoStack = [];
      redrawInk();
      notifyChange();
      return true;
    },
    hasInk() {
      return strokes.length > 0;
    },
    canUndo() {
      return strokes.length > 0;
    },
    canRedo() {
      return redoStack.length > 0;
    },
    exportPngDataUrl() {
      const offscreen = document.createElement("canvas");
      offscreen.width = LOGICAL_SIZE;
      offscreen.height = LOGICAL_SIZE;
      const offCtx = offscreen.getContext("2d");
      offCtx.clearRect(0, 0, LOGICAL_SIZE, LOGICAL_SIZE);
      for (const st of strokes) {
        renderStrokeToContext(offCtx, st, "#000000");
      }
      return offscreen.toDataURL("image/png");
    },
  };
}

function isEditableTarget(el) {
  if (!el) return false;
  const tag = String(el.tagName || "").toUpperCase();
  if (tag === "INPUT" || tag === "SELECT" || tag === "TEXTAREA" || tag === "BUTTON") {
    return true;
  }
  if (el.isContentEditable) return true;
  return false;
}

export function createDigitalCapture({
  guidedEls,
  modalEls,
  api,
  showToast,
  onOpenNewProfile,
  onGlyphSaved,
  onModalClosed = null,
  isOtherModalOpen,
  isSheetsViewActive,
}) {
  let profilesList = [];
  let queueItems = [];
  let currentIndex = 0;
  let targetVars = 2;
  let queueRequestId = 0;
  let isSavingGuided = false;
  let isSavingModal = false;
  let modalSavedAny = false;
  let stopModalFocusTrap = null;

  let modalState = {
    open: false,
    profilePath: "",
    char: "",
    label: "",
    unicode: "",
    alinhamento: "base",
    baselineRatio: BASELINE_RATIO_BASE,
    savedCount: 0,
    hintKey: "digital.hint.punctuation",
    mathName: "",
    readonly: false,
  };

  const guidedPad = createDrawingCanvas({
    inkCanvas: guidedEls.inkCanvas,
    guideCanvas: guidedEls.guideCanvas,
    onChange: () => updateGuidedButtons(),
  });

  const modalPad = createDrawingCanvas({
    inkCanvas: modalEls.inkCanvas,
    guideCanvas: modalEls.guideCanvas,
    onChange: () => updateModalButtons(),
  });

  function isSelectedProfileReadonly() {
    const opt = guidedEls.profileSelect.selectedOptions?.[0];
    return opt?.dataset.readonly === "true";
  }

  function currentGuidedItem() {
    if (queueItems.length === 0) return null;
    const idx = Math.max(0, Math.min(queueItems.length - 1, currentIndex));
    return queueItems[idx];
  }

  function updateGuidedButtons() {
    const readonly = isSelectedProfileReadonly();
    const hasItem = Boolean(currentGuidedItem());
    guidedPad.setReadonly(readonly || !hasItem || isSavingGuided);

    guidedEls.undoBtn.disabled = !guidedPad.canUndo() || isSavingGuided;
    guidedEls.redoBtn.disabled = !guidedPad.canRedo() || isSavingGuided;
    guidedEls.clearBtn.disabled = !guidedPad.hasInk() || isSavingGuided;
    guidedEls.saveBtn.disabled =
      readonly || !hasItem || !guidedPad.hasInk() || isSavingGuided;
    guidedEls.saveBtn.textContent = isSavingGuided
      ? t("digital.savingBtn")
      : t("digital.saveBtn");

    guidedEls.prevBtn.disabled = queueItems.length === 0 || currentIndex <= 0 || isSavingGuided;
    guidedEls.skipBtn.disabled =
      queueItems.length === 0 || currentIndex >= queueItems.length - 1 || isSavingGuided;
    guidedEls.nextBtn.disabled =
      queueItems.length === 0 || currentIndex >= queueItems.length - 1 || isSavingGuided;

    if (guidedEls.readonlyAlert) {
      guidedEls.readonlyAlert.classList.toggle("is-hidden", !readonly);
    }
  }

  function updateGuidedProgress() {
    const totalSlots = queueItems.length * targetVars;
    const doneSlots = queueItems.reduce(
      (sum, item) => sum + Math.min(targetVars, Number(item.saved_count) || 0),
      0
    );
    const pct = totalSlots > 0 ? Math.round((doneSlots / totalSlots) * 1000) / 10 : 0;
    guidedEls.progressStats.textContent = t("digital.progressLabel", {
      done: doneSlots,
      total: totalSlots,
    });
    guidedEls.progressBar.style.width = `${pct}%`;
  }

  function renderGuidedItem() {
    const item = currentGuidedItem();
    if (!item) {
      guidedEls.targetChar.textContent = "—";
      guidedEls.targetUnicode.textContent = "";
      guidedEls.targetHint.textContent = "";
      guidedEls.charVarsBadge.textContent = t("digital.charVarsBadge", {
        count: 0,
        target: targetVars,
      });
      guidedEls.charPosition.textContent = "";
      updateGuidedProgress();
      updateGuidedButtons();
      return;
    }

    guidedEls.targetChar.textContent = item.label || item.char;
    guidedEls.targetUnicode.textContent = item.unicode || "";
    guidedEls.targetHint.textContent = formatHintText(item.hint_key, item.math_name);
    guidedEls.charVarsBadge.textContent = t("digital.charVarsBadge", {
      count: Number(item.saved_count) || 0,
      target: targetVars,
    });
    guidedEls.charVarsBadge.classList.toggle(
      "is-complete",
      (Number(item.saved_count) || 0) >= targetVars
    );
    guidedEls.charPosition.textContent = t("digital.charPosition", {
      current: currentIndex + 1,
      total: queueItems.length,
    });

    guidedPad.drawGuides({
      alinhamento: item.alinhamento,
      baselineRatio: item.baseline_ratio,
    });
    updateGuidedProgress();
    updateGuidedButtons();
  }

  function setProfiles(profiles, activePath) {
    profilesList = Array.isArray(profiles) ? profiles : [];
    const prevVal = guidedEls.profileSelect.value || activePath;
    guidedEls.profileSelect.replaceChildren();

    let firstEditable = "";
    for (const p of profilesList) {
      const opt = document.createElement("option");
      opt.value = p.caminho;
      opt.dataset.readonly = p.readonly ? "true" : "false";
      opt.textContent = p.readonly
        ? `${p.nome} (${t("profiles.readonly")})`
        : p.nome;
      guidedEls.profileSelect.appendChild(opt);
      if (!p.readonly && !firstEditable) {
        firstEditable = p.caminho;
      }
    }

    const chosen = profilesList.find((p) => p.caminho === prevVal);
    if (chosen && !chosen.readonly) {
      guidedEls.profileSelect.value = chosen.caminho;
    } else if (firstEditable) {
      guidedEls.profileSelect.value = firstEditable;
    } else if (chosen) {
      guidedEls.profileSelect.value = chosen.caminho;
    } else if (profilesList[0]) {
      guidedEls.profileSelect.value = profilesList[0].caminho;
    }

    updateGuidedButtons();
  }

  async function reloadQueue({ jumpToIncomplete = false } = {}) {
    const reqId = ++queueRequestId;
    const prevIndex = currentIndex;
    const prevChar = currentGuidedItem()?.char || null;
    const charset = guidedEls.charsetSelect.value || "pt";
    const profile = guidedEls.profileSelect.value || null;
    try {
      const res = await api().list_digital_charset(charset, profile);
      if (reqId !== queueRequestId) return;
      if (!res?.ok) {
        showToast(formatBackendError(res, "common.error"), "error");
        return;
      }
      queueItems = Array.isArray(res.items) ? res.items : [];
      if (jumpToIncomplete) {
        const nextIncomplete = queueItems.findIndex(
          (item) => (Number(item.saved_count) || 0) < targetVars
        );
        currentIndex = nextIncomplete >= 0 ? nextIncomplete : 0;
      } else {
        currentIndex = Math.max(0, Math.min(queueItems.length - 1, currentIndex));
      }
      const nextChar = currentGuidedItem()?.char || null;
      if (currentIndex !== prevIndex || nextChar !== prevChar) {
        guidedPad.clear();
      }
      renderGuidedItem();
    } catch (err) {
      if (reqId !== queueRequestId) return;
      showToast(err?.message || t("common.error"), "error");
    }
  }

  async function setTargetProfile(profilePath) {
    if (!profilePath) return;
    guidedEls.profileSelect.value = profilePath;
    await reloadQueue({ jumpToIncomplete: true });
  }

  function navigateGuided(delta) {
    if (queueItems.length === 0) return;
    const next = Math.max(0, Math.min(queueItems.length - 1, currentIndex + delta));
    if (next === currentIndex) return;
    currentIndex = next;
    guidedPad.clear();
    renderGuidedItem();
  }

  async function saveGuidedGlyph() {
    if (isSavingGuided) return;
    const item = currentGuidedItem();
    if (!item) return;

    if (isSelectedProfileReadonly()) {
      showToast(t("digital.readonlyWarn"), "warning");
      return;
    }
    if (!guidedPad.hasInk()) {
      showToast(t("digital.emptyCanvasWarn"), "warning");
      return;
    }

    const profile = guidedEls.profileSelect.value;
    const dataUrl = guidedPad.exportPngDataUrl();
    isSavingGuided = true;
    updateGuidedButtons();

    try {
      const res = await api().save_digital_glyph(
        profile,
        item.char,
        dataUrl,
        item.baseline_ratio
      );
      if (!res?.ok) {
        showToast(formatBackendError(res, "common.error"), "error");
        return;
      }

      const savedCount = Number(res.glyph?.total_variacoes_char) || (Number(item.saved_count) || 0) + 1;
      item.saved_count = savedCount;
      guidedPad.clear();
      showToast(
        t("digital.savedToast", {
          label: item.label || item.char,
          count: savedCount,
        }),
        "success"
      );

      await onGlyphSaved?.(res.profile_dir || profile, item.char, {
        source: "guided",
      });

      const prevIndex = currentIndex;
      if (savedCount >= targetVars) {
        const afterIdx = queueItems.findIndex(
          (it, idx) => idx > currentIndex && (Number(it.saved_count) || 0) < targetVars
        );
        const anyIdx = queueItems.findIndex(
          (it) => (Number(it.saved_count) || 0) < targetVars
        );
        if (afterIdx >= 0) {
          currentIndex = afterIdx;
        } else if (anyIdx >= 0) {
          currentIndex = anyIdx;
        } else if (currentIndex < queueItems.length - 1) {
          currentIndex += 1;
          showToast(t("digital.completedToast"), "success");
        } else {
          showToast(t("digital.completedToast"), "success");
        }
      }
      if (currentIndex !== prevIndex) {
        guidedPad.clear();
      }
      renderGuidedItem();
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
    } finally {
      isSavingGuided = false;
      updateGuidedButtons();
    }
  }

  // Modal mode (single character from Minha Caligrafia)
  function updateModalButtons() {
    modalPad.setReadonly(modalState.readonly || isSavingModal);
    modalEls.undoBtn.disabled = !modalPad.canUndo() || isSavingModal;
    modalEls.redoBtn.disabled = !modalPad.canRedo() || isSavingModal;
    modalEls.clearBtn.disabled = !modalPad.hasInk() || isSavingModal;
    modalEls.saveBtn.disabled =
      modalState.readonly || !modalPad.hasInk() || isSavingModal;
    modalEls.saveBtn.textContent = isSavingModal
      ? t("digital.savingBtn")
      : t("digital.saveBtn");
  }

  function renderModalInfo() {
    modalEls.titleEl.textContent = t("digital.modalTitle", {
      label: modalState.label || modalState.char,
    });
    modalEls.targetChar.textContent = modalState.label || modalState.char;
    modalEls.targetUnicode.textContent = modalState.unicode || "";
    modalEls.targetHint.textContent = formatHintText(
      modalState.hintKey,
      modalState.mathName
    );
    modalEls.charVarsBadge.textContent = t("digital.charVarsOnly", {
      count: modalState.savedCount,
    });
    modalPad.drawGuides({
      alinhamento: modalState.alinhamento,
      baselineRatio: modalState.baselineRatio,
    });
    updateModalButtons();
  }

  function openForChar(input) {
    const opts =
      typeof input === "string"
        ? {
            char: input,
            profilePath: guidedEls.profileSelect?.value || "",
            readonly: isSelectedProfileReadonly(),
          }
        : input || {};
    const {
      profilePath = guidedEls.profileSelect?.value || "",
      char,
      label,
      unicode,
      savedCount = 0,
      mathName = "",
      readonly = false,
    } = opts;
    if (!char) return;
    if (readonly) {
      showToast(t("digital.readonlyWarn"), "warning");
      return;
    }
    const isCenter = CENTER_ALIGNED_CHARS.has(char);
    modalSavedAny = false;
    modalState = {
      open: true,
      profilePath,
      char,
      label: label || char,
      unicode:
        unicode ||
        `U+${char.codePointAt(0).toString(16).toUpperCase().padStart(4, "0")}`,
      alinhamento: isCenter ? "centro" : "base",
      baselineRatio: isCenter ? BASELINE_RATIO_CENTER : BASELINE_RATIO_BASE,
      savedCount: Number(savedCount) || 0,
      hintKey: getHintKeyForChar(char),
      mathName: mathName || MATH_FALLBACK_NAMES[char] || "",
      readonly: Boolean(readonly),
    };
    modalPad.clear();
    modalEls.backdrop.classList.remove("is-hidden");
    stopModalFocusTrap = trapModalFocus(modalEls.backdrop, {
      onEscape: () => {
        if (!isSavingModal) closeModal();
      },
    });
    modalPad.refreshDpr();
    renderModalInfo();
  }

  function closeModal() {
    const didSave = modalSavedAny;
    const savedProfile = modalState.profilePath;
    const savedChar = modalState.char;
    modalSavedAny = false;
    modalState.open = false;
    modalEls.backdrop.classList.add("is-hidden");
    stopModalFocusTrap?.();
    stopModalFocusTrap = null;
    modalPad.clear();
    if (didSave) {
      onModalClosed?.({ saved: true, profilePath: savedProfile, char: savedChar });
    }
  }

  async function saveModalGlyph() {
    if (isSavingModal || !modalState.open) return;
    if (modalState.readonly) {
      showToast(t("digital.readonlyWarn"), "warning");
      return;
    }
    if (!modalPad.hasInk()) {
      showToast(t("digital.emptyCanvasWarn"), "warning");
      return;
    }

    const dataUrl = modalPad.exportPngDataUrl();
    isSavingModal = true;
    updateModalButtons();

    try {
      const res = await api().save_digital_glyph(
        modalState.profilePath,
        modalState.char,
        dataUrl,
        modalState.baselineRatio
      );
      if (!res?.ok) {
        showToast(formatBackendError(res, "common.error"), "error");
        return;
      }

      modalState.savedCount =
        Number(res.glyph?.total_variacoes_char) || modalState.savedCount + 1;
      modalSavedAny = true;
      modalPad.clear();
      renderModalInfo();
      showToast(
        t("digital.savedToast", {
          label: modalState.label || modalState.char,
          count: modalState.savedCount,
        }),
        "success"
      );

      // Sync guided queue count if same char is present
      const match = queueItems.find((it) => it.char === modalState.char);
      if (match) {
        match.saved_count = modalState.savedCount;
        renderGuidedItem();
      }

      await onGlyphSaved?.(res.profile_dir || modalState.profilePath, modalState.char, {
        source: "modal",
      });
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
    } finally {
      isSavingModal = false;
      updateModalButtons();
    }
  }

  function refreshLabels() {
    guidedEls.varsSelect.querySelectorAll("option").forEach((opt) => {
      const n = Number.parseInt(opt.value, 10) || 1;
      opt.textContent = t("digital.varsOption", { count: n });
    });
    renderGuidedItem();
    if (modalState.open) {
      renderModalInfo();
    }
  }

  // Event wiring — Guided
  guidedEls.profileSelect.addEventListener("change", () => {
    reloadQueue({ jumpToIncomplete: true });
  });
  guidedEls.newProfileBtn.addEventListener("click", () => {
    onOpenNewProfile?.();
  });
  guidedEls.charsetSelect.addEventListener("change", () => {
    guidedPad.clear();
    reloadQueue({ jumpToIncomplete: true });
  });
  guidedEls.varsSelect.addEventListener("change", () => {
    const parsed = Number.parseInt(guidedEls.varsSelect.value, 10);
    targetVars = Number.isInteger(parsed) && parsed >= 1 ? Math.min(3, parsed) : 2;
    renderGuidedItem();
  });

  guidedEls.prevBtn.addEventListener("click", () => navigateGuided(-1));
  guidedEls.skipBtn.addEventListener("click", () => navigateGuided(1));
  guidedEls.nextBtn.addEventListener("click", () => navigateGuided(1));

  guidedEls.thicknessSlider.addEventListener("input", () => {
    const val = Number.parseFloat(guidedEls.thicknessSlider.value);
    guidedPad.setBaseWidth(val);
    guidedEls.thicknessValue.textContent = `${val} px`;
  });
  guidedEls.undoBtn.addEventListener("click", () => guidedPad.undo());
  guidedEls.redoBtn.addEventListener("click", () => guidedPad.redo());
  guidedEls.clearBtn.addEventListener("click", () => guidedPad.clear());
  guidedEls.saveBtn.addEventListener("click", () => saveGuidedGlyph());

  // Event wiring — Modal
  modalEls.thicknessSlider.addEventListener("input", () => {
    const val = Number.parseFloat(modalEls.thicknessSlider.value);
    modalPad.setBaseWidth(val);
    modalEls.thicknessValue.textContent = `${val} px`;
  });
  modalEls.undoBtn.addEventListener("click", () => modalPad.undo());
  modalEls.redoBtn.addEventListener("click", () => modalPad.redo());
  modalEls.clearBtn.addEventListener("click", () => modalPad.clear());
  modalEls.saveBtn.addEventListener("click", () => saveModalGlyph());
  modalEls.closeBtn.addEventListener("click", closeModal);
  modalEls.backdrop.addEventListener("click", (e) => {
    if (e.target === modalEls.backdrop) {
      closeModal();
    }
  });

  // Keyboard shortcuts
  window.addEventListener("keydown", (e) => {
    if (isOtherModalOpen?.()) return;

    const mod = e.ctrlKey || e.metaKey;
    const keyLow = String(e.key || "").toLowerCase();

    if (modalState.open) {
      if (mod && !e.altKey && (e.code === "KeyZ" || keyLow === "z")) {
        e.preventDefault();
        if (e.shiftKey) {
          modalPad.redo();
        } else {
          modalPad.undo();
        }
        return;
      }
      if (mod && !e.altKey && !e.shiftKey && (e.code === "KeyY" || keyLow === "y")) {
        e.preventDefault();
        modalPad.redo();
        return;
      }
      if (e.key === "Enter" && !mod && !e.altKey && !isEditableTarget(e.target)) {
        e.preventDefault();
        saveModalGlyph();
      }
      return;
    }

    if (!isSheetsViewActive?.()) return;
    if (isEditableTarget(e.target)) return;

    if (mod && !e.altKey && (e.code === "KeyZ" || keyLow === "z")) {
      e.preventDefault();
      if (e.shiftKey) {
        guidedPad.redo();
      } else {
        guidedPad.undo();
      }
      return;
    }
    if (mod && !e.altKey && !e.shiftKey && (e.code === "KeyY" || keyLow === "y")) {
      e.preventDefault();
      guidedPad.redo();
      return;
    }
    if (e.key === "Escape") {
      if (guidedPad.hasInk()) {
        e.preventDefault();
        guidedPad.clear();
      }
      return;
    }
    if (e.key === "Enter" && !mod && !e.altKey) {
      e.preventDefault();
      saveGuidedGlyph();
    }
  });

  window.addEventListener("resize", () => {
    guidedPad.refreshDpr();
    if (modalState.open) {
      modalPad.refreshDpr();
    }
  });

  guidedPad.setBaseWidth(Number.parseFloat(guidedEls.thicknessSlider.value) || DEFAULT_STROKE_WIDTH);
  modalPad.setBaseWidth(Number.parseFloat(modalEls.thicknessSlider.value) || DEFAULT_STROKE_WIDTH);
  refreshLabels();

  return {
    setProfiles,
    refreshLabels,
    reloadQueue,
    setTargetProfile,
    openForChar,
    isModalOpen: () => modalState.open,
  };
}
