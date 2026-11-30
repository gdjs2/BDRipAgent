export type Language = "en" | "zh-CN";
export type Theme = "system" | "light" | "dark";
export type Preferences = { language: Language; theme: Theme };

export const LANGUAGE_KEY = "bdrip.ui.language";
export const THEME_KEY = "bdrip.ui.theme";

export function preferredLanguage(languages: readonly string[]): Language {
  for (const language of languages) {
    if (/^zh(?:-|$)/i.test(language)) return "zh-CN";
    if (/^en(?:-|$)/i.test(language)) return "en";
  }
  return "en";
}

export function readPreferences(): Preferences {
  const fallback = {
    language:
      typeof navigator === "undefined"
        ? ("en" as const)
        : preferredLanguage(navigator.languages ?? [navigator.language]),
    theme: "system" as const,
  };
  try {
    const language = localStorage.getItem(LANGUAGE_KEY);
    const theme = localStorage.getItem(THEME_KEY);
    return {
      language:
        language === "en" || language === "zh-CN"
          ? language
          : fallback.language,
      theme:
        theme === "light" || theme === "dark" || theme === "system"
          ? theme
          : "system",
    };
  } catch {
    return fallback;
  }
}

let preferences = readPreferences();
const listeners = new Set<() => void>();

export const getPreferences = () => preferences;
export const subscribePreferences = (listener: () => void) => {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
};

export function applyPreferences() {
  if (typeof document === "undefined") return;
  document.documentElement.lang = preferences.language;
  document.documentElement.dataset.theme = preferences.theme;
  const dark =
    preferences.theme === "dark" ||
    (preferences.theme === "system" &&
      window.matchMedia?.("(prefers-color-scheme: dark)").matches);
  document
    .querySelector('meta[name="theme-color"]')
    ?.setAttribute("content", dark ? "#101116" : "#f7f8fc");
}

export function setPreferences(update: Partial<Preferences>) {
  const next = { ...preferences, ...update };
  if (
    next.language === preferences.language &&
    next.theme === preferences.theme
  )
    return;
  preferences = next;
  try {
    localStorage.setItem(LANGUAGE_KEY, preferences.language);
    localStorage.setItem(THEME_KEY, preferences.theme);
  } catch {
    /* Preferences remain usable when browser storage is unavailable. */
  }
  applyPreferences();
  listeners.forEach((listener) => listener());
}

if (typeof window !== "undefined") {
  window.addEventListener("storage", (event) => {
    if (
      event.key !== null &&
      event.key !== LANGUAGE_KEY &&
      event.key !== THEME_KEY
    )
      return;
    preferences = readPreferences();
    applyPreferences();
    listeners.forEach((listener) => listener());
  });
  window
    .matchMedia?.("(prefers-color-scheme: dark)")
    .addEventListener("change", () => {
      preferences = { ...preferences };
      applyPreferences();
      listeners.forEach((listener) => listener());
    });
  applyPreferences();
}
