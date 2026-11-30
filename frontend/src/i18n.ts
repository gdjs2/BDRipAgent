import { getPreferences, type Language } from "./preferences.ts";
import { zhCN } from "./locales/zh-CN.ts";

export type MessageId = keyof typeof zhCN;
type Values = Record<string, string | number | null | undefined>;

/** Translate UI-authored copy only. Never pass artifact bodies or editable content. */
export function translate(
  message: string | number,
  values: Values = {},
  language: Language = getPreferences().language,
): string {
  message = String(message);
  const translated =
    language === "zh-CN"
      ? ((zhCN as Record<string, string>)[message] ?? message)
      : message;
  return translated.replace(/\{([a-zA-Z][\w]*)\}/g, (match, key: string) =>
    Object.hasOwn(values, key) ? String(values[key] ?? "") : match,
  );
}

export const t = translate;
export const locale = () =>
  getPreferences().language === "zh-CN" ? "zh-CN" : "en-US";

/** Resolve semantic tokens for chart renderers, which cannot consume CSS variables. */
export function themeColor(token: string): string {
  return getComputedStyle(document.documentElement)
    .getPropertyValue(token)
    .trim();
}
