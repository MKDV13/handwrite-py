import { t } from "./i18n.js";

const DEFAULT_COLOR = "#141414";
const MAX_HISTORY = 120;

export function normalizeHex(raw) {
  const s = String(raw || "").trim();
  const shortMatch = /^#?([0-9a-fA-F]{3})$/.exec(s);
  if (shortMatch) {
    const [r, g, b] = shortMatch[1].split("");
    return `#${r}${r}${g}${g}${b}${b}`.toUpperCase();
  }
  const fullMatch = /^#?([0-9a-fA-F]{6})$/.exec(s);
  if (fullMatch) {
    return `#${fullMatch[1].toUpperCase()}`;
  }
  return null;
}

function mergeSegments(segments, fallbackColor = DEFAULT_COLOR) {
  const out = [];
  for (const item of segments) {
    const text = String(item[0] ?? "");
    const color = normalizeHex(item[1]) || fallbackColor;
    if (!text) continue;
    if (out.length > 0 && out[out.length - 1][1] === color) {
      out[out.length - 1][0] += text;
    } else {
      out.push([text, color]);
    }
  }
  return out;
}

function splitSegmentsAtRange(segments, start, end, color, fallbackColor) {
  const merged = mergeSegments(segments, fallbackColor);
  if (start >= end) return merged;

  const result = [];
  let cursor = 0;

  for (const [text, segColor] of merged) {
    const segStart = cursor;
    const segEnd = cursor + text.length;
    cursor = segEnd;

    if (segEnd <= start || segStart >= end) {
      result.push([text, segColor]);
      continue;
    }

    const relStart = Math.max(0, start - segStart);
    const relEnd = Math.min(text.length, end - segStart);
    if (relStart > 0) {
      result.push([text.slice(0, relStart), segColor]);
    }
    if (relEnd > relStart) {
      result.push([text.slice(relStart, relEnd), color]);
    }
    if (relEnd < text.length) {
      result.push([text.slice(relEnd), segColor]);
    }
  }

  return mergeSegments(result, fallbackColor);
}

function cloneSegments(segments) {
  return segments.map(([text, color]) => [text, color]);
}

function nodeTextLength(node) {
  if (node.nodeType === Node.TEXT_NODE) {
    return node.nodeValue.length;
  }
  if (node.nodeType === Node.ELEMENT_NODE) {
    if (node.tagName === "BR") {
      return node.hasAttribute("data-sentinel") ? 0 : 1;
    }
    let total = 0;
    for (const child of node.childNodes) {
      total += nodeTextLength(child);
    }
    return total;
  }
  return 0;
}

function getOffsetWithin(root, targetNode, targetOffset) {
  let offset = 0;
  let found = false;

  function walk(node) {
    if (found) return;
    if (node === targetNode) {
      if (node.nodeType === Node.TEXT_NODE) {
        offset += targetOffset;
      } else {
        const limit = Math.min(targetOffset, node.childNodes.length);
        for (let i = 0; i < limit; i++) {
          offset += nodeTextLength(node.childNodes[i]);
        }
      }
      found = true;
      return;
    }

    if (node.nodeType === Node.TEXT_NODE) {
      offset += node.nodeValue.length;
      return;
    }

    if (node.nodeType === Node.ELEMENT_NODE) {
      if (node.tagName === "BR") {
        if (!node.hasAttribute("data-sentinel")) {
          offset += 1;
        }
        return;
      }
      for (const child of node.childNodes) {
        walk(child);
        if (found) return;
      }
    }
  }

  walk(root);
  return offset;
}

function findDomPosition(root, charOffset) {
  let remaining = Math.max(0, charOffset);

  function walk(node) {
    if (node.nodeType === Node.TEXT_NODE) {
      const len = node.nodeValue.length;
      if (remaining <= len) {
        return { node, offset: remaining };
      }
      remaining -= len;
      return null;
    }

    if (node.nodeType === Node.ELEMENT_NODE) {
      if (node.tagName === "BR") {
        if (!node.hasAttribute("data-sentinel")) {
          if (remaining === 0) {
            const parent = node.parentNode;
            const idx = Array.prototype.indexOf.call(parent.childNodes, node);
            return { node: parent, offset: idx };
          }
          remaining -= 1;
          if (remaining === 0) {
            const parent = node.parentNode;
            const idx = Array.prototype.indexOf.call(parent.childNodes, node);
            return { node: parent, offset: idx + 1 };
          }
        }
        return null;
      }
      for (const child of node.childNodes) {
        const found = walk(child);
        if (found) return found;
      }
    }
    return null;
  }

  const pos = walk(root);
  if (pos) return pos;
  return { node: root, offset: root.childNodes.length };
}

export function createEditor({
  surfaceEl,
  colorButtons,
  hexInput,
  hexSwatch,
  applyColorBtn,
  clearColorsBtn,
  highlightButtons = [],
  formatWrapButtons = [],
  latexButtons,
  latexSnippetSelect = null,
  cleanAiBtn,
  statsEl,
  onCleanAi,
  onInvalidHex,
  onChange,
  isActive = () => true,
}) {
  let defaultColor = DEFAULT_COLOR;
  let activeTypingColor = DEFAULT_COLOR;
  let lastSelection = { start: 0, end: 0 };
  let isComposing = false;
  let compositionState = null;
  let inputDebounceTimer = null;

  const undoStack = [];
  const redoStack = [];

  function readSelection() {
    const sel = window.getSelection();
    if (!sel || sel.rangeCount === 0) return null;
    const range = sel.getRangeAt(0);
    if (!surfaceEl.contains(range.startContainer) || !surfaceEl.contains(range.endContainer)) {
      return null;
    }
    const start = getOffsetWithin(surfaceEl, range.startContainer, range.startOffset);
    const end = getOffsetWithin(surfaceEl, range.endContainer, range.endOffset);
    const ordered = start <= end ? { start, end } : { start: end, end: start };
    lastSelection = ordered;
    return ordered;
  }

  function restoreSelection(start, end = start) {
    const totalLen = getPlainText().length;
    const clampedStart = Math.max(0, Math.min(start, totalLen));
    const clampedEnd = Math.max(clampedStart, Math.min(end, totalLen));
    const startPos = findDomPosition(surfaceEl, clampedStart);
    const endPos = findDomPosition(surfaceEl, clampedEnd);

    const sel = window.getSelection();
    if (!sel) return;
    const range = document.createRange();
    range.setStart(startPos.node, startPos.offset);
    range.setEnd(endPos.node, endPos.offset);
    sel.removeAllRanges();
    sel.addRange(range);
    lastSelection = { start: clampedStart, end: clampedEnd };
  }

  function extractSegmentsFromDom() {
    const raw = [];

    function walk(node, inheritedColor) {
      if (node.nodeType === Node.TEXT_NODE) {
        const value = node.nodeValue.replace(/\r\n?/g, "\n");
        if (value) {
          raw.push([value, inheritedColor]);
        }
        return;
      }
      if (node.nodeType !== Node.ELEMENT_NODE) return;

      if (node.tagName === "BR") {
        if (!node.hasAttribute("data-sentinel")) {
          raw.push(["\n", inheritedColor]);
        }
        return;
      }

      const explicitColor = normalizeHex(node.dataset?.color);
      const nextColor = explicitColor || inheritedColor;
      const isBlock = node !== surfaceEl && (node.tagName === "DIV" || node.tagName === "P");
      if (isBlock && raw.length > 0 && !raw[raw.length - 1][0].endsWith("\n")) {
        raw.push(["\n", nextColor]);
      }

      for (const child of node.childNodes) {
        walk(child, nextColor);
      }

      if (isBlock && raw.length > 0 && !raw[raw.length - 1][0].endsWith("\n")) {
        raw.push(["\n", nextColor]);
      }
    }

    walk(surfaceEl, defaultColor);
    return mergeSegments(raw, defaultColor);
  }

  function renderSegmentsToDom(segments) {
    const merged = mergeSegments(segments, defaultColor);
    const frag = document.createDocumentFragment();
    let fullText = "";

    for (const [text, color] of merged) {
      fullText += text;
      const span = document.createElement("span");
      span.dataset.color = color;
      if (color === DEFAULT_COLOR) {
        span.dataset.defaultInk = "true";
      }
      span.style.color = color;

      const parts = text.split("\n");
      parts.forEach((part, idx) => {
        if (part) {
          span.appendChild(document.createTextNode(part));
        }
        if (idx < parts.length - 1) {
          span.appendChild(document.createElement("br"));
        }
      });

      frag.appendChild(span);
    }

    if (fullText.endsWith("\n")) {
      const sentinel = document.createElement("br");
      sentinel.setAttribute("data-sentinel", "true");
      frag.appendChild(sentinel);
    }

    surfaceEl.replaceChildren(frag);
    updateStats(fullText);
  }

  function updateStats(text = getPlainText()) {
    if (statsEl) {
      statsEl.textContent = t("write.charsCount", { count: text.length });
    }
  }

  function getPlainText() {
    return extractSegmentsFromDom()
      .map(([txt]) => txt)
      .join("");
  }

  function getSegments() {
    return extractSegmentsFromDom();
  }

  function getDefaultColor() {
    return defaultColor;
  }

  function syncColorUi(color) {
    const norm = normalizeHex(color) || DEFAULT_COLOR;
    if (hexInput) hexInput.value = norm;
    if (hexSwatch) hexSwatch.style.background = norm;
    colorButtons.forEach((btn) => {
      const btnColor = normalizeHex(btn.dataset.color);
      btn.classList.toggle("is-active", btnColor === norm);
    });
  }

  function snapshot() {
    const sel = readSelection() || lastSelection;
    return {
      segments: cloneSegments(extractSegmentsFromDom()),
      selStart: sel.start,
      selEnd: sel.end,
      defaultColor,
      activeTypingColor,
    };
  }

  function pushUndo(snap = snapshot()) {
    const prev = undoStack[undoStack.length - 1];
    if (
      prev &&
      prev.defaultColor === snap.defaultColor &&
      prev.activeTypingColor === snap.activeTypingColor &&
      JSON.stringify(prev.segments) === JSON.stringify(snap.segments)
    ) {
      return;
    }
    undoStack.push(snap);
    if (undoStack.length > MAX_HISTORY) {
      undoStack.shift();
    }
    redoStack.length = 0;
  }

  function applySnapshot(snap) {
    defaultColor = snap.defaultColor || DEFAULT_COLOR;
    activeTypingColor = snap.activeTypingColor || defaultColor;
    syncColorUi(activeTypingColor);
    renderSegmentsToDom(snap.segments);
    surfaceEl.focus();
    restoreSelection(snap.selStart, snap.selEnd);
    onChange?.();
  }

  function undo() {
    clearTimeout(inputDebounceTimer);
    inputDebounceTimer = null;
    pushUndo();
    if (undoStack.length <= 1) return;
    const current = undoStack.pop();
    redoStack.push(current);
    const previous = undoStack[undoStack.length - 1];
    applySnapshot(previous);
  }

  function redo() {
    clearTimeout(inputDebounceTimer);
    inputDebounceTimer = null;
    pushUndo();
    if (redoStack.length === 0) return;
    const next = redoStack.pop();
    undoStack.push(next);
    applySnapshot(next);
  }

  function replaceRangeWithText(start, end, replacementText, color = activeTypingColor) {
    const currentSegs = extractSegmentsFromDom();
    const before = [];
    const after = [];
    let cursor = 0;

    for (const [segText, segColor] of currentSegs) {
      const segStart = cursor;
      const segEnd = cursor + segText.length;
      cursor = segEnd;

      if (segEnd <= start) {
        before.push([segText, segColor]);
      } else if (segStart >= end) {
        after.push([segText, segColor]);
      } else {
        if (segStart < start) {
          before.push([segText.slice(0, start - segStart), segColor]);
        }
        if (segEnd > end) {
          after.push([segText.slice(end - segStart), segColor]);
        }
      }
    }

    const nextSegs = mergeSegments(
      [...before, [replacementText, color], ...after],
      defaultColor
    );
    renderSegmentsToDom(nextSegs);
    const newCaret = start + replacementText.length;
    surfaceEl.focus();
    restoreSelection(newCaret, newCaret);
    pushUndo({
      segments: cloneSegments(nextSegs),
      selStart: newCaret,
      selEnd: newCaret,
      defaultColor,
      activeTypingColor,
    });
    onChange?.();
  }

  function getCaretColorAtSelection() {
    const sel = window.getSelection();
    if (!sel || sel.rangeCount === 0 || !sel.isCollapsed) return null;
    let node = sel.getRangeAt(0).startContainer;
    if (!surfaceEl.contains(node)) return null;
    while (node && node !== surfaceEl) {
      if (node.nodeType === Node.ELEMENT_NODE) {
        const explicit = normalizeHex(node.dataset?.color);
        if (explicit) return explicit;
      }
      node = node.parentNode;
    }
    return null;
  }

  function applyColor(rawColor) {
    const color = normalizeHex(rawColor);
    if (!color) {
      onInvalidHex?.();
      return;
    }

    syncColorUi(color);
    activeTypingColor = color;
    const sel = readSelection() || lastSelection;

    if (sel && sel.end > sel.start) {
      const updated = splitSegmentsAtRange(
        extractSegmentsFromDom(),
        sel.start,
        sel.end,
        color,
        defaultColor
      );
      renderSegmentsToDom(updated);
      surfaceEl.focus();
      restoreSelection(sel.start, sel.end);
      pushUndo({
        segments: cloneSegments(updated),
        selStart: sel.start,
        selEnd: sel.end,
        defaultColor,
        activeTypingColor,
      });
      onChange?.();
    } else {
      surfaceEl.focus();
      if (sel) restoreSelection(sel.start, sel.end);
    }
  }

  function clearColors() {
    const plain = getPlainText();
    defaultColor = DEFAULT_COLOR;
    activeTypingColor = DEFAULT_COLOR;
    syncColorUi(DEFAULT_COLOR);
    const sel = readSelection() || lastSelection;
    const nextSegs = plain ? [[plain, DEFAULT_COLOR]] : [];
    renderSegmentsToDom(nextSegs);
    surfaceEl.focus();
    restoreSelection(sel.start, sel.end);
    pushUndo({
      segments: cloneSegments(nextSegs),
      selStart: sel.start,
      selEnd: sel.end,
      defaultColor: DEFAULT_COLOR,
      activeTypingColor: DEFAULT_COLOR,
    });
    onChange?.();
  }

  function insertLatex(kind) {
    const sel = readSelection() || lastSelection;
    const plain = getPlainText();
    const selected = plain.slice(sel.start, sel.end);

    let snippet = "";
    let caretOffset = 0;

    if (kind === "frac") {
      if (selected) {
        snippet = `\\frac{${selected}}{b}`;
        caretOffset = snippet.length;
      } else {
        snippet = "\\frac{a}{b}";
        caretOffset = snippet.length;
      }
    } else if (kind === "int") {
      snippet = "\\int_{a}^{b} f(x)\\,dx";
      caretOffset = snippet.length;
    } else if (kind === "sqrt") {
      snippet = selected ? `\\sqrt{${selected}}` : "\\sqrt{x}";
      caretOffset = snippet.length;
    } else if (kind === "vec") {
      snippet = selected ? `\\vec{${selected}}` : "\\vec{v}";
      caretOffset = snippet.length;
    } else if (kind === "block") {
      if (selected) {
        snippet = `$$\n${selected}\n$$`;
        caretOffset = snippet.length;
      } else {
        snippet = "$$\n\n$$";
        caretOffset = 3;
      }
    } else if (kind === "matrix") {
      const beforeChar = sel.start > 0 ? plain[sel.start - 1] : "";
      const afterChar = sel.end < plain.length ? plain[sel.end] : "";
      const prefix = beforeChar && beforeChar !== "\n" ? "\n" : "";
      const suffix = afterChar && afterChar !== "\n" ? "\n" : "";
      snippet = `${prefix}$$\n\\begin{pmatrix}\na & b \\\\\nc & d\n\\end{pmatrix}\n$$${suffix}`;
      caretOffset = snippet.length;
    } else if (kind === "cases") {
      const beforeChar = sel.start > 0 ? plain[sel.start - 1] : "";
      const afterChar = sel.end < plain.length ? plain[sel.end] : "";
      const prefix = beforeChar && beforeChar !== "\n" ? "\n" : "";
      const suffix = afterChar && afterChar !== "\n" ? "\n" : "";
      const condWord = t("write.latexCasesIf");
      snippet = `${prefix}$$\nf(x) = \\begin{cases}\nx, & \\text{${condWord} } x \\ge 0 \\\\\n-x, & \\text{${condWord} } x < 0\n\\end{cases}\n$$${suffix}`;
      caretOffset = snippet.length;
    } else if (kind === "aligned") {
      const beforeChar = sel.start > 0 ? plain[sel.start - 1] : "";
      const afterChar = sel.end < plain.length ? plain[sel.end] : "";
      const prefix = beforeChar && beforeChar !== "\n" ? "\n" : "";
      const suffix = afterChar && afterChar !== "\n" ? "\n" : "";
      snippet = `${prefix}$$\n\\begin{aligned}\na + b &= c \\\\\nx &= c - b\n\\end{aligned}\n$$${suffix}`;
      caretOffset = snippet.length;
    } else if (kind === "boxed") {
      snippet = selected ? `\\boxed{${selected}}` : "\\boxed{x}";
      caretOffset = snippet.length;
    }

    if (!snippet) return;
    replaceRangeWithText(sel.start, sel.end, snippet, activeTypingColor);
    if (kind === "block" && !selected) {
      restoreSelection(sel.start + caretOffset, sel.start + caretOffset);
    }
  }

  function wrapSelection(openTag, closeTag) {
    const sel = readSelection() || lastSelection;
    const plain = getPlainText();
    const selected = plain.slice(sel.start, sel.end);
    const snippet = `${openTag}${selected}${closeTag}`;
    replaceRangeWithText(sel.start, sel.end, snippet, activeTypingColor);
    if (!selected) {
      const innerPos = sel.start + openTag.length;
      restoreSelection(innerPos, innerPos);
    } else {
      restoreSelection(sel.start, sel.start + snippet.length);
    }
  }

  function insertBlockSnippet(snippet) {
    const clean = String(snippet ?? "").trim();
    if (!clean) return;
    const sel = readSelection() || lastSelection;
    const plain = getPlainText();
    const beforeChar = sel.start > 0 ? plain[sel.start - 1] : "";
    const afterChar = sel.end < plain.length ? plain[sel.end] : "";
    const prefix = beforeChar && beforeChar !== "\n" ? "\n" : "";
    const suffix = afterChar && afterChar !== "\n" ? "\n" : "";
    const payload = `${prefix}${clean}${suffix}`;
    replaceRangeWithText(sel.start, sel.end, payload, activeTypingColor);
  }

  function setState({ segments = [], defaultColor: nextDefault = DEFAULT_COLOR } = {}) {
    defaultColor = normalizeHex(nextDefault) || DEFAULT_COLOR;
    activeTypingColor = defaultColor;
    syncColorUi(defaultColor);
    const normalized = mergeSegments(segments, defaultColor);
    renderSegmentsToDom(normalized);
    undoStack.length = 0;
    redoStack.length = 0;
    const endPos = getPlainText().length;
    lastSelection = { start: endPos, end: endPos };
    undoStack.push({
      segments: cloneSegments(normalized),
      selStart: endPos,
      selEnd: endPos,
      defaultColor,
      activeTypingColor,
    });
  }

  function replacePlainText(text) {
    const clean = String(text ?? "").replace(/\r\n?/g, "\n");
    const nextSegs = clean ? [[clean, defaultColor]] : [];
    renderSegmentsToDom(nextSegs);
    const endPos = clean.length;
    surfaceEl.focus();
    restoreSelection(endPos, endPos);
    pushUndo({
      segments: cloneSegments(nextSegs),
      selStart: endPos,
      selEnd: endPos,
      defaultColor,
      activeTypingColor,
    });
    onChange?.();
  }

  // Event bindings
  surfaceEl.addEventListener("beforeinput", (e) => {
    if (isComposing || e.isComposing) return;
    if (e.inputType === "insertText" && typeof e.data === "string" && e.data.length > 0) {
      if (getCaretColorAtSelection() !== activeTypingColor) {
        e.preventDefault();
        const sel = readSelection() || lastSelection;
        replaceRangeWithText(sel.start, sel.end, e.data, activeTypingColor);
      }
    }
  });

  surfaceEl.addEventListener("compositionstart", () => {
    isComposing = true;
    const sel = readSelection() || lastSelection;
    compositionState = {
      start: sel.start,
      end: sel.end,
      caretColor: getCaretColorAtSelection(),
    };
  });

  surfaceEl.addEventListener("compositionend", (e) => {
    isComposing = false;
    const comp = compositionState;
    compositionState = null;
    const inserted = typeof e.data === "string" ? e.data : "";
    if (comp && inserted && comp.caretColor !== activeTypingColor) {
      const updated = splitSegmentsAtRange(
        extractSegmentsFromDom(),
        comp.start,
        comp.start + inserted.length,
        activeTypingColor,
        defaultColor
      );
      renderSegmentsToDom(updated);
      restoreSelection(comp.start + inserted.length, comp.start + inserted.length);
    }
    updateStats();
    pushUndo();
    onChange?.();
  });

  surfaceEl.addEventListener("input", () => {
    if (isComposing) return;
    readSelection();
    updateStats();
    clearTimeout(inputDebounceTimer);
    inputDebounceTimer = setTimeout(() => {
      pushUndo();
    }, 220);
    onChange?.();
  });

  surfaceEl.addEventListener("mouseup", () => readSelection());
  surfaceEl.addEventListener("keyup", () => readSelection());

  surfaceEl.addEventListener("paste", (e) => {
    e.preventDefault();
    const text = (e.clipboardData?.getData("text/plain") || "").replace(/\r\n?/g, "\n");
    if (!text) return;
    const sel = readSelection() || lastSelection;
    replaceRangeWithText(sel.start, sel.end, text, activeTypingColor);
  });

  surfaceEl.addEventListener("keydown", (e) => {
    if (e.isComposing) return;

    const mod = e.ctrlKey || e.metaKey;
    if (mod && !e.altKey) {
      const key = e.key.toLowerCase();
      const isZ = e.code === "KeyZ" || key === "z";
      const isY = e.code === "KeyY" || key === "y";
      if (isZ && !e.shiftKey) {
        e.preventDefault();
        undo();
        return;
      }
      if (isY || (isZ && e.shiftKey)) {
        e.preventDefault();
        redo();
        return;
      }
    }

    if (e.key === "Tab") {
      e.preventDefault();
      const sel = readSelection() || lastSelection;
      replaceRangeWithText(sel.start, sel.end, "\t", activeTypingColor);
      return;
    }

    if (e.key === "Enter") {
      e.preventDefault();
      const sel = readSelection() || lastSelection;
      replaceRangeWithText(sel.start, sel.end, "\n", activeTypingColor);
    }
  });

  colorButtons.forEach((btn) => {
    btn.addEventListener("click", () => {
      if (!isActive()) return;
      applyColor(btn.dataset.color);
    });
  });

  hexInput?.addEventListener("input", () => {
    const valid = normalizeHex(hexInput.value);
    if (valid && hexSwatch) {
      hexSwatch.style.background = valid;
    }
  });

  hexInput?.addEventListener("keydown", (e) => {
    if (!isActive()) return;
    if (e.key === "Enter") {
      e.preventDefault();
      applyColor(hexInput.value);
    }
  });

  applyColorBtn?.addEventListener("click", () => {
    if (!isActive()) return;
    applyColor(hexInput?.value || defaultColor);
  });

  clearColorsBtn?.addEventListener("click", () => {
    if (!isActive()) return;
    clearColors();
  });

  latexButtons.forEach((btn) => {
    btn.addEventListener("click", () => {
      if (!isActive()) return;
      insertLatex(btn.dataset.latex);
    });
  });

  latexSnippetSelect?.addEventListener("change", () => {
    if (!isActive()) return;
    const kind = String(latexSnippetSelect.value || "").trim();
    latexSnippetSelect.value = "";
    if (kind) {
      insertLatex(kind);
    }
  });

  highlightButtons.forEach((btn) => {
    btn.addEventListener("click", () => {
      if (!isActive()) return;
      const hlColor = String(btn.dataset.hl || "amarelo").trim().toLowerCase();
      const openTag = hlColor === "amarelo" ? "[hl]" : `[hl=${hlColor}]`;
      wrapSelection(openTag, "[/hl]");
    });
  });

  formatWrapButtons.forEach((btn) => {
    btn.addEventListener("click", () => {
      if (!isActive()) return;
      const tag = String(btn.dataset.wrap || "").trim().toLowerCase();
      if (tag === "u" || tag === "s") {
        wrapSelection(`[${tag}]`, `[/${tag}]`);
      }
    });
  });

  cleanAiBtn?.addEventListener("click", () => {
    if (!isActive()) return;
    onCleanAi?.(getPlainText());
  });

  // Initialize empty snapshot
  setState({ segments: [], defaultColor: DEFAULT_COLOR });

  return {
    getSegments,
    getPlainText,
    getDefaultColor,
    syncColorUi,
    setState,
    replacePlainText,
    wrapSelection,
    insertBlockSnippet,
    refreshLabels: () => updateStats(),
    focus: () => surfaceEl.focus(),
  };
}
