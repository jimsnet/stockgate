import Link from "next/link";

interface Props {
  label: string;
  current: string;
  items: { id: string; href: string; label: string }[];
}

/** Section tabs inside a module. Plain links, so each tab has its own URL and works without JavaScript. */
export function SubNav({ label, current, items }: Props) {
  return (
    <nav className="subnav" aria-label={label}>
      <ul className="subnav-list">
        {items.map((item) => (
          <li key={item.id}>
            <Link href={item.href} className="subnav-link" aria-current={item.id === current ? "page" : undefined}>
              {item.label}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}
