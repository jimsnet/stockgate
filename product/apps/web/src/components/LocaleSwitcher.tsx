"use client";

import { useRouter } from "next/navigation";
import { useState, useTransition } from "react";

interface Props {
  current: string;
  label: string;
  options: { code: string; name: string; dir: "ltr" | "rtl" }[];
}

/** Native select: accessible by default, large touch target, and works the same in RTL. */
export function LocaleSwitcher({ current, label, options }: Props) {
  const router = useRouter();
  const [pending, startTransition] = useTransition();
  const [failed, setFailed] = useState(false);

  async function change(locale: string) {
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

  return (
    <label className="field-inline">
      <span className="visually-hidden">{label}</span>
      <select
        className="select"
        value={current}
        aria-label={label}
        aria-invalid={failed || undefined}
        disabled={pending}
        onChange={(event) => void change(event.target.value)}
      >
        {options.map((o) => (
          <option key={o.code} value={o.code} lang={o.code} dir={o.dir}>
            {o.name}
          </option>
        ))}
      </select>
    </label>
  );
}
