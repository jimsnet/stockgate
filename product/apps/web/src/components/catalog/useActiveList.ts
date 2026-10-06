"use client";

import { useEffect, useState } from "react";
import { api, type Paged } from "@/lib/api";

/** Active records of a small reference list (units, kinds, departments) for selects and labels. */
export function useActiveList<T>(resource: string, limit = 200): T[] {
  const [items, setItems] = useState<T[]>([]);
  useEffect(() => {
    const controller = new AbortController();
    api<Paged<T>>(resource, { query: { status: "active", limit }, signal: controller.signal })
      .then((page) => setItems(page.items))
      .catch(() => setItems([])); // the main list shows the error; selects just stay empty
    return () => controller.abort();
  }, [resource, limit]);
  return items;
}
