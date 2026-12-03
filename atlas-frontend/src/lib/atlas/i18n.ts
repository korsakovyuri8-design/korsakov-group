import { useEffect, useSyncExternalStore } from "react";
import ru from "./translations.ru.json";
export type Language = "en" | "ru";
export const LANGUAGE_KEY = "atlas.language";
const listeners = new Set<() => void>();
let current: Language = "en";
const valid = (value: unknown): value is Language => value === "ru" || value === "en";
export function detectLanguage(): Language {
  if (typeof window === "undefined") return "en";
  try { const value = window.localStorage.getItem(LANGUAGE_KEY); if (valid(value)) return value; } catch { /* optional storage */ }
  const primary = navigator.languages?.[0] ?? navigator.language ?? "en";
  return primary.toLowerCase().startsWith("ru") ? "ru" : "en";
}
export function getLanguage(): Language { return current; }
export function setLanguage(language: Language) {
  current = language;
  try { window.localStorage.setItem(LANGUAGE_KEY, language); } catch { /* choice still works this session */ }
  if (typeof document !== "undefined") document.documentElement.lang = language;
  listeners.forEach((listener) => listener());
}
export function useLanguage(): Language {
  return useSyncExternalStore((listener) => { listeners.add(listener); return () => { listeners.delete(listener); }; }, getLanguage, () => "en");
}
export function useInitializeLanguage() {
  useEffect(() => { setLanguage(detectLanguage()); }, []);
}
/** Translate authored UI copy only. Booking names, facts and evidence are preserved. */
export function t(message: string, values: Record<string, string | number> = {}): string {
  const fill = (value: string) => value.replace(/\{(\w+)\}/g, (match, key) => key in values ? String(values[key]) : match);
  if (current === "en") return fill(message);
  const key = message.trim().replace(/\s+/g, " ");
  const translated = (ru as Record<string, string>)[key];
  return fill(translated ? message.replace(message.trim(), translated) : message);
}
export function localizedDate(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString(current === "ru" ? "ru-RU" : "en-GB");
}
