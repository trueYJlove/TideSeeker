import { beforeEach, describe, expect, it } from 'vitest';
import { themeStore } from '../../src/renderer/lib/theme';

describe('themeStore', () => {
  beforeEach(() => {
    window.localStorage.clear();
    themeStore.setPreference('system');
  });

  it('switches between light, dark, and system preferences and updates document theme', () => {
    themeStore.setPreference('dark');
    expect(themeStore.getSnapshot()).toEqual({ preference: 'dark', resolved: 'dark' });
    expect(document.documentElement.dataset.theme).toBe('dark');
    expect(window.localStorage.getItem('tideseeker.theme')).toBe('dark');

    themeStore.setPreference('light');
    expect(themeStore.getSnapshot()).toEqual({ preference: 'light', resolved: 'light' });
    expect(document.documentElement.dataset.theme).toBe('light');
    expect(window.localStorage.getItem('tideseeker.theme')).toBe('light');

    themeStore.setPreference('system');
    expect(themeStore.getSnapshot().preference).toBe('system');
    expect(window.localStorage.getItem('tideseeker.theme')).toBe('system');
  });
});
