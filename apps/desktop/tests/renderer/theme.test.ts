import { beforeEach, describe, expect, it, vi } from 'vitest';
import { themeStore } from '../../src/renderer/lib/theme';
import { getChartPalette } from '../../src/renderer/lib/chart-theme';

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

  it('adds and clears the theme-switching guard class when transitioning between themes', () => {
    const rafCallbacks: FrameRequestCallback[] = [];
    const origRaf = window.requestAnimationFrame;
    const origCancelRaf = window.cancelAnimationFrame;
    window.requestAnimationFrame = vi.fn((cb: FrameRequestCallback) => {
      rafCallbacks.push(cb);
      return rafCallbacks.length;
    });
    window.cancelAnimationFrame = vi.fn();
    try {
      document.documentElement.classList.remove('theme-switching');
      themeStore.setPreference('light');
      rafCallbacks.splice(0).forEach((cb) => cb(0));
      expect(document.documentElement.classList.contains('theme-switching')).toBe(false);

      themeStore.setPreference('dark');
      expect(document.documentElement.dataset.theme).toBe('dark');
      expect(document.documentElement.classList.contains('theme-switching')).toBe(true);

      rafCallbacks.splice(0).forEach((cb) => cb(16));
      expect(document.documentElement.classList.contains('theme-switching')).toBe(false);
    } finally {
      window.requestAnimationFrame = origRaf;
      window.cancelAnimationFrame = origCancelRaf;
      document.documentElement.classList.remove('theme-switching');
    }
  });

  it('elevates dark chart tooltip surface above card panel background', () => {
    themeStore.setPreference('dark');
    const darkPalette = getChartPalette('dark');
    expect(darkPalette.tooltipBg).toBe('#1f2e3d');
    expect(darkPalette.tooltipShadow).toContain('rgba(0, 0, 0');

    themeStore.setPreference('light');
    const lightPalette = getChartPalette('light');
    expect(lightPalette.tooltipBg).toBe('#ffffff');
    expect(lightPalette.tooltipShadow).toContain('rgba(13, 27, 36');
  });
});
