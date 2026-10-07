"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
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

export function NavList({ items, label, onNavigate }: { items: NavItem[]; label: string; onNavigate?: () => void }) {
  const pathname = usePathname();
  const link = (item: NavItem) => {
    const active = pathname === item.href || pathname.startsWith(`${item.href}/`);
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
        {sections(items).map((section, i) =>
          section.label ? (
            <li key={section.key || i} className="nav-group">
              <span className="nav-group-label">{section.label}</span>
              <ul className="nav-list" aria-label={section.label}>
                {section.items.map(link)}
              </ul>
            </li>
          ) : (
            section.items.map(link)
          ),
        )}
      </ul>
    </nav>
  );
}
