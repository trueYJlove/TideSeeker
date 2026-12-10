import { beforeEach, describe, expect, it, vi } from 'vitest';
import { themeStore } from '../../src/renderer/lib/theme';

describe('themeStore', () => {
  const setTheme = vi.fn(async () => ({ status: 'ok' }));

  beforeEach(() => {
    window.localStorage.clear();
    setTheme.mockClear();
    Object.defineProperty(window, 'tideseeker', {
      configurable: true,
      value: {
        window: { platform: 'win32', setTheme },
      },
    });
    themeStore.setPreference('system');
    setTheme.mockClear();
  });

  it('switches between light, dark, and system preferences and updates document theme', () => {
    themeStore.setPreference('dark');
    expect(themeStore.getSnapshot()).toEqual({ preference: 'dark', resolved: 'dark' });
    expect(document.documentElement.dataset.theme).toBe('dark');
    expect(window.localStorage.getItem('tideseeker.theme')).toBe('dark');
    expect(setTheme).toHaveBeenCalledWith('dark');

    themeStore.setPreference('light');
    expect(themeStore.getSnapshot()).toEqual({ preference: 'light', resolved: 'light' });
    expect(document.documentElement.dataset.theme).toBe('light');
    expect(window.localStorage.getItem('tideseeker.theme')).toBe('light');
    expect(setTheme).toHaveBeenCalledWith('light');

    themeStore.setPreference('system');
    expect(themeStore.getSnapshot().preference).toBe('system');
    expect(window.localStorage.getItem('tideseeker.theme')).toBe('system');
  });
});
