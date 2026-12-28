/** @type {import("tailwindcss").Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    // Replaces Tailwind's palette outright, so an off-brand colour cannot slip in.
    colors: {
      transparent: "transparent",
      current: "currentColor",
      void: "#000000",
      surface: "#080000",
      blood: "#760D18",
      crimson: "#D62F32",
      ember: "#F07835",
      gold: "#F5C76B",
      ivory: "#F5EEE5",
    },
    fontFamily: {
      sans: ['"IBM Plex Sans"', "system-ui", "sans-serif"],
      mono: ['"IBM Plex Mono"', "ui-monospace", "monospace"],
    },
    borderRadius: { none: "0", full: "9999px" },
    extend: {},
  },
  plugins: [],
};
