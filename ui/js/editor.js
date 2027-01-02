import { t } from "./i18n.js";

const DEFAULT_COLOR = "#141414";
const MAX_HISTORY = 120;
const DARK_DISPLAY_INKS = new Map([
  ["#1D4ED8", "blue"],
  ["#1A3A8A", "blue"],
  ["#B91C1C", "red"],
  ["#991B1B", "red"],
]);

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

const NAMED_CSS_COLORS = {
  black: "#000000",
  white: "#FFFFFF",
  red: "#FF0000",
  crimson: "#DC143C",
  firebrick: "#B22222",
  darkred: "#8B0000",
  blue: "#0000FF",
  royalblue: "#4169E1",
  navy: "#000080",
  darkblue: "#00008B",
  mediumblue: "#0000CD",
  dodgerblue: "#1E90FF",
  green: "#008000",
  darkgreen: "#006400",
  forestgreen: "#228B22",
  limegreen: "#32CD32",
  lime: "#00FF00",
  lightgreen: "#90EE90",
  yellow: "#FFFF00",
  gold: "#FFD700",
  lightyellow: "#FFFFE0",
  orange: "#FFA500",
  darkorange: "#FF8C00",
  purple: "#800080",
  rebeccapurple: "#663399",
  violet: "#EE82EE",
  magenta: "#FF00FF",
  fuchsia: "#FF00FF",
  pink: "#FFC0CB",
  hotpink: "#FF69B4",
  cyan: "#00FFFF",
  aqua: "#00FFFF",
  teal: "#008080",
  brown: "#A52A2A",
  gray: "#808080",
  grey: "#808080",
  silver: "#C0C0C0",
  transparent: null,
};

const IGNORED_PASTE_TAGS = new Set([
  "SCRIPT",
  "STYLE",
  "NOSCRIPT",
  "META",
  "LINK",
  "TITLE",
  "HEAD",
  "TEMPLATE",
  "SVG",
  "IFRAME",
  "OBJECT",
  "EMBED",
]);

function hexToRgbTuple(hex) {
  const norm = normalizeHex(hex);
  if (!norm) return null;
  return [
    Number.parseInt(norm.slice(1, 3), 16),
    Number.parseInt(norm.slice(3, 5), 16),
    Number.parseInt(norm.slice(5, 7), 16),
  ];
}

function rgbTupleToHex(r, g, b) {
  const clamp = (v) => Math.max(0, Math.min(255, Math.round(v)));
  const toHex = (v) => clamp(v).toString(16).padStart(2, "0").toUpperCase();
  return `#${toHex(r)}${toHex(g)}${toHex(b)}`;
}

function parseCssColorToRgb(raw) {
  const s = String(raw || "").trim().toLowerCase();
  if (!s || s === "transparent" || s === "inherit" || s === "initial" || s === "unset" || s === "currentcolor") {
    return null;
  }
  if (Object.prototype.hasOwnProperty.call(NAMED_CSS_COLORS, s)) {
    const mapped = NAMED_CSS_COLORS[s];
    return mapped ? hexToRgbTuple(mapped) : null;
  }
  const hex = normalizeHex(s);
  if (hex) return hexToRgbTuple(hex);
  const rgbMatch = /^rgba?\(\s*([\d.]+)\s*[,\s]\s*([\d.]+)\s*[,\s]\s*([\d.]+)(?:\s*[,/]\s*([\d.]+%?))?\s*\)$/.exec(s);
  if (rgbMatch) {
    if (rgbMatch[4] !== undefined) {
      const alphaRaw = rgbMatch[4];
      const alpha = alphaRaw.endsWith("%")
        ? Number.parseFloat(alphaRaw) / 100
        : Number.parseFloat(alphaRaw);
      if (!Number.isFinite(alpha) || alpha < 0.08) return null;
    }
    return [
      Number.parseFloat(rgbMatch[1]),
      Number.parseFloat(rgbMatch[2]),
      Number.parseFloat(rgbMatch[3]),
    ].map((v) => Math.max(0, Math.min(255, Math.round(v))));
  }
  return null;
}

function extractInlineStyleValue(styleAttr, propName) {
  const raw = String(styleAttr || "");
  if (!raw) return "";
  const escaped = propName.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const re = new RegExp(`(?:^|;)\\s*${escaped}\\s*:\\s*([^;]+)`, "i");
  const match = re.exec(raw);
  return match ? match[1].trim() : "";
}

function isChromaticInkRgb(rgb) {
  if (!rgb) return false;
  const [r, g, b] = rgb;
  const hi = Math.max(r, g, b);
  const lo = Math.min(r, g, b);
  // Ignore black, near-black, dark grays, white, near-white and light grays
  if (hi <= 60 && hi - lo <= 18) return false;
  if (r <= 45 && g <= 45 && b <= 45) return false;
  if (r >= 220 && g >= 220 && b >= 220) return false;
  if (hi - lo <= 20) return false;
  return true;
}

function mapHighlightRgbToTag(rgb) {
  if (!rgb) return null;
  const [r, g, b] = rgb;
  const hi = Math.max(r, g, b);
  const lo = Math.min(r, g, b);
  const spread = hi - lo;
  // Ignore transparent/white, very dark backgrounds (dark-mode paste), and neutral grays (code blocks)
  if (r >= 242 && g >= 242 && b >= 242) return null;
  if (hi <= 90) return null;
  if (spread < 28) return null;

  // Approximate nearest highlighter color by hue/channel dominance
  if (r >= 200 && g >= 180 && b <= 155) {
    return "[hl]"; // yellow
  }
  if (r >= 200 && g >= 115 && g < 180 && b <= 125) {
    return "[hl=laranja]";
  }
  if (g >= r + 15 && g >= b - 10) {
    return "[hl=verde]";
  }
  if (b >= r + 15 && b >= g - 10) {
    return "[hl=azul]";
  }
  if (r >= 170 && b >= 145 && g <= 165) {
    return b > r ? "[hl=roxo]" : "[hl=rosa]";
  }
  if (r >= 180 && g <= 175 && b <= 180) {
    return "[hl=rosa]";
  }
  return "[hl]";
}

function wrapStyledRunText(text, { hlOpen, underline, strike }) {
  if (!text || (!hlOpen && !underline && !strike)) return text;
  let openTags = "";
  let closeTags = "";
  if (hlOpen) {
    openTags += hlOpen;
    closeTags = `[/hl]${closeTags}`;
  }
  if (underline) {
    openTags += "[u]";
    closeTags = `[/u]${closeTags}`;
  }
  if (strike) {
    openTags += "[s]";
    closeTags = `[/s]${closeTags}`;
  }
  return text
    .split("\n")
    .map((part) => (part.trim() ? `${openTags}${part}${closeTags}` : part))
    .join("\n");
}

function parseHtmlToSegments(html, fallbackColor = DEFAULT_COLOR) {
  if (!html || typeof DOMParser === "undefined") return [];
  const parser = new DOMParser();
  const doc = parser.parseFromString(String(html), "text/html");
  const body = doc.body;
  if (!body) return [];

  const tokens = [];
  const listStack = [];

  function pushText(rawText, style) {
    const clean = String(rawText || "")
      .normalize("NFC")
      .replace(/\r\n?/g, "\n")
      .replace(/\u00a0/g, " ")
      .replace(/[\u200b\u200c\u200d\ufeff]/g, "");
    if (!clean) return;
    tokens.push({
      text: clean,
      color: style.color || fallbackColor,
      hlOpen: style.hlOpen || null,
      underline: Boolean(style.underline),
      strike: Boolean(style.strike),
    });
  }

  function lastEndedWithNewlines(count = 1) {
    let seen = 0;
    for (let i = tokens.length - 1; i >= 0 && seen < count; i--) {
      const txt = tokens[i].text;
      for (let j = txt.length - 1; j >= 0 && seen < count; j--) {
        if (txt[j] === "\n") seen += 1;
        else return false;
      }
    }
    return seen >= count;
  }

  function ensureBreak(count = 1, style = { color: fallbackColor }) {
    if (tokens.length === 0) return;
    if (count >= 2) {
      if (!lastEndedWithNewlines(2)) {
        pushText(lastEndedWithNewlines(1) ? "\n" : "\n\n", {
          color: style.color || fallbackColor,
          hlOpen: null,
          underline: false,
          strike: false,
        });
      }
    } else if (!lastEndedWithNewlines(1)) {
      pushText("\n", {
        color: style.color || fallbackColor,
        hlOpen: null,
        underline: false,
        strike: false,
      });
    }
  }

  function walk(node, inherited) {
    if (node.nodeType === Node.TEXT_NODE) {
      pushText(node.nodeValue || "", inherited);
      return;
    }
    if (node.nodeType !== Node.ELEMENT_NODE) return;
    const tag = node.tagName.toUpperCase();
    if (IGNORED_PASTE_TAGS.has(tag)) return;

    if (tag === "BR") {
      pushText("\n", {
        color: inherited.color,
        hlOpen: null,
        underline: false,
        strike: false,
      });
      return;
    }

    const styleAttr = node.getAttribute("style") || "";
    let color = inherited.color;
    let hlOpen = inherited.hlOpen;
    let underline = inherited.underline;
    let strike = inherited.strike;

    // Color attribute (<font color="..."> or inline style color)
    const rawColor =
      extractInlineStyleValue(styleAttr, "color") ||
      (tag === "FONT" ? node.getAttribute("color") || "" : "");
    if (rawColor) {
      const rgb = parseCssColorToRgb(rawColor);
      if (isChromaticInkRgb(rgb)) {
        color = rgbTupleToHex(rgb[0], rgb[1], rgb[2]);
      } else if (rgb) {
        color = fallbackColor;
      }
    }

    // Highlight (<mark> or non-neutral background-color)
    if (tag === "MARK") {
      const bgRaw =
        extractInlineStyleValue(styleAttr, "background-color") ||
        extractInlineStyleValue(styleAttr, "background");
      const bgRgb = bgRaw ? parseCssColorToRgb(bgRaw) : null;
      hlOpen = mapHighlightRgbToTag(bgRgb) || "[hl]";
    } else {
      const bgRaw =
        extractInlineStyleValue(styleAttr, "background-color") ||
        extractInlineStyleValue(styleAttr, "background");
      if (bgRaw) {
        const bgToken = bgRaw.split(/\s+/)[0];
        const bgRgb = parseCssColorToRgb(bgToken);
        const mappedHl = mapHighlightRgbToTag(bgRgb);
        if (mappedHl) hlOpen = mappedHl;
      }
    }

    // Underline & strikethrough
    if (tag === "U" || tag === "INS") {
      underline = true;
    }
    if (tag === "S" || tag === "DEL" || tag === "STRIKE") {
      strike = true;
    }
    const textDec = (
      extractInlineStyleValue(styleAttr, "text-decoration") ||
      extractInlineStyleValue(styleAttr, "text-decoration-line")
    ).toLowerCase();
    if (textDec) {
      if (textDec.includes("underline")) underline = true;
      if (textDec.includes("line-through")) strike = true;
      if (textDec === "none") {
        underline = false;
        strike = false;
      }
    }

    const nextStyle = { color, hlOpen, underline, strike };
    const isHeading = /^H[1-6]$/.test(tag);
    const isParagraph = tag === "P" || tag === "BLOCKQUOTE" || tag === "PRE";
    const isDiv = tag === "DIV" || tag === "SECTION" || tag === "ARTICLE" || tag === "HEADER";

    if (tag === "UL") {
      ensureBreak(1, nextStyle);
      listStack.push({ type: "ul", index: 0 });
      for (const child of node.childNodes) walk(child, nextStyle);
      listStack.pop();
      ensureBreak(1, nextStyle);
      return;
    }
    if (tag === "OL") {
      ensureBreak(1, nextStyle);
      listStack.push({ type: "ol", index: 0 });
      for (const child of node.childNodes) walk(child, nextStyle);
      listStack.pop();
      ensureBreak(1, nextStyle);
      return;
    }
    if (tag === "LI") {
      ensureBreak(1, nextStyle);
      const top = listStack[listStack.length - 1];
      let prefix = "- ";
      if (top && top.type === "ol") {
        top.index += 1;
        prefix = `${top.index}. `;
      }
      pushText(prefix, { color: nextStyle.color, hlOpen: null, underline: false, strike: false });
      for (const child of node.childNodes) walk(child, nextStyle);
      ensureBreak(1, nextStyle);
      return;
    }
    if (tag === "TR") {
      ensureBreak(1, nextStyle);
      const cells = Array.from(node.children).filter((el) => {
        const ct = el.tagName.toUpperCase();
        return ct === "TD" || ct === "TH";
      });
      cells.forEach((cell, idx) => {
        if (idx > 0) {
          pushText(" | ", { color: fallbackColor, hlOpen: null, underline: false, strike: false });
        }
        for (const child of cell.childNodes) walk(child, nextStyle);
      });
      ensureBreak(1, nextStyle);
      return;
    }

    if (isHeading) {
      ensureBreak(2, nextStyle);
      const headingStyle = { ...nextStyle, underline: true };
      for (const child of node.childNodes) walk(child, headingStyle);
      ensureBreak(2, nextStyle);
      return;
    }
    if (isParagraph) {
      ensureBreak(2, nextStyle);
      for (const child of node.childNodes) walk(child, nextStyle);
      ensureBreak(2, nextStyle);
      return;
    }
    if (isDiv) {
      ensureBreak(1, nextStyle);
      for (const child of node.childNodes) walk(child, nextStyle);
      ensureBreak(1, nextStyle);
      return;
    }

    for (const child of node.childNodes) walk(child, nextStyle);
  }

  walk(body, {
    color: fallbackColor,
    hlOpen: null,
    underline: false,
    strike: false,
  });

  // Coalesce adjacent tokens sharing identical style
  const coalesced = [];
  for (const tok of tokens) {
    const prev = coalesced[coalesced.length - 1];
    if (
      prev &&
      prev.color === tok.color &&
      prev.hlOpen === tok.hlOpen &&
      prev.underline === tok.underline &&
      prev.strike === tok.strike
    ) {
      prev.text += tok.text;
    } else {
      coalesced.push({ ...tok });
    }
  }

  const rawSegments = coalesced.map((tok) => [
    wrapStyledRunText(tok.text, tok),
    tok.color,
  ]);
  const merged = mergeSegments(rawSegments, fallbackColor);

  // Collapse 3+ consecutive newlines across segment boundaries and trim outer newlines
  let nlRun = 0;
  const collapsed = [];
  for (const [segText, segColor] of merged) {
    let out = "";
    for (let i = 0; i < segText.length; i++) {
      const ch = segText[i];
      if (ch === "\n") {
        nlRun += 1;
        if (nlRun <= 2) out += ch;
      } else {
        nlRun = 0;
        out += ch;
      }
    }
    if (out) collapsed.push([out, segColor]);
  }
  while (collapsed.length > 0) {
    const trimmed = collapsed[0][0].replace(/^\n+/, "");
    if (trimmed) {
      collapsed[0][0] = trimmed;
      break;
    }
    collapsed.shift();
  }
  while (collapsed.length > 0) {
    const trimmed = collapsed[collapsed.length - 1][0].replace(/\n+$/, "");
    if (trimmed) {
      collapsed[collapsed.length - 1][0] = trimmed;
      break;
    }
    collapsed.pop();
  }
  return mergeSegments(collapsed, fallbackColor);
}

function mergeSegments(segments, fallbackColor = DEFAULT_COLOR) {
  const out = [];
  for (const item of segments) {
    let text = "";
    let rawColor = null;
    if (Array.isArray(item)) {
      text = String(item[0] ?? "");
      rawColor = item[1];
    } else if (item && typeof item === "object") {
      text = String(item.text ?? "");
      rawColor = item.color;
    }
    const color = normalizeHex(rawColor) || fallbackColor;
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
  latexPopoverBtn = null,
  latexPopoverEl = null,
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
  let plainPasteUntil = 0;
  let latexPopoverOpen = false;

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
      const displayInk = DARK_DISPLAY_INKS.get(color);
      if (displayInk) span.dataset.displayInk = displayInk;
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
    replaceRangeWithSegments(start, end, [[replacementText, color]]);
  }

  function replaceRangeWithSegments(start, end, insertedSegments) {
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

    const cleanInserted = mergeSegments(insertedSegments, activeTypingColor);
    const insertedLen = cleanInserted.reduce((sum, [txt]) => sum + txt.length, 0);
    const nextSegs = mergeSegments(
      [...before, ...cleanInserted, ...after],
      defaultColor
    );
    renderSegmentsToDom(nextSegs);
    const newCaret = start + insertedLen;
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

  function replaceSegments(segments) {
    const nextSegs = mergeSegments(Array.isArray(segments) ? segments : [], defaultColor);
    renderSegmentsToDom(nextSegs);
    const endPos = nextSegs.reduce((sum, [txt]) => sum + txt.length, 0);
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
    const forcePlain = Date.now() <= plainPasteUntil;
    plainPasteUntil = 0;
    const sel = readSelection() || lastSelection;

    if (!forcePlain) {
      const html = e.clipboardData?.getData("text/html") || "";
      if (html && html.trim()) {
        const parsedSegs = parseHtmlToSegments(html, activeTypingColor);
        const hasUsefulText = parsedSegs.some(([txt]) => txt.trim().length > 0);
        if (hasUsefulText) {
          replaceRangeWithSegments(sel.start, sel.end, parsedSegs);
          return;
        }
      }
    }

    const text = (e.clipboardData?.getData("text/plain") || "")
      .normalize("NFC")
      .replace(/\r\n?/g, "\n");
    if (!text) return;
    replaceRangeWithText(sel.start, sel.end, text, activeTypingColor);
  });

  surfaceEl.addEventListener("keydown", (e) => {
    if (e.isComposing) return;

    const mod = e.ctrlKey || e.metaKey;
    if (mod && !e.altKey) {
      const key = e.key.toLowerCase();
      const isZ = e.code === "KeyZ" || key === "z";
      const isY = e.code === "KeyY" || key === "y";
      const isV = e.code === "KeyV" || key === "v";
      if (isV && e.shiftKey) {
        plainPasteUntil = Date.now() + 1000;
        return;
      }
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

  function positionLatexPopover() {
    if (!latexPopoverBtn || !latexPopoverEl || !latexPopoverOpen) return;
    const btnRect = latexPopoverBtn.getBoundingClientRect();
    const popW = latexPopoverEl.offsetWidth || 254;
    const popH = latexPopoverEl.offsetHeight || 140;
    const margin = 12;
    let left = btnRect.left;
    if (left + popW > window.innerWidth - margin) {
      left = btnRect.right - popW;
    }
    left = Math.max(margin, Math.min(window.innerWidth - popW - margin, left));
    let top = btnRect.bottom + 6;
    if (top + popH > window.innerHeight - margin) {
      top = Math.max(margin, btnRect.top - popH - 6);
    }
    latexPopoverEl.style.left = `${Math.round(left)}px`;
    latexPopoverEl.style.top = `${Math.round(top)}px`;
  }

  function setLatexPopoverOpen(open, { restoreFocus = false } = {}) {
    if (!latexPopoverEl || !latexPopoverBtn) return;
    const next = Boolean(open);
    if (
      latexPopoverOpen === next &&
      latexPopoverEl.classList.contains("is-hidden") === !next
    ) {
      return;
    }
    latexPopoverOpen = next;
    latexPopoverEl.classList.toggle("is-hidden", !next);
    latexPopoverBtn.setAttribute("aria-expanded", String(next));
    latexPopoverBtn.classList.toggle("is-active", next);
    if (next) {
      positionLatexPopover();
    } else if (restoreFocus) {
      latexPopoverBtn.focus();
    }
  }

  latexPopoverBtn?.addEventListener("pointerdown", () => {
    if (isActive()) {
      readSelection();
    }
  });

  latexPopoverBtn?.addEventListener("click", () => {
    setLatexPopoverOpen(!latexPopoverOpen);
  });

  document.addEventListener("pointerdown", (e) => {
    if (!latexPopoverOpen) return;
    const target = e.target;
    if (
      latexPopoverEl?.contains(target) ||
      latexPopoverBtn?.contains(target)
    ) {
      return;
    }
    setLatexPopoverOpen(false);
  });

  document.addEventListener("keydown", (e) => {
    if (latexPopoverOpen && e.key === "Escape") {
      e.preventDefault();
      setLatexPopoverOpen(false, { restoreFocus: true });
    }
  });

  window.addEventListener("resize", () => {
    if (latexPopoverOpen) {
      positionLatexPopover();
    }
  });

  latexButtons.forEach((btn) => {
    btn.addEventListener("click", () => {
      if (!isActive()) return;
      setLatexPopoverOpen(false);
      insertLatex(btn.dataset.latex);
    });
  });

  latexSnippetSelect?.addEventListener("change", () => {
    if (!isActive()) return;
    const kind = String(latexSnippetSelect.value || "").trim();
    latexSnippetSelect.value = "";
    if (kind) {
      setLatexPopoverOpen(false);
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
    replaceSegments,
    wrapSelection,
    insertBlockSnippet,
    closeLatexPopover: () => setLatexPopoverOpen(false),
    refreshLabels: () => updateStats(),
    focus: () => surfaceEl.focus(),
  };
}
