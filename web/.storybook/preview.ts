import addonA11y from "@storybook/addon-a11y";
import { definePreview } from "@storybook/react-vite";
import "../src/design/base.css";

// Phone first (prototype round 4 lays out for 390px), desktop beside it.
const viewports = {
  phone: {
    name: "Phone",
    styles: { width: "390px", height: "844px" },
    type: "mobile",
  },
  desktop: {
    name: "Desktop",
    styles: { width: "1440px", height: "900px" },
    type: "desktop",
  },
} as const;

export default definePreview({
  addons: [addonA11y()],
  parameters: {
    layout: "centered",
    viewport: { options: viewports },
    // Every story is a test: an axe violation fails it, in Storybook and `just check`.
    a11y: { test: "error" },
    backgrounds: { disable: true },
  },
  initialGlobals: {
    viewport: { value: "phone", isRotated: false },
  },
});
