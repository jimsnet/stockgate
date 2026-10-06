// @vitest-environment jsdom
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { codesFromFile, numbered } from "./PrintView";
import { QrSvg } from "./QrSvg";

describe("adding codes", () => {
  it("numbers codes like units split from a pack", () => {
    expect(numbered("P-000001", 1, 3)).toEqual(["P-000001-1", "P-000001-2", "P-000001-3"]);
    expect(numbered("P-1", 5, 4)).toEqual([]);
  });

  it("reads the first column of a file, skipping a header and anything that is not a code", () => {
    const csv = 'code,qty\r\nP-000001,2\n"wms://item/L-20261006-001";x\n\nnot a code!\nU-9\tz\n';
    expect(codesFromFile(csv)).toEqual(["P-000001", "L-20261006-001", "U-9"]);
  });
});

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
