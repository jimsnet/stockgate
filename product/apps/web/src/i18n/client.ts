/** Message namespaces client components read; only these are sent to the browser. */
export const CLIENT_NAMESPACES = ["errorPage", "shell", "catalog", "settings", "ops", "scan", "print", "table", "commerce"] as const;

export function clientMessages(messages: Record<string, unknown>): Record<string, unknown> {
  return Object.fromEntries(CLIENT_NAMESPACES.map((ns) => [ns, messages[ns]]));
}
