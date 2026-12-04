import React from "react";
import { apiSaveTweaks } from "../data/libraryClient";
import { isMobileViewport } from "./useIsDesktop";

// See DEVLOG "[Reader Settings P0]" -- this used to be pure in-memory
// React.useState, so every reader/library UI setting (theme, font, pageMode,
// padding, etc.) silently reset on refresh. localStorage gives instant,
// offline-safe persistence for this device; the debounced server push
// (below) makes it survive a fresh browser profile / sync across devices
// via the same reader_state.json + Cloudflare sync path readChapters/
// bookmarks already use (see api/cloud_sync.py).
const STORAGE_KEY = "bc_tweaks";
const SAVE_DEBOUNCE_MS = 600;

function _loadStoredTweaks(): Record<string, any> {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === "object" ? parsed : {};
  } catch {
    return {};
  }
}

function _persistLocally(values: Record<string, any>) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(values));
  } catch {
    // Private-mode/quota-exceeded localStorage failures shouldn't block the
    // UI update -- the debounced server push below is a second, independent
    // persistence path.
  }
}

// One-time migration table (devlogs/TODO.md [Bug], generalized 2026-08-10):
// setTweak() persists the WHOLE values object on every change, not just the
// edited key -- so anyone who ever touched a single OTHER setting already
// had a DEFAULT_TWEAKS value's old literal baked into their saved
// bc_tweaks (locally and via the debounced server sync) before that
// default was changed in code, and the new default can never reach them.
// A stored value that exactly equals a listed old default is treated as
// "never actually customized" and dropped so the current default wins
// instead; any other value (a real user choice) is left alone.
//
// Changing a DEFAULT_TWEAKS value in app.tsx? Add one entry here with its
// previous literal -- this is the only step needed; no new function.
export const STALE_DEFAULT_MIGRATIONS: { key: string; oldDefault: any }[] = [
  { key: "readerParaGap", oldDefault: 1.5 }, // 1.5 -> 0.5
  // Postype reader-spec match, user request 2026-09-04 (design/app.tsx's
  // own DEFAULT_TWEAKS comment has the full rationale).
  { key: "readerParaGap", oldDefault: 0.5 }, // 0.5 -> 1
  { key: "readerLineHeight", oldDefault: 1.78 }, // 1.78 -> 1.8
  // readerLetterSpacing's old default (0) is a real, reachable stepper
  // value too (reader-settings.tsx's -/+ buttons step by 0.005 through a
  // -0.05..0.06 range and naturally pass through 0), unlike 1.5/1.78/0.5
  // above which are unlikely slider landing spots -- a small number of
  // users may have deliberately chosen exactly 0 rather than just never
  // touched it, and this migration can't tell the difference. Accepted
  // anyway: the shift is a barely-perceptible 0.02em, and anyone who does
  // notice and dislike it can re-adjust with the same working stepper.
  { key: "readerLetterSpacing", oldDefault: 0 }, // 0 -> -0.02
  // MOBILE_READER_PAD_DEFAULT's own history (design/app.tsx) has three
  // past literals with no migration entry until now -- any mobile user
  // who saved readerPad before ANY of these code changes has been stuck
  // ever since, which is the confirmed cause of a 2026-09-04 "mobile
  // side padding too wide" report. Desktop is unaffected: base.readerPad
  // resolves through mobileDefaults only when isMobileViewport() is true,
  // so on desktop a deleted stale value falls back to the desktop
  // default (DEFAULT_TWEAKS.readerPad = 32, unchanged) either way.
  { key: "readerPad", oldDefault: 32 }, // original desktop-everywhere value
  { key: "readerPad", oldDefault: 20 }, // 2026-08-07 mobile reduction
  { key: "readerPad", oldDefault: 16 }, // 2026-08-21 mobile reduction
  { key: "readerPad", oldDefault: 8 }, // 2026-09-04 mobile reduction, live minutes before 12 replaced it
];

export function _migrateStaleDefaults(
  values: Record<string, any>,
  migrations: { key: string; oldDefault: any }[] = STALE_DEFAULT_MIGRATIONS
): Record<string, any> {
  let result = values;
  for (const { key, oldDefault } of migrations) {
    if (result[key] === oldDefault) {
      const rest = { ...result };
      delete rest[key];
      result = rest;
    }
  }
  return result;
}

export function useTweaks(
  defaults: Record<string, any>,
  // Applied only on first-ever load (nothing in localStorage yet) on a
  // narrow viewport. Once a value is saved -- from any device -- it always
  // wins, so this never overrides an explicit user choice.
  mobileDefaults?: Record<string, any>
): [Record<string, any>, (keyOrEdits: any, val?: any) => void, (serverTweaks: Record<string, any>) => void] {
  const [values, setValues] = React.useState(() => {
    const base = mobileDefaults && isMobileViewport() ? { ...defaults, ...mobileDefaults } : defaults;
    return { ...base, ..._migrateStaleDefaults(_loadStoredTweaks()) };
  });
  const saveTimer = React.useRef<ReturnType<typeof setTimeout> | null>(null);

  React.useEffect(() => () => {
    if (saveTimer.current) clearTimeout(saveTimer.current);
  }, []);

  const setTweak = React.useCallback((keyOrEdits: any, val?: any) => {
    const edits = typeof keyOrEdits === 'object' && keyOrEdits !== null
      ? keyOrEdits : { [keyOrEdits]: val };
    setValues((prev) => {
      const next = { ...prev, ...edits };
      _persistLocally(next);
      if (saveTimer.current) clearTimeout(saveTimer.current);
      saveTimer.current = setTimeout(() => apiSaveTweaks(next), SAVE_DEBOUNCE_MS);
      return next;
    });
    window.dispatchEvent(new CustomEvent('tweakchange', { detail: edits }));
  }, []);

  // Applies tweaks fetched from the server (e.g. saved from another device)
  // once the initial /reader/api/state fetch resolves -- deliberately does
  // NOT re-queue a debounced save, since this data just came FROM the
  // server (no point echoing it straight back).
  const applyServerTweaks = React.useCallback((serverTweaks: Record<string, any>) => {
    if (!serverTweaks || typeof serverTweaks !== 'object') return;
    setValues((prev) => {
      const next = { ...prev, ..._migrateStaleDefaults(serverTweaks) };
      _persistLocally(next);
      return next;
    });
  }, []);

  return [values, setTweak, applyServerTweaks];
}
