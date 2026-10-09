"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";

/** Services that keep the names of the people who act in them (`GET <service>/v1/people`). */
export type PeopleService = "commerce" | "workflow";

// Documents record user ids; names are looked up once per id and shared by every name on the page.
const names = new Map<string, Promise<string | null>>();
const batches = new Map<PeopleService, { ids: Set<string>; done: Promise<Record<string, string>> }>();

function nameOf(service: PeopleService, id: string): Promise<string | null> {
  const key = `${service}:${id}`;
  let found = names.get(key);
  if (found) return found;
  let batch = batches.get(service);
  if (!batch) {
    const ids = new Set<string>();
    const done = Promise.resolve().then(() => {
      batches.delete(service);
      return api<Record<string, string>>(`${service}/v1/people`, { query: { id: [...ids] } }).catch(() => ({}));
    });
    batch = { ids, done };
    batches.set(service, batch);
  }
  batch.ids.add(id);
  found = batch.done.then((all) => {
    if (typeof all[id] === "string") return all[id];
    names.delete(key);
    return null;
  });
  names.set(key, found);
  return found;
}

/** A user's name in place of the id a document recorded (the id while unknown). */
export function PersonName({ service, id }: { service: PeopleService; id: string | null | undefined }) {
  const [name, setName] = useState<string | null>(null);
  useEffect(() => {
    if (!id) return;
    let live = true;
    void nameOf(service, id).then((n) => live && setName(n));
    return () => {
      live = false;
    };
  }, [service, id]);
  if (!id) return <>—</>;
  return name ? <span title={id}>{name}</span> : <span className="code">{id.length > 12 ? `${id.slice(0, 8)}…` : id}</span>;
}
