"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";
import { Icon } from "../Icon";
import { useOpsError } from "./data";
import type { Problem } from "./types";
import { DocStatus, ErrorBanner } from "./ui";

interface Props {
  back: { href: string; label: string };
  title: string;
  status?: string;
  waiting?: boolean;
  lastError?: Problem | null;
  actionError?: unknown;
  actions?: React.ReactNode;
  children: React.ReactNode;
}

/** Header, inventory's answer (waiting / refused), the action bar and the body of one document. */
export function DocFrame({ back, title, status, waiting, lastError, actionError, actions, children }: Props) {
  const t = useTranslations("ops.doc");
  const message = useOpsError();
  return (
    <article className="doc">
      <Link href={back.href} className="link doc-back">
        <span aria-hidden="true" className="doc-back-arrow">
          ←
        </span>{" "}
        {back.label}
      </Link>
      <div className="doc-head">
        <h2 className="section-title code">{title}</h2>
        {status ? <DocStatus status={status} /> : null}
        <div className="toolbar-spacer" />
        {actions ? <div className="doc-actions">{actions}</div> : null}
      </div>
      <div aria-live="polite" className="live">
        {waiting ? (
          <p className="banner banner-info" role="status">
            {t("waiting")}
          </p>
        ) : null}
        {lastError && !waiting ? (
          <p className="banner banner-warning" role="alert">
            <Icon name="warning" size={20} />
            <span>
              <strong>{t("refused")}</strong> {message(lastError)}
            </span>
          </p>
        ) : null}
        <ErrorBanner error={actionError} />
      </div>
      {children}
    </article>
  );
}
