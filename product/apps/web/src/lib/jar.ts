import type { NextResponse } from "next/server";
import type { CookieOptions, CookieStore } from "./auth";

function parseCookieHeader(header: string | null): Map<string, string> {
  const out = new Map<string, string>();
  for (const part of (header ?? "").split(";")) {
    const index = part.indexOf("=");
    if (index < 1) continue;
    const name = part.slice(0, index).trim();
    const value = part.slice(index + 1).trim();
    if (!out.has(name)) out.set(name, value);
  }
  return out;
}

/**
 * Cookies of one request: reads what the browser sent, records what the handler wants to set, and applies
 * the writes to the response explicitly (so behaviour does not depend on framework cookie merging).
 */
export class CookieJar implements CookieStore {
  private readonly values: Map<string, string>;
  private readonly writes = new Map<string, { value: string; options: CookieOptions }>();

  constructor(header: string | null) {
    this.values = parseCookieHeader(header);
  }

  getAll(): { name: string; value: string }[] {
    return [...this.values].map(([name, value]) => ({ name, value }));
  }

  get(name: string): { value: string } | undefined {
    const value = this.values.get(name);
    return value === undefined ? undefined : { value };
  }

  set(name: string, value: string, options: CookieOptions): void {
    this.writes.set(name, { value, options });
    if (value === "" || options.maxAge === 0) this.values.delete(name);
    else this.values.set(name, value);
  }

  applyTo<T extends NextResponse>(response: T): T {
    for (const [name, { value, options }] of this.writes) {
      response.cookies.set(name, value, options);
    }
    return response;
  }
}
