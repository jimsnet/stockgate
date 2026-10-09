"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";
import { formatAddress } from "../catalog/commercial";
import type { Address } from "../catalog/types";
import { useLoad } from "../ops/data";
import type { CommerceProfile, PartySnapshot } from "./types";

/** A document laid out for A4 paper: only `.print-doc` is printed (see commerce.css). */
export function PrintFrame({ back, title, children }: { back: { href: string; label: string }; title: string; children: React.ReactNode }) {
  const t = useTranslations("commerce.print");
  return (
    <>
      <div className="toolbar no-print">
        <Link href={back.href} className="link doc-back">
          <span aria-hidden="true">←</span> {back.label}
        </Link>
        <div className="toolbar-spacer" />
        <button type="button" className="button button-primary" onClick={() => window.print()}>
          {t("print")}
        </button>
      </div>
      <article className="print-doc" aria-label={title}>
        {children}
      </article>
    </>
  );
}

/** The tenant's legal name (Settings → commerce) or company name. */
export function useCompany(): CommerceProfile | null {
  return useLoad<CommerceProfile>("commerce/v1/profile").data;
}

export function PartyBlock({ heading, party, address, taxLabel }: { heading: string; party: PartySnapshot | { name: string; code?: string; tax_id: string | null }; address?: Address | null; taxLabel: string }) {
  return (
    <section className="print-party">
      <h3 className="print-label">{heading}</h3>
      <p className="print-party-name">{party.name}</p>
      {address ? <p>{formatAddress(address)}</p> : null}
      {party.tax_id ? (
        <p>
          {taxLabel}: <span className="code">{party.tax_id}</span>
        </p>
      ) : null}
    </section>
  );
}
