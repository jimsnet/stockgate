"use client";

import { useEffect, useId, useRef, useState } from "react";
import { Icon } from "./Icon";

interface Props {
  icon: string;
  /** the button's accessible name, also shown as the tooltip */
  label: string;
  onClick: () => void;
  tone?: "secondary" | "danger";
  disabled?: boolean;
  busy?: boolean;
}

type Tip = { x: number; y: number; below: boolean };

/**
 * A small icon-only button with a tooltip on hover and keyboard focus. The tooltip is fixed to the viewport,
 * so table cells and dialogs that hide their overflow do not cut it off.
 */
export function IconButton({ icon, label, onClick, tone = "secondary", disabled = false, busy = false }: Props) {
  const ref = useRef<HTMLButtonElement>(null);
  const tipId = useId();
  const [tip, setTip] = useState<Tip | null>(null);

  useEffect(() => {
    if (!tip) return;
    const hide = () => setTip(null);
    window.addEventListener("scroll", hide, true);
    window.addEventListener("resize", hide);
    return () => {
      window.removeEventListener("scroll", hide, true);
      window.removeEventListener("resize", hide);
    };
  }, [tip]);

  function show() {
    const box = ref.current?.getBoundingClientRect();
    if (!box) return;
    const below = box.top < 48;
    setTip({ x: box.left + box.width / 2, y: below ? box.bottom + 6 : box.top - 6, below });
  }

  return (
    <button
      ref={ref}
      type="button"
      className={`button button-${tone} button-small button-icon`}
      aria-label={label}
      aria-describedby={tip ? tipId : undefined}
      disabled={disabled || busy}
      aria-busy={busy || undefined}
      onClick={onClick}
      onMouseEnter={show}
      onMouseLeave={() => setTip(null)}
      onFocus={show}
      onBlur={() => setTip(null)}
      onKeyDown={(e) => {
        if (e.key === "Escape") setTip(null);
      }}
    >
      <Icon name={icon} size={18} />
      {tip ? (
        <span id={tipId} role="tooltip" className="tooltip" data-below={tip.below || undefined} style={{ left: tip.x, top: tip.y }}>
          {label}
        </span>
      ) : null}
    </button>
  );
}
