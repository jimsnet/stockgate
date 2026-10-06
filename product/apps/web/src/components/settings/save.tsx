"use client";

import { useTranslations } from "next-intl";
import { useErrorMessage } from "../catalog/FormDialog";
import { Icon } from "../Icon";
import type { BrandingRecord } from "./useBranding";

export type Save = (body: Record<string, unknown>) => Promise<BrandingRecord>;

export interface SaveState {
  busy: boolean;
  saved: boolean;
  error: unknown;
}

export const IDLE: SaveState = { busy: false, saved: false, error: null };

export async function run(setState: (s: SaveState) => void, action: () => Promise<unknown>): Promise<void> {
  setState({ busy: true, saved: false, error: null });
  try {
    await action();
    setState({ busy: false, saved: true, error: null });
  } catch (error) {
    setState({ busy: false, saved: false, error });
  }
}

export function SaveStatus({ state }: { state: SaveState }) {
  const t = useTranslations("settings");
  const message = useErrorMessage();
  return (
    <div aria-live="polite" className="live">
      {state.saved ? (
        <p className="banner banner-info" role="status">
          {t("saved")}
        </p>
      ) : null}
      {state.error ? (
        <p className="banner banner-danger" role="alert">
          <Icon name="warning" size={20} />
          <span>{message(state.error)}</span>
        </p>
      ) : null}
    </div>
  );
}

/** Loading and load-error states shared by the settings pages that edit the branding record. */
export function LoadState({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  const t = useTranslations("settings");
  const message = useErrorMessage();
  if (error) {
    return (
      <div className="banner banner-danger" role="alert">
        <Icon name="warning" size={20} />
        <span>{message(error)}</span>
        <button type="button" className="button button-secondary" onClick={onRetry}>
          {t("retry")}
        </button>
      </div>
    );
  }
  return (
    <p className="loading" role="status" aria-busy="true">
      {t("loading")}
    </p>
  );
}
