"use client";

import { useRouter } from "next/navigation";
import { useCallback } from "react";

const CONTROLS = "a, button, input, select, textarea, label, summary, [role='button']";

/**
 * Props for a table row that opens its record when clicked anywhere outside its own links and controls.
 * The row must still hold a real link or button for the same record: that is what keyboard and screen-reader
 * users reach, the row click is a pointer shortcut. Selecting text in the row does not open it.
 */
export function rowOpen(open: (newTab: boolean) => void) {
  return {
    className: "row-link",
    onClick: (event: React.MouseEvent<HTMLTableRowElement>) => {
      if ((event.target as Element).closest(CONTROLS)) return;
      if (window.getSelection()?.toString()) return;
      open(event.ctrlKey || event.metaKey);
    },
  };
}

/** Row props that go to a page; Ctrl/⌘-click opens it in a new tab like a link would. */
export function useRowHref() {
  const router = useRouter();
  return useCallback(
    (href: string) => rowOpen((newTab) => (newTab ? window.open(href, "_blank", "noopener") : router.push(href))),
    [router],
  );
}
