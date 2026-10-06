"use client";

import { useRouter } from "next/navigation";
import { useId, useRef, useState, useTransition } from "react";
import { Icon } from "./Icon";

interface Props {
  current: string;
  label: string;
  /** announced when the choice could not be saved */
  failedLabel: string;
  options: { code: string; name: string; dir: "ltr" | "rtl" }[];
}

/** Globe button with the language code; the menu names each language in its own script and direction. */
export function LocaleSwitcher({ current, label, failedLabel, options }: Props) {
  const router = useRouter();
  const id = useId();
  const popover = useRef<HTMLDivElement>(null);
  const [pending, startTransition] = useTransition();
  const [failed, setFailed] = useState(false);

  async function change(locale: string) {
    popover.current?.hidePopover?.();
    if (locale === current) return;
    setFailed(false);
    const response = await fetch("/bff/locale", {
      method: "POST",
      headers: { "content-type": "application/json", "x-wms-csrf": "1" },
      body: JSON.stringify({ locale }),
    });
    if (!response.ok) {
      setFailed(true);
      return;
    }
    startTransition(() => router.refresh());
  }

  const name = options.find((o) => o.code === current)?.name ?? current;
  return (
    <div className="locale-switcher">
      <button type="button" className="chip chip-button" popoverTarget={`${id}-languages`} aria-label={`${label}: ${name}`} disabled={pending}>
        <Icon name="globe" size={18} />
        <span className="chip-text">{current.toUpperCase()}</span>
      </button>
      <span role="status" className="visually-hidden">
        {failed ? failedLabel : ""}
      </span>
      <div id={`${id}-languages`} ref={popover} popover="auto" className="popover popover-narrow" role="dialog" aria-label={label}>
        <ul className="menu-list">
          {options.map((o) => (
            <li key={o.code}>
              <button type="button" className="menu-item" lang={o.code} dir={o.dir} aria-pressed={o.code === current} onClick={() => void change(o.code)}>
                <span className="menu-code">{o.code.toUpperCase()}</span>
                <span>{o.name}</span>
              </button>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
