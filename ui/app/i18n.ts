// The language the interface speaks.
//
// Strings live in locales/<code>.json, one flat object per language, English
// being the source of truth: a key missing from another locale falls back to
// it. t() is the only way a user-facing string reaches the screen; the keys
// are named by page and meaning ("grid.showDownloadedOnly"), values take
// {{name}} placeholders and, when given a `count`, pick the "_one" / "_other"
// form of the key the way i18next does, so the files can move to it unchanged.
//
// Which language: Settings ▸ Language, remembered on the device; "auto"
// follows Steam's UI language on the Deck (window.LocalizationManager) and the
// system's elsewhere (navigator.language). Changing it remounts every page
// (RouteGuard keys on the locale), so no component has to subscribe.
import { useSyncExternalStore } from "react";
import en from "./locales/en.json";
import fr from "./locales/fr.json";

type Dict = Record<string, string>;
const RESOURCES: Record<string, Dict> = { en, fr };
/** The locales the interface ships, in the order Settings walks them. */
export const LOCALES: { code: string; name: string; flag: string }[] = [
  { code: 'en', name: 'English', flag: '🇬🇧' },
  { code: 'fr', name: 'Français', flag: '🇫🇷' },
];
const FALLBACK = 'en';
const LS_KEY = 'romm:locale';

// Steam names its UI languages in its own way ("french", "schinese"); the
// codes our locale files use.
const STEAM_LANGUAGES: Record<string, string> = {
  english: 'en', french: 'fr', german: 'de', italian: 'it', spanish: 'es', latam: 'es',
  portuguese: 'pt', brazilian: 'pt', dutch: 'nl', japanese: 'ja', koreana: 'ko',
  schinese: 'zh', tchinese: 'zh', swedish: 'sv', norwegian: 'no', danish: 'da',
  finnish: 'fi', polish: 'pl', russian: 'ru', czech: 'cs', hungarian: 'hu',
  greek: 'el', turkish: 'tr',
};

/** The language the device would use with no setting: Steam's, else the system's. */
export function detectedLocale(): string {
  let code = '';
  try {
    const steam = (window as any).LocalizationManager?.m_rgLocalesToUse?.[0];
    if (typeof steam === 'string') code = STEAM_LANGUAGES[steam.toLowerCase()] || '';
  } catch { /* not under Steam */ }
  if (!code) {
    try { code = String(navigator.language || '').slice(0, 2).toLowerCase(); } catch { /* no navigator */ }
  }
  return RESOURCES[code] ? code : FALLBACK;
}

let _setting: string = (() => {
  try { return localStorage.getItem(LS_KEY) || 'auto'; } catch { return 'auto'; }
})();
let _current: string = resolveLocale(_setting);
const _subs = new Set<() => void>();

function resolveLocale(setting: string): string {
  return setting !== 'auto' && RESOURCES[setting] ? setting : detectedLocale();
}

/** The setting as Settings shows it: 'auto' or a locale code. */
export function getLocaleSetting(): string { return _setting; }
/** The locale the interface speaks now. */
export function getLocale(): string { return _current; }

export function setLocaleSetting(setting: string) {
  _setting = setting === 'auto' || RESOURCES[setting] ? setting : 'auto';
  try { if (_setting === 'auto') localStorage.removeItem(LS_KEY); else localStorage.setItem(LS_KEY, _setting); } catch { /* ignore */ }
  const next = resolveLocale(_setting);
  if (next === _current) return;
  _current = next;
  _subs.forEach((fn) => { try { fn(); } catch { /* ignore */ } });
}

function subscribe(fn: () => void) { _subs.add(fn); return () => { _subs.delete(fn); }; }

/** The current locale, re-rendering the caller when it changes. */
export function useLocale(): string {
  return useSyncExternalStore(subscribe, getLocale, getLocale);
}

// Placeholders any string may use without its caller passing them.
// {{switchEmu}} is the Switch emulator in use, Eden or Ryujinx (emulator.tsx).
const _defaults: Record<string, string> = { switchEmu: 'Eden' };
export function setTextDefault(name: string, value: string) { _defaults[name] = value; }

const _warned = new Set<string>();

/** The string for `key` in the current locale, with {{placeholders}} filled
 *  from `vars`. A `count` picks the plural form ("key_one" / "key_other" and
 *  the other CLDR categories when a locale has them). */
export function t(key: string, vars?: Record<string, string | number | undefined | null>): string {
  const dict = RESOURCES[_current] || RESOURCES[FALLBACK];
  let text: string | undefined;
  if (vars && typeof vars.count === 'number') {
    let form = 'other';
    try { form = new Intl.PluralRules(_current).select(vars.count); } catch { /* other */ }
    text = dict[`${key}_${form}`] ?? dict[`${key}_other`] ?? RESOURCES[FALLBACK][`${key}_${form}`] ?? RESOURCES[FALLBACK][`${key}_other`];
  }
  text ??= dict[key] ?? RESOURCES[FALLBACK][key];
  if (text == null) {
    if (!_warned.has(key)) { _warned.add(key); try { console.warn(`[RomM] i18n: no string for ${key}`); } catch { /* ignore */ } }
    return key;
  }
  return text.includes('{{')
    ? text.replace(/\{\{(\w+)\}\}/g, (_, k) => String(vars?.[k] ?? _defaults[k] ?? '')) : text;
}

/** The locale dates and times are written in: the system's own when it speaks
 *  the interface's language (keeps fr-CA's date order, en-GB's 24h clock),
 *  else the interface's language. A French UI on an en-US Deck writes
 *  "décembre 2026", not "December 2026". */
export function dateLocale(): string {
  let sys = '';
  try { sys = navigator.language || ''; } catch { /* no navigator */ }
  return sys.toLowerCase().split('-')[0] === _current.toLowerCase().split('-')[0] ? sys : _current;
}

/** An engine message in the interface's language: the locale string for `key`
 *  when one exists, else `english` as the engine wrote it. Toasts and Recent
 *  Activity rows carry both (see engine/romm_sync_engine/i18n_msg.py), so an
 *  engine key this UI doesn't know yet still shows its English text. */
export function tMsg(key: string | null | undefined, vars: Record<string, string | number> | null | undefined, english: string): string {
  if (!key) return english;
  const dict = RESOURCES[_current] || RESOURCES[FALLBACK];
  const en = RESOURCES[FALLBACK];
  const has = (k: string) => k in dict || k in en;
  const plural = vars && typeof vars.count === 'number';
  if (!has(key) && !(plural && has(`${key}_other`))) return english;
  return t(key, vars || undefined);
}

/** A language's name in the interface's language ("French" / "français"),
 *  from the "lang.<code>" keys; the code itself when no locale names it. */
export function tLanguage(code: string): string {
  const k = `lang.${(code || '').toLowerCase()}`;
  const dict = RESOURCES[_current] || RESOURCES[FALLBACK];
  return dict[k] ?? RESOURCES[FALLBACK][k] ?? code;
}
