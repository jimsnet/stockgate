// @vitest-environment jsdom
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { QrSvg } from "./QrSvg";

describe("QrSvg", () => {
  it("draws the code as one path inside a labelled image with a quiet zone", () => {
    render(<QrSvg value="wms://item/P-000001" label="QR P-000001" />);
    const svg = screen.getByRole("img", { name: "QR P-000001" });
    const [, , width, height] = svg.getAttribute("viewBox")!.split(" ").map(Number);
    expect(width).toBe(height);
    // version 2 (25 modules) at error correction M, plus 4 quiet modules on each side
    expect(width).toBe(33);
    const path = svg.querySelector("path")!.getAttribute("d")!;
    expect(path).toMatch(/^(M\d+ \d+h1v1h-1z)+$/);
    expect(path).not.toMatch(/M[0-3] /);
  });

  it("never turns the value into markup", () => {
    const { container } = render(<QrSvg value={'"><script>alert(1)</script>'} label="x" />);
    expect(container.querySelector("script")).toBeNull();
    expect(container.innerHTML).not.toContain("alert");
  });
});
