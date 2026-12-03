import { defineMain } from "@storybook/react-vite/node";

// The component gallery: dev-only, never part of the PWA's build (`vite build`
// bundles from index.html and never reaches a story).
export default defineMain({
  framework: "@storybook/react-vite",
  stories: ["../src/**/*.stories.tsx"],
  addons: ["@storybook/addon-a11y", "@storybook/addon-vitest"],
});
