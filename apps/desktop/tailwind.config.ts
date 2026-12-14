import type { Config } from 'tailwindcss';

export default {
  content: ['./src/renderer/index.html', './src/renderer/**/*.{ts,tsx}'],
  theme: {
    extend: {
      fontFamily: {
        sans: ['"Inter"', '"Noto Sans SC"', '"PingFang SC"', '"Microsoft YaHei UI"', '"Segoe UI"', 'system-ui', 'sans-serif'],
        mono: ['"JetBrains Mono"', '"IBM Plex Mono"', '"Cascadia Mono"', 'ui-monospace', 'SFMono-Regular', 'monospace'],
      },
      colors: {
        ink: 'rgb(var(--ts-ink) / <alpha-value>)',
        secondary: 'rgb(var(--ts-secondary) / <alpha-value>)',
        muted: 'rgb(var(--ts-muted) / <alpha-value>)',
        rail: 'rgb(var(--ts-rail) / <alpha-value>)',
        canvas: 'rgb(var(--ts-canvas) / <alpha-value>)',
        panel: 'rgb(var(--ts-panel) / <alpha-value>)',
        surface: 'rgb(var(--ts-surface) / <alpha-value>)',
        'surface-raised': 'rgb(var(--ts-surface-raised) / <alpha-value>)',
        line: 'color-mix(in srgb, var(--ts-line) calc(100% * <alpha-value>), transparent)',
        'line-strong': 'var(--ts-line-strong)',
        tide: 'rgb(var(--ts-tide) / <alpha-value>)',
        'tide-hover': 'rgb(var(--ts-tide-hover) / <alpha-value>)',
        'tide-ink': 'rgb(var(--ts-tide-ink) / <alpha-value>)',
        'tide-on': 'rgb(var(--ts-tide-on) / <alpha-value>)',
        'tide-soft': 'color-mix(in srgb, var(--ts-tide-soft) calc(100% * <alpha-value>), transparent)',
        rise: 'rgb(var(--ts-rise) / <alpha-value>)',
        'rise-soft': 'var(--ts-rise-soft)',
        fall: 'rgb(var(--ts-fall) / <alpha-value>)',
        'fall-soft': 'var(--ts-fall-soft)',
        warning: 'rgb(var(--ts-warning) / <alpha-value>)',
        'warning-soft': 'var(--ts-warning-soft)',
      },
      boxShadow: {
        card: 'var(--ts-shadow-card)',
        panel: 'var(--ts-shadow-panel)',
      },
    },
  },
  plugins: [],
} satisfies Config;
