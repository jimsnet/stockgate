import { describe, expect, it } from "vitest";
import type { Sku } from "../catalog/types";
import { expirySplit, newGroup, splitBody, unitCount, type ExpiryFields } from "./ExpirySplit";

const sku = (tracking_mode: string, serialize_on: "receive" | "demand" | null = null) => ({ tracking_mode, serialize_on }) as unknown as Sku;
const line = (patch: Partial<ExpiryFields>): ExpiryFields => ({ quantity: "3", manufacture_date: "", expiry_date: "", groups: [], unit_expiry: [], ...patch });

describe("expirySplit", () => {
  it("splits packs into groups for expiry-group SKUs and SKUs serialized on demand", () => {
    expect(expirySplit(sku("expiry_group"))).toBe("groups");
    expect(expirySplit(sku("serialized_item", "demand"))).toBe("groups");
    expect(expirySplit(sku("serialized_item", "receive"))).toBe("units");
    expect(expirySplit(sku("lot_quantity"))).toBeNull();
  });

  it("keeps what a line has until its SKU is known", () => {
    expect(expirySplit(null, line({ groups: [newGroup("1")] }))).toBe("groups");
    expect(expirySplit(null, line({ unit_expiry: ["2027-01-01"] }))).toBe("units");
    expect(expirySplit(null, line({}))).toBeNull();
  });
});

describe("splitBody", () => {
  it("sends groups with a quantity, a blank expiry meaning the line's", () => {
    const body = splitBody("groups", line({ groups: [newGroup("2", "2027-01-01"), newGroup("1"), newGroup("")] }));
    expect(body).toEqual({ groups: [{ quantity: "2", expiry_date: "2027-01-01" }, { quantity: "1", expiry_date: null }], unit_expiry: null });
  });

  it("sends one entry per unit, sized to the quantity", () => {
    expect(splitBody("units", line({ unit_expiry: ["", "2027-02-01", "2027-03-01", "2027-04-01"] })).unit_expiry).toEqual([null, "2027-02-01", "2027-03-01"]);
    expect(splitBody("units", line({ quantity: "4", unit_expiry: ["2027-02-01"] })).unit_expiry).toEqual(["2027-02-01", null, null, null]);
  });

  it("sends nothing when no unit has its own date or the split does not apply", () => {
    expect(splitBody("units", line({ unit_expiry: ["", ""] }))).toEqual({ groups: null, unit_expiry: null });
    expect(splitBody(null, line({ groups: [newGroup("3")], unit_expiry: ["2027-01-01"] }))).toEqual({ groups: null, unit_expiry: null });
  });
});

describe("unitCount", () => {
  it("lists whole quantities up to the limit only", () => {
    expect(unitCount("5")).toBe(5);
    expect(unitCount("2.5")).toBeNull();
    expect(unitCount("0")).toBeNull();
    expect(unitCount("201")).toBeNull();
  });
});
