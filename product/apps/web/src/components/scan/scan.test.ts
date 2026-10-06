import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "@/lib/api";
import { parseValue, payload } from "./parse";

const apiMock = vi.hoisted(() => vi.fn());
vi.mock("@/lib/api", async (original) => ({ ...(await original<typeof import("@/lib/api")>()), api: apiMock }));

const { ENDPOINT, isTransient, send } = await import("./queue");

describe("parseValue", () => {
  it("reads the target and code of a label payload", () => {
    expect(parseValue("wms://item/P-000001")).toEqual({ code: "P-000001", target: "item" });
    expect(parseValue("acme+x.y://sku/SKU.01")).toEqual({ code: "SKU.01", target: "sku" });
    expect(parseValue("  wms://store/MAIN/A-01 \n")).toEqual({ code: "MAIN/A-01", target: "store" });
  });

  it("treats a bare value as a code with no stated target", () => {
    expect(parseValue("P-000001")).toEqual({ code: "P-000001", target: null });
    expect(parseValue(" 4006381333931 ")).toEqual({ code: "4006381333931", target: null });
    expect(parseValue("sku/ABC")).toEqual({ code: "sku/ABC", target: null });
  });

  it("keeps an unknown target as part of the code", () => {
    expect(parseValue("wms://pallet/7")).toEqual({ code: "pallet/7", target: null });
  });

  it("rejects text that cannot be a code", () => {
    expect(parseValue("")).toBeNull();
    expect(parseValue("not a code")).toBeNull();
    expect(parseValue("-leading-dash")).toBeNull();
    expect(parseValue("wms://item/bad code")).toBeNull();
    expect(parseValue("x".repeat(101))).toBeNull();
    expect(parseValue("<script>")).toBeNull();
  });

  it("round-trips the payload a label carries", () => {
    const text = payload("wms://", "item", "P-42");
    expect(text).toBe("wms://item/P-42");
    expect(parseValue(text)).toEqual({ code: "P-42", target: "item" });
  });
});

describe("offline scan queue", () => {
  beforeEach(() => apiMock.mockReset());

  it("retries only failures that are not a refusal of the scan", () => {
    expect(isTransient(new TypeError("Failed to fetch"))).toBe(true);
    expect(isTransient(new ApiError(0, "NETWORK"))).toBe(true);
    expect(isTransient(new ApiError(408, "TIMEOUT"))).toBe(true);
    expect(isTransient(new ApiError(429, "RATE_LIMITED"))).toBe(true);
    expect(isTransient(new ApiError(503, "UNAVAILABLE"))).toBe(true);
    expect(isTransient(new ApiError(409, "LINE_ALREADY_DECIDED"))).toBe(false);
    expect(isTransient(new ApiError(422, "VALIDATION_ERROR"))).toBe(false);
    expect(isTransient(new ApiError(403, "FORBIDDEN"))).toBe(false);
  });

  it("sends each scan with its own idempotency key", async () => {
    apiMock.mockResolvedValue({ ok: true });
    await send("pick", { issue_id: "i", code: "P-1" }, "scan-123");
    expect(apiMock).toHaveBeenCalledWith(ENDPOINT.pick, {
      method: "POST",
      body: { issue_id: "i", code: "P-1" },
      headers: { "idempotency-key": "scan-123" },
    });
  });

  it("maps every scan action to a workflow scan endpoint", () => {
    for (const path of Object.values(ENDPOINT)) expect(path).toMatch(/^workflow\/v1\/scan\/[a-z-]+$/);
  });
});
