export const STORAGE_LANG_KEY = "handwrite.language";
export const STORAGE_THEME_KEY = "handwrite.theme";
export const STORAGE_SEED_KEY = "handwrite.seed";
export const STORAGE_SPLIT_RATIO_KEY = "handwrite.editorSplitRatio";

export const SPLIT_RATIO_DEFAULT = 0.5;
export const SPLIT_RATIO_MIN = 0.28;
export const SPLIT_RATIO_MAX = 0.72;
export const SPLIT_MIN_EDITOR_PX = 220;
export const SPLIT_MIN_PREVIEW_PX = 240;

export function uiLangToContentLang(uiLang) {
  if (uiLang === "en" || uiLang === "es" || uiLang === "ru" || uiLang === "fr") {
    return uiLang;
  }
  return "pt";
}

export function formatVersion(raw) {
  const cleaned = String(raw ?? "").trim();
  if (!cleaned) return "v1.2.0";
  return /^v/i.test(cleaned) ? `v${cleaned.slice(1)}` : `v${cleaned}`;
}

export function parseSeedValue(raw) {
  const trimmed = String(raw ?? "").trim();
  if (!trimmed) return null;
  if (!/^-?\d+$/.test(trimmed)) return undefined;
  return Number.parseInt(trimmed, 10);
}

export function clampSplitRatio(raw) {
  const parsed = Number.parseFloat(raw);
  if (!Number.isFinite(parsed)) return SPLIT_RATIO_DEFAULT;
  return Math.min(SPLIT_RATIO_MAX, Math.max(SPLIT_RATIO_MIN, parsed));
}
