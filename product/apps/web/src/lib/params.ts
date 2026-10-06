import { notFound } from "next/navigation";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export function isUuid(value: string): boolean {
  return UUID.test(value);
}

/** A document id from the URL ("new" or a UUID); anything else is a 404 before it reaches an API path. */
export async function documentId(params: Promise<{ id: string }>): Promise<string> {
  const { id } = await params;
  if (id !== "new" && !isUuid(id)) notFound();
  return id.toLowerCase();
}

/** A query parameter as a single string (the first one when repeated). */
export function one(value: string | string[] | undefined): string | null {
  const first = Array.isArray(value) ? value[0] : value;
  return first === undefined || first === "" ? null : first;
}
