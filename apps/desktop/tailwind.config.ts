import type { Config } from 'tailwindcss';

export default {
  content: ['./src/renderer/index.html', './src/renderer/**/*.{ts,tsx}'],
  theme: {
    extend: {
      fontFamily: {
        sans: ['"Noto Sans SC"', '"PingFang SC"', '"Microsoft YaHei UI"', '"Segoe UI"', 'system-ui', 'sans-serif'],
        mono: ['"JetBrains Mono"', '"IBM Plex Mono"', '"Cascadia Mono"', 'ui-monospace', 'SFMono-Regular', 'monospace'],
      },
      colors: {
        ink: '#1D2D32',
        secondary: '#405257',
        muted: '#5D6E73',
        canvas: '#F2F5F3',
        panel: '#FFFFFF',
        surface: '#F6F8F7',
        'surface-raised': '#EBF0EE',
        line: '#DCE5E1',
        'line-strong': '#C3D1CC',
        tide: '#087F78',
        'tide-hover': '#066B65',
        'tide-soft': '#E4F3EE',
        rise: '#C2414B',
        fall: '#16815D',
        warning: '#986411',
      },
      boxShadow: {
        card: '0 1px 2px rgba(29, 45, 50, 0.05)',
        panel: '0 8px 24px rgba(29, 45, 50, 0.08)',
      },
    },
  },
  plugins: [],
} satisfies Config;
