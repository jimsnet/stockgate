// @vitest-environment jsdom
import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { allActive, usePlaces } from "./data";

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } });

const facility = (n: number) => ({ id: `f${n}`, code: `F-${n}`, name: `Facility ${n}`, path: `F-${String(n).padStart(4, "0")}`, type: "warehouse" });

afterEach(() => vi.unstubAllGlobals());

describe("allActive", () => {
  it("reads every page of a list", async () => {
    const all = Array.from({ length: 450 }, (_, i) => facility(i));
    const fetch = vi.fn(async (url: string) => {
      const q = new URL(url, "http://x").searchParams;
      const offset = Number(q.get("offset"));
      return json({ items: all.slice(offset, offset + 200), total: all.length, limit: 200, offset });
    });
    vi.stubGlobal("fetch", fetch);
    const got = await allActive<{ id: string }>("catalog/v1/facilities", new AbortController().signal);
    expect(got).toHaveLength(450);
    expect(fetch).toHaveBeenCalledTimes(3);
  });
});

function Codes({ ids }: { ids: string[] }) {
  const places = usePlaces();
  return <p>{ids.map((id) => places.facilityCode(id)).join(" ")}</p>;
}

describe("usePlaces", () => {
  it("looks up places the active list does not hold", async () => {
    const fetch = vi.fn(async (url: string) => {
      const q = new URL(url, "http://x").searchParams;
      if (url.includes("catalog/v1/facilities") && q.getAll("id").length > 0) {
        return json({ items: q.getAll("id").filter((id) => id === "old").map(() => ({ ...facility(9), id: "old", code: "OLD-WH" })), total: 1, limit: 200, offset: 0 });
      }
      if (url.includes("catalog/v1/facilities")) return json({ items: [facility(1)], total: 1, limit: 200, offset: 0 });
      return json({ items: [], total: 0, limit: 200, offset: 0 });
    });
    vi.stubGlobal("fetch", fetch);
    render(<Codes ids={["f1", "old", "gone"]} />);
    expect(await screen.findByText("F-1 OLD-WH …")).toBeTruthy();
    const lookups = fetch.mock.calls.filter(([url]) => String(url).includes("id="));
    expect(lookups).toHaveLength(1);
  });
});
