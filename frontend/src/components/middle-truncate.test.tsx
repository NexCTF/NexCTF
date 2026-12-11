import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { MiddleTruncate } from "./middle-truncate";

it("keeps the full string as one accessible text node", () => {
  render(<MiddleTruncate text="challenge-handout.tar.gz" />);
  expect(screen.getByText("challenge-handout.tar.gz")).toBeTruthy();
});

it("pins the tail so the ellipsis lands in the middle", () => {
  const { container } = render(<MiddleTruncate text="abcdefghijkl" tail={4} />);
  const parts = container.querySelectorAll("[aria-hidden='true']");
  expect(Array.from(parts, (p) => p.textContent)).toEqual(["abcdefgh", "ijkl"]);
});

it("never splits an emoji", () => {
  const { container } = render(<MiddleTruncate text="team 👨‍👩‍👧 rocket" tail={8} />);
  const parts = container.querySelectorAll("[aria-hidden='true']");
  expect(Array.from(parts, (p) => p.textContent)).toEqual(["team ", "👨‍👩‍👧 rocket"]);
});

it("renders a short string as a single node", () => {
  const { container } = render(<MiddleTruncate text="pwn" />);
  expect(container.querySelectorAll("span")).toHaveLength(1);
});
