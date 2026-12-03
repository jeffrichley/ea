import type { ReactNode } from "react";
import { expect } from "storybook/test";
import preview from "../../.storybook/preview";

// A view onto tokens.css, for checking the look against the prototype by eye.

const surfaces = [
  "bg",
  "panel",
  "surface-sunken",
  "surface",
  "surface-raised",
  "surface-overlay",
  "surface-hover",
  "surface-selected",
  "line",
  "line-strong",
  "line-accent",
];
const text = [
  "text",
  "text-soft",
  "text-mute",
  "text-dim",
  "accent",
  "accent-soft",
  "accent-ink",
];
const states = [
  "accent",
  "accent-strong",
  "warning",
  "success",
  "danger",
  "busy",
];
const gradients = ["primary", "lead", "field", "highlight", "progress", "you"];
const agents = ["violet", "coral", "teal", "lime", "gold"];
const sizes = [
  "2xs",
  "xs",
  "sm",
  "md",
  "base",
  "lg",
  "xl",
  "2xl",
  "3xl",
  "display",
];
const spaces = ["1", "2", "3", "4", "5", "6", "8", "10", "14"];
const radii = ["xs", "sm", "md", "lg", "xl", "full"];
const shadows = ["primary", "lead", "field", "pop", "toast"];

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section style={{ marginBottom: "var(--space-8)" }}>
      <h2 style={{ fontSize: "var(--text-lg)", margin: "0 0 var(--space-3)" }}>
        {title}
      </h2>
      <div style={{ display: "flex", flexWrap: "wrap", gap: "var(--space-3)" }}>
        {children}
      </div>
    </section>
  );
}

function Swatch({ name, background }: { name: string; background: string }) {
  return (
    <figure style={{ margin: 0, width: 120 }}>
      <div
        style={{
          height: 56,
          borderRadius: "var(--radius-md)",
          border: "1px solid var(--color-line-strong)",
          background,
        }}
      />
      <figcaption
        style={{
          fontSize: "var(--text-xs)",
          color: "var(--color-text-mute)",
          marginTop: 6,
        }}
      >
        {name}
      </figcaption>
    </figure>
  );
}

const meta = preview.meta({
  title: "Foundations/Tokens",
  parameters: { layout: "padded" },
});

export const Colour = meta.story({
  render: () => (
    <>
      <Section title="Surfaces and lines">
        {surfaces.map((n) => (
          <Swatch
            key={n}
            name={`--color-${n}`}
            background={`var(--color-${n})`}
          />
        ))}
      </Section>
      <Section title="Text on the page">
        {text.map((n) => (
          <p
            key={n}
            style={{ margin: 0, width: 160, color: `var(--color-${n})` }}
          >
            --color-{n}
          </p>
        ))}
      </Section>
      <Section title="States">
        {states.map((n) => (
          <Swatch
            key={n}
            name={`--color-${n}`}
            background={`var(--color-${n})`}
          />
        ))}
      </Section>
      <Section title="Gradients">
        {gradients.map((n) => (
          <Swatch
            key={n}
            name={`--gradient-${n}`}
            background={`var(--gradient-${n})`}
          />
        ))}
      </Section>
      <Section title="Agent palettes">
        {agents.map((n) => (
          <Swatch
            key={n}
            name={`--agent-${n}-1…3`}
            background={`linear-gradient(90deg, var(--agent-${n}-1), var(--agent-${n}-2), var(--agent-${n}-3))`}
          />
        ))}
      </Section>
    </>
  ),
  play: async ({ canvas }) => {
    await expect(canvas.getByText("--color-text-dim")).toBeVisible();
  },
});

export const Type = meta.story({
  render: () => (
    <>
      <Section title="Families">
        <p style={{ margin: 0, fontFamily: "var(--font-sans)" }}>
          Inter Tight, the voice of ea
        </p>
        <p
          style={{
            margin: 0,
            fontFamily: "var(--font-serif)",
            fontStyle: "italic",
            fontSize: "var(--text-2xl)",
          }}
        >
          Instrument Serif, for emphasis
        </p>
        <p style={{ margin: 0, fontFamily: "var(--font-mono)" }}>
          JetBrains Mono · 4:06 pm
        </p>
      </Section>
      <section>
        {sizes.map((n) => (
          <p
            key={n}
            style={{
              margin: "0 0 var(--space-2)",
              fontSize: `var(--text-${n})`,
              lineHeight: "var(--leading-tight)",
            }}
          >
            --text-{n} · Four things need you today
          </p>
        ))}
      </section>
    </>
  ),
});

export const SpaceRadiusElevation = meta.story({
  render: () => (
    <>
      <Section title="Spacing">
        {spaces.map((n) => (
          <figure key={n} style={{ margin: 0 }}>
            <div
              style={{
                width: `var(--space-${n})`,
                height: 24,
                background: "var(--color-accent-strong)",
              }}
            />
            <figcaption
              style={{
                fontSize: "var(--text-xs)",
                color: "var(--color-text-mute)",
              }}
            >
              --space-{n}
            </figcaption>
          </figure>
        ))}
      </Section>
      <Section title="Radii">
        {radii.map((n) => (
          <figure key={n} style={{ margin: 0 }}>
            <div
              style={{
                width: 64,
                height: 64,
                borderRadius: `var(--radius-${n})`,
                background: "var(--color-surface-raised)",
                border: "1px solid var(--color-line-strong)",
              }}
            />
            <figcaption
              style={{
                fontSize: "var(--text-xs)",
                color: "var(--color-text-mute)",
              }}
            >
              --radius-{n}
            </figcaption>
          </figure>
        ))}
      </Section>
      <Section title="Elevation">
        {shadows.map((n) => (
          <figure
            key={n}
            style={{ margin: "0 var(--space-4) var(--space-8) 0" }}
          >
            <div
              style={{
                width: 120,
                height: 64,
                borderRadius: "var(--radius-lg)",
                background: "var(--color-surface)",
                boxShadow: `var(--shadow-${n})`,
              }}
            />
            <figcaption
              style={{
                fontSize: "var(--text-xs)",
                color: "var(--color-text-mute)",
                marginTop: 6,
              }}
            >
              --shadow-{n}
            </figcaption>
          </figure>
        ))}
      </Section>
    </>
  ),
});
