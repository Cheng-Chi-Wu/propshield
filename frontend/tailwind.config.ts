import type { Config } from 'tailwindcss';

// Palette drawn from federal hazard-map vernacular: drafting-film paper, slate
// ink, FEMA flood blue, and the red / ochre / survey-green used on hazard maps.
const config: Config = {
  content: ['./src/**/*.{js,ts,jsx,tsx,mdx}'],
  theme: {
    extend: {
      colors: {
        paper: '#F2F4F1',
        panel: '#FFFFFF',
        ink: '#1B2A35',
        muted: '#5C6B75',
        rule: '#CBD4D6',
        hairline: '#E2E7E8',
        flood: '#1F5F9E',
        high: '#B3332B',
        elevated: '#B97A0E', // fills, dots, borders
        'elevated-ink': '#8F5D00', // text: 5.6:1 on white, 5.1:1 on paper (WCAG AA)
        low: '#2E7558',
        pending: '#7B8893',
      },
      fontFamily: {
        sans: ['var(--font-public-sans)', 'var(--font-noto-tc)', 'system-ui', 'sans-serif'],
      },
    },
  },
  plugins: [],
};
export default config;
