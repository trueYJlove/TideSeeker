import type { Config } from 'tailwindcss';

export default {
  content: ['./src/renderer/index.html', './src/renderer/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        ink: '#1D2D32',
        muted: '#66777C',
        canvas: '#F2F5F3',
        panel: '#FFFFFF',
        line: '#DCE5E1',
        tide: '#087F78',
        'tide-soft': '#DDF2EC',
        rise: '#C2414B',
        fall: '#16815D',
        warning: '#986411',
      },
      boxShadow: {
        panel: '0 12px 36px rgba(28, 49, 48, 0.07)',
      },
    },
  },
  plugins: [],
} satisfies Config;
