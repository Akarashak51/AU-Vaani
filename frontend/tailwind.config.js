/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,jsx}"],
  theme: {
    extend: {
      colors: {
        plum: {
          50: "#f7f2fa",
          100: "#ede2f4",
          200: "#dbc5ea",
          600: "#5e2585",
          700: "#4c1d6b",
          800: "#38174d",
          900: "#260b38",
        },
        amberau: {
          50: "#fef8ec",
          100: "#fdedcc",
          500: "#e08419",
          600: "#b86b14",
        },
      },
      fontFamily: {
        sans: ["Inter", "system-ui", "-apple-system", "Segoe UI", "Roboto", "sans-serif"],
        mono: ["JetBrains Mono", "ui-monospace", "SFMono-Regular", "Consolas", "monospace"],
      },
    },
  },
  plugins: [],
};
