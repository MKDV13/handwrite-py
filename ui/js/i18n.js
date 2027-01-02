import ptBR from "./locales/pt-BR.js";
import en from "./locales/en.js";
import es from "./locales/es.js";
import ru from "./locales/ru.js";
import fr from "./locales/fr.js";

const DICTIONARIES = {
  "pt-BR": ptBR,
  en,
  es,
  ru,
  fr,
};

export function normalizeLanguage(lang) {
  if (!lang) return "pt-BR";
  const raw = String(lang).trim().toLowerCase().replaceAll("_", "-");
  if (raw === "pt" || raw === "pt-br" || raw.startsWith("pt-")) return "pt-BR";
  if (raw === "en" || raw.startsWith("en-")) return "en";
  if (raw === "es" || raw.startsWith("es-")) return "es";
  if (raw === "ru" || raw.startsWith("ru-")) return "ru";
  if (raw === "fr" || raw.startsWith("fr-")) return "fr";
  return "pt-BR";
}

export function detectBrowserLanguage(navLang = null) {
  const raw =
    navLang ||
    (typeof navigator !== "undefined"
      ? navigator.language || navigator.languages?.[0]
      : null);
  return normalizeLanguage(raw);
}

let currentLang = detectBrowserLanguage();

export function getLanguage() {
  return currentLang;
}

export function setLanguage(lang) {
  currentLang = normalizeLanguage(lang);
  document.documentElement.lang = currentLang;
  applyTranslations(document);
  return currentLang;
}

export function t(key, vars = {}) {
  const dict = DICTIONARIES[currentLang] || DICTIONARIES["pt-BR"];
  let text = dict[key] ?? DICTIONARIES.en[key] ?? DICTIONARIES["pt-BR"][key] ?? key;
  for (const [k, v] of Object.entries(vars)) {
    text = text.replaceAll(`{${k}}`, String(v));
  }
  return text;
}

export function translatePaperPreset(canonicalKey) {
  const key = `paper.${canonicalKey}`;
  const translated = t(key);
  return translated === key ? canonicalKey : translated;
}

export function formatBackendError(res, fallbackKey = "common.error") {
  if (res && typeof res === "object") {
    const rawCode = String(res.error_code || "").trim();
    const code = rawCode.startsWith("errors.")
      ? rawCode.slice("errors.".length)
      : rawCode;
    if (code) {
      const key = `errors.${code}`;
      const params =
        res.error_params && typeof res.error_params === "object"
          ? res.error_params
          : {};
      const translated = t(key, params);
      if (translated !== key) {
        return translated;
      }
    }
    if (typeof res.error === "string" && res.error.trim()) {
      return res.error;
    }
  } else if (typeof res === "string" && res.trim()) {
    return res;
  }
  return t(fallbackKey);
}

const BUILTIN_REGION_PRESET_IDS = new Set([
  "balloon_speech",
  "balloon_whisper",
  "sfx_halo",
  "caption_box",
]);

export function translateRegionPreset(preset) {
  if (!preset || typeof preset !== "object") return "";
  const builtinId = String(
    preset.builtin_id || (preset.builtin ? preset.id : "") || ""
  ).trim();
  if (builtinId && (preset.builtin || BUILTIN_REGION_PRESET_IDS.has(builtinId))) {
    const key = `regionPresets.${builtinId}`;
    const translated = t(key);
    if (translated !== key) {
      return translated;
    }
  }
  return String(preset.name || preset.id || "");
}

export function applyTranslations(root = document) {
  root.querySelectorAll("[data-i18n]").forEach((el) => {
    const key = el.getAttribute("data-i18n");
    if (key) {
      el.textContent = t(key);
    }
  });
  root.querySelectorAll("[data-i18n-placeholder]").forEach((el) => {
    const key = el.getAttribute("data-i18n-placeholder");
    if (key) {
      el.setAttribute("placeholder", t(key));
      el.setAttribute("data-placeholder", t(key));
    }
  });
  root.querySelectorAll("[data-i18n-title]").forEach((el) => {
    const key = el.getAttribute("data-i18n-title");
    if (key) {
      el.setAttribute("title", t(key));
    }
  });
  root.querySelectorAll("[data-i18n-aria-label]").forEach((el) => {
    const key = el.getAttribute("data-i18n-aria-label");
    if (key) {
      el.setAttribute("aria-label", t(key));
    }
  });
  root.querySelectorAll("[data-i18n-alt]").forEach((el) => {
    const key = el.getAttribute("data-i18n-alt");
    if (key) {
      el.setAttribute("alt", t(key));
    }
  });
}
