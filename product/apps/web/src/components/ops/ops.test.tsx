// @vitest-environment jsdom
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NextIntlClientProvider } from "next-intl";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import en from "../../../messages/en.json";
import { editableQty, isQuantity } from "./data";
import { LineEditor, type LineBase } from "./LineEditor";

function Harness({ initial }: { initial: LineBase[] }) {
  const [lines, setLines] = useState(initial);
  return (
    <NextIntlClientProvider locale="en" messages={{ ops: en.ops, catalog: en.catalog }}>
      <LineEditor lines={lines} blank={() => ({ key: "new", sku: null, info: null, quantity: "" })} onChange={(apply) => setLines(apply)} />
      <output data-testid="state">{JSON.stringify(lines.map((l) => [l.quantity, l.info?.base_uom_code ?? null]))}</output>
    </NextIntlClientProvider>
  );
}

describe("quantities", () => {
  it("edits a stored decimal as typed, without rounding", () => {
    expect(editableQty("23.000000")).toBe("23");
    expect(editableQty("0.500000")).toBe("0.5");
    expect(editableQty("123456789012.000001")).toBe("123456789012.000001");
    expect(editableQty("100")).toBe("100");
    expect(isQuantity("0.000000")).toBe(false);
    expect(isQuantity("1.1234567")).toBe(false);
  });
});

describe("LineEditor", () => {
  it("keeps a quantity typed while the item's details are still loading", async () => {
    const pending: ((r: Response) => void)[] = [];
    vi.stubGlobal("fetch", vi.fn(() => new Promise<Response>((resolve) => pending.push(resolve))));
    render(<Harness initial={[{ key: "a", sku: { id: "sku-1", label: "PUMP-100" }, info: null, quantity: "" }]} />);

    await userEvent.type(screen.getByRole("textbox", { name: /Quantity/ }), "2");
    const sku = JSON.stringify({ id: "sku-1", sku_code: "PUMP-100", name: "Pump", base_uom_code: "EA" });
    for (const answer of pending) answer(new Response(sku, { headers: { "content-type": "application/json" } }));

    await waitFor(() => expect(screen.getByTestId("state").textContent).toBe('[["2","EA"]]'));
    vi.unstubAllGlobals();
  });
});
