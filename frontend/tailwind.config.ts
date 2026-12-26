import type { Config } from "tailwindcss";

const config: Config = {
  content: [
    "./app/**/*.{js,ts,jsx,tsx,mdx}",
    "./components/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      colors: {
        bg: "#0A0F1C",
        panel: "#0F172A",
        panel2: "#111C33",
        line: "#23314F",
        accent: "#6366F1",
        drums: "#3B82F6",
        bass: "#A855F7",
        vocals: "#06B6D4",
        other: "#10B981",
      },
      boxShadow: {
        glow: "0 0 0 1px rgba(99,102,241,0.25), 0 10px 40px rgba(0,0,0,0.4)",
      },
    },
  },
  plugins: [],
};
export default config;
