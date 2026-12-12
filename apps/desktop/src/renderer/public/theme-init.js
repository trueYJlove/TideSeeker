(() => {
  try {
    const pref = window.localStorage.getItem('tideseeker.theme') || 'system';
    const isDark = pref === 'dark' || (pref === 'system' && window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches);
    const theme = isDark ? 'dark' : 'light';
    document.documentElement.dataset.theme = theme;
    document.documentElement.style.colorScheme = theme;
  } catch {
    // Ignore storage access errors during initial theme hydration.
  }
})();
