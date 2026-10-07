"use client";

import { useEffect, useRef } from "react";
import { usePathname } from "next/navigation";
import { Icon } from "./Icon";
import { NavList, type NavItem } from "./NavList";

interface Props {
  items: NavItem[];
  folded: string[];
  navLabel: string;
  openLabel: string;
  closeLabel: string;
  brand: React.ReactNode;
}

/** Drawer for small screens. A modal <dialog> gives focus trapping, Esc to close and inert background. */
export function MobileNav({ items, folded, navLabel, openLabel, closeLabel, brand }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const pathname = usePathname();

  // close after navigating
  useEffect(() => {
    dialog.current?.close();
  }, [pathname]);

  return (
    <>
      <button type="button" className="icon-button mobile-only" aria-label={openLabel} onClick={() => dialog.current?.showModal()}>
        <Icon name="menu" />
      </button>
      <dialog
        ref={dialog}
        className="drawer"
        aria-label={navLabel}
        onClick={(event) => {
          // click on the backdrop (the dialog element itself, outside the panel)
          if (event.target === dialog.current) dialog.current?.close();
        }}
      >
        <div className="drawer-panel">
          <div className="drawer-head">
            {brand}
            <button type="button" className="icon-button" aria-label={closeLabel} onClick={() => dialog.current?.close()}>
              <Icon name="close" />
            </button>
          </div>
          <NavList items={items} label={navLabel} folded={folded} onNavigate={() => dialog.current?.close()} />
        </div>
      </dialog>
    </>
  );
}
