"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useId, useRef, useState } from "react";
import { NAV_GROUPS_COOKIE } from "@/lib/constants";
import { Icon } from "./Icon";

export interface NavItem {
  id: string;
  href: string;
  icon: string;
  label: string;
  /** section key; consecutive items with the same key are listed together */
  group?: string;
  /** section heading; omitted for a section without one */
  groupLabel?: string;
}

interface Section {
  key: string;
  label?: string;
  items: NavItem[];
}

function sections(items: NavItem[]): Section[] {
  const out: Section[] = [];
  for (const item of items) {
    const key = item.group ?? "";
    const last = out[out.length - 1];
    if (last && last.key === key) last.items.push(item);
    else out.push({ key, label: item.groupLabel, items: [item] });
  }
  return out;
}

const FOLD_EVENT = "wms-nav-groups";

function saveFolded(folded: Set<string>) {
  const secure = window.location.protocol === "https:" ? "; Secure" : "";
  const value = [...folded].sort().join(",");
  document.cookie = `${NAV_GROUPS_COOKIE}=${value}; Path=/; Max-Age=${value ? 31536000 : 0}; SameSite=Lax${secure}`;
  window.dispatchEvent(new CustomEvent<string[]>(FOLD_EVENT, { detail: [...folded] }));
}

export function NavList({
  items,
  label,
  onNavigate,
  folded: initialFolded = [],
}: {
  items: NavItem[];
  label: string;
  onNavigate?: () => void;
  /** sections folded when the page was served (kept in a cookie, so they render folded without a flash) */
  folded?: string[];
}) {
  const pathname = usePathname();
  const baseId = useId();
  const isActive = (item: NavItem) => pathname === item.href || pathname.startsWith(`${item.href}/`);
  const current = items.find(isActive)?.group;
  const [folded, setFolded] = useState(() => new Set(initialFolded.filter((key) => key !== current)));
  const foldedRef = useRef(folded);
  foldedRef.current = folded;

  // the sidebar and the drawer each have a list; keep them in step
  useEffect(() => {
    const sync = (event: Event) => setFolded(new Set((event as CustomEvent<string[]>).detail));
    window.addEventListener(FOLD_EVENT, sync);
    return () => window.removeEventListener(FOLD_EVENT, sync);
  }, []);

  // the page was served inside a folded section, which the first render already unfolded
  useEffect(() => {
    if (current && initialFolded.includes(current)) saveFolded(foldedRef.current);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // opening a page inside a folded section unfolds it, so the current page is always visible
  useEffect(() => {
    if (!current || !foldedRef.current.has(current)) return;
    const next = new Set(foldedRef.current);
    next.delete(current);
    setFolded(next);
    saveFolded(next);
  }, [current]);

  function toggle(key: string) {
    const next = new Set(folded);
    if (next.has(key)) next.delete(key);
    else next.add(key);
    setFolded(next);
    saveFolded(next);
  }

  const link = (item: NavItem) => {
    const active = isActive(item);
    return (
      <li key={item.id}>
        <Link
          href={item.href}
          className="nav-link"
          aria-current={active ? "page" : undefined}
          title={item.label}
          onClick={onNavigate}
        >
          <Icon name={item.icon} />
          <span className="nav-label">{item.label}</span>
        </Link>
      </li>
    );
  };
  return (
    <nav aria-label={label}>
      <ul className="nav-list">
        {sections(items).map((section, i) => {
          if (!section.label) return section.items.map(link);
          const open = !folded.has(section.key);
          const listId = `${baseId}-${section.key || i}`;
          return (
            <li key={section.key || i} className="nav-group" data-open={open}>
              <button type="button" className="nav-group-toggle" aria-expanded={open} aria-controls={listId} onClick={() => toggle(section.key)}>
                <span className="nav-group-label">{section.label}</span>
                <span className="nav-group-chevron" aria-hidden="true">
                  <Icon name="chevron" size={16} />
                </span>
              </button>
              <ul id={listId} className="nav-list" aria-label={section.label}>
                {section.items.map(link)}
              </ul>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
