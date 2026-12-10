import { useSyncExternalStore } from 'react';

export type ThemePreference = 'system' | 'light' | 'dark';
export type ResolvedTheme = 'light' | 'dark';

const STORAGE_KEY = 'tideseeker.theme';
const DARK_MEDIA_QUERY = '(prefers-color-scheme: dark)';

function readStoredPreference(): ThemePreference {
  if (typeof window === 'undefined') return 'system';
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (raw === 'light' || raw === 'dark' || raw === 'system') return raw;
  } catch {
    // Ignore storage failures in restricted environments.
  }
  return 'system';
}

function readSystemTheme(): ResolvedTheme {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return 'light';
  try {
    return window.matchMedia(DARK_MEDIA_QUERY).matches ? 'dark' : 'light';
  } catch {
    return 'light';
  }
}

function resolveTheme(preference: ThemePreference): ResolvedTheme {
  return preference === 'system' ? readSystemTheme() : preference;
}

let lastSyncedWindowTheme: ResolvedTheme | null = null;

function syncWindowTheme(resolved: ResolvedTheme): void {
  if (typeof window === 'undefined') return;
  const setTheme = window.tideseeker?.window?.setTheme;
  if (typeof setTheme !== 'function') return;
  if (lastSyncedWindowTheme === resolved) return;
  lastSyncedWindowTheme = resolved;
  void setTheme(resolved).catch(() => undefined);
}

function applyThemeToDocument(resolved: ResolvedTheme): void {
  if (typeof document !== 'undefined') {
    document.documentElement.dataset.theme = resolved;
    document.documentElement.style.colorScheme = resolved;
  }
  syncWindowTheme(resolved);
}

class ThemeStore {
  private preference: ThemePreference;
  private resolved: ResolvedTheme;
  private listeners = new Set<() => void>();
  private snapshot: { preference: ThemePreference; resolved: ResolvedTheme };
  private mediaListenerBound = false;

  constructor() {
    this.preference = readStoredPreference();
    this.resolved = resolveTheme(this.preference);
    this.snapshot = { preference: this.preference, resolved: this.resolved };
    applyThemeToDocument(this.resolved);
    this.bindMediaListener();
  }

  private bindMediaListener(): void {
    if (this.mediaListenerBound || typeof window === 'undefined' || typeof window.matchMedia !== 'function') return;
    try {
      const media = window.matchMedia(DARK_MEDIA_QUERY);
      const handleChange = () => {
        if (this.preference !== 'system') return;
        const nextResolved = media.matches ? 'dark' : 'light';
        if (nextResolved === this.resolved) return;
        this.resolved = nextResolved;
        this.snapshot = { preference: this.preference, resolved: this.resolved };
        applyThemeToDocument(this.resolved);
        this.emit();
      };
      if (typeof media.addEventListener === 'function') {
        media.addEventListener('change', handleChange);
        this.mediaListenerBound = true;
      }
    } catch {
      // Ignore matchMedia listener errors in test environments.
    }
  }

  private emit(): void {
    for (const listener of this.listeners) listener();
  }

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  };

  getSnapshot = (): { preference: ThemePreference; resolved: ResolvedTheme } => this.snapshot;

  setPreference = (next: ThemePreference): void => {
    const nextResolved = resolveTheme(next);
    if (next === this.preference && nextResolved === this.resolved) return;
    this.preference = next;
    this.resolved = nextResolved;
    this.snapshot = { preference: this.preference, resolved: this.resolved };
    try {
      window.localStorage.setItem(STORAGE_KEY, next);
    } catch {
      // Ignore storage write failures.
    }
    applyThemeToDocument(this.resolved);
    this.emit();
  };
}

export const themeStore = new ThemeStore();

export function useTheme(): {
  preference: ThemePreference;
  resolved: ResolvedTheme;
  setPreference: (next: ThemePreference) => void;
} {
  const state = useSyncExternalStore(themeStore.subscribe, themeStore.getSnapshot, themeStore.getSnapshot);
  return {
    preference: state.preference,
    resolved: state.resolved,
    setPreference: themeStore.setPreference,
  };
}
