import fs from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { CLIENT_NAMESPACES, clientMessages } from "./client";

const SRC = path.resolve(__dirname, "..");

function sources(dir: string): string[] {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const file = path.join(dir, entry.name);
    if (entry.isDirectory()) return sources(file);
    return /\.tsx?$/.test(entry.name) && !/\.test\./.test(entry.name) ? [file] : [];
  });
}

describe("client messages", () => {
  it("sends every namespace a client component reads", () => {
    const missing: string[] = [];
    for (const file of sources(SRC)) {
      const text = fs.readFileSync(file, "utf8");
      if (!/^["']use client["']/m.test(text)) continue;
      for (const m of text.matchAll(/useTranslations\(\s*"([^"]+)"\s*\)/g)) {
        const root = m[1]!.split(".")[0]!;
        if (!(CLIENT_NAMESPACES as readonly string[]).includes(root)) {
          missing.push(`${path.relative(SRC, file)}: ${m[1]}`);
        }
      }
    }
    expect(missing).toEqual([]);
  });

  it("sends only those namespaces", () => {
    expect(Object.keys(clientMessages({ ops: {}, nav: {}, brand: {} })).sort()).toEqual([...CLIENT_NAMESPACES].sort());
  });
});
