import { describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({
  notFound: () => {
    throw new Error("NOT_FOUND");
  },
}));

const { documentId, isUuid, one } = await import("./params");

describe("URL parameters", () => {
  it("accepts a document id that is new or a UUID", async () => {
    expect(await documentId(Promise.resolve({ id: "new" }))).toBe("new");
    expect(await documentId(Promise.resolve({ id: "0B5C3E1A-1111-4A2B-8C3D-9E8F7A6B5C4D" }))).toBe(
      "0b5c3e1a-1111-4a2b-8c3d-9e8f7a6b5c4d",
    );
  });

  it("answers 404 for anything else before it reaches an API path", async () => {
    for (const id of ["", "NEW", "123", "../settings", "0b5c3e1a-1111-4a2b-8c3d-9e8f7a6b5c4d/cancel"]) {
      await expect(documentId(Promise.resolve({ id }))).rejects.toThrow("NOT_FOUND");
    }
    expect(isUuid("0b5c3e1a11114a2b8c3d9e8f7a6b5c4d")).toBe(false);
  });

  it("reads a query parameter as one string", () => {
    expect(one(undefined)).toBeNull();
    expect(one("")).toBeNull();
    expect(one("pick")).toBe("pick");
    expect(one(["qc", "pick"])).toBe("qc");
  });
});
