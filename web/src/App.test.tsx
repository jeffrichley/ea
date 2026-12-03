import { render, screen } from "@testing-library/react";
import { expect, test } from "vitest";
import { App } from "./App";

test("the app mounts its shell", () => {
  render(<App />);

  expect(screen.getByRole("main")).toContainElement(
    screen.getByRole("heading", { name: "ea" }),
  );
});
