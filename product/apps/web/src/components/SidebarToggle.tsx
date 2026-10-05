"use client";

import { useState } from "react";
import { Icon } from "./Icon";

interface Props {
  initialCollapsed: boolean;
  collapseLabel: string;
  expandLabel: string;
}

/** Collapses the desktop sidebar to an icon rail and remembers the choice in a cookie (read on the server, so no flash). */
export function SidebarToggle({ initialCollapsed, collapseLabel, expandLabel }: Props) {
  const [collapsed, setCollapsed] = useState(initialCollapsed);

  function toggle() {
    const next = !collapsed;
    setCollapsed(next);
    const shell = document.querySelector<HTMLElement>("[data-shell]");
    if (shell) shell.dataset.navCollapsed = String(next);
    const secure = window.location.protocol === "https:" ? "; Secure" : "";
    document.cookie = `wms_nav=${next ? "collapsed" : "expanded"}; Path=/; Max-Age=31536000; SameSite=Lax${secure}`;
  }

  return (
    <button
      type="button"
      className="icon-button sidebar-toggle"
      aria-label={collapsed ? expandLabel : collapseLabel}
      aria-expanded={!collapsed}
      onClick={toggle}
    >
      <span className="toggle-chevron">
        <Icon name="chevron" />
      </span>
    </button>
  );
}
