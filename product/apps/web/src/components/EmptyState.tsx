import Link from "next/link";
import { Icon } from "./Icon";

interface Props {
  icon?: string;
  title: string;
  body: string;
  action?: { href: string; label: string };
}

/** Every list and module shows one of these instead of a blank area: what is missing, why, and what to do next. */
export function EmptyState({ icon = "empty", title, body, action }: Props) {
  return (
    <section className="empty-state" aria-labelledby="empty-title">
      <div className="empty-icon">
        <Icon name={icon} size={32} />
      </div>
      <h2 id="empty-title" className="empty-title">
        {title}
      </h2>
      <p className="empty-body">{body}</p>
      {action ? (
        <Link href={action.href} className="button button-primary">
          {action.label}
        </Link>
      ) : null}
    </section>
  );
}
