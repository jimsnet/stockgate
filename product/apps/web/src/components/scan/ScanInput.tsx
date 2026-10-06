"use client";

import { useTranslations } from "next-intl";
import { useId, useRef, useState } from "react";
import { useCamera } from "./camera";

interface Props {
  label: string;
  hint?: string;
  /** called with the scanned or typed text; the box clears and keeps focus for the next scan */
  onScan: (value: string) => void | Promise<void>;
  busy?: boolean;
  disabled?: boolean;
  className?: string;
}

/**
 * A box for a handheld scanner (it types the code and presses Enter) with an optional camera. Not a form of
 * its own, so it can sit inside a document's form.
 */
export function ScanInput({ label, hint, onScan, busy = false, disabled = false, className }: Props) {
  const t = useTranslations("scan");
  const id = useId();
  const inputRef = useRef<HTMLInputElement>(null);
  const videoRef = useRef<HTMLVideoElement>(null);
  const [value, setValue] = useState("");

  async function submit(raw: string) {
    const text = raw.trim();
    if (!text || disabled) return;
    setValue("");
    try {
      await onScan(text);
    } finally {
      inputRef.current?.focus();
    }
  }

  const camera = useCamera(videoRef, (scanned) => void submit(scanned));
  const cameraOn = camera.state === "on" || camera.state === "starting";

  return (
    <div className={`scan-input ${className ?? ""}`}>
      <label htmlFor={id} className="field-label">
        {label}
      </label>
      <div className="scan-row">
        <input
          id={id}
          ref={inputRef}
          className="input input-code scan-field"
          autoComplete="off"
          autoCapitalize="off"
          spellCheck={false}
          enterKeyHint="go"
          maxLength={512}
          value={value}
          disabled={disabled}
          aria-describedby={hint ? `${id}-hint` : undefined}
          onChange={(e) => setValue(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              void submit(value);
            }
          }}
        />
        <button type="button" className="button button-primary" disabled={disabled || busy || !value.trim()} aria-busy={busy || undefined} onClick={() => void submit(value)}>
          {t("go")}
        </button>
        <button
          type="button"
          className="button button-secondary"
          aria-pressed={camera.state === "on"}
          disabled={disabled}
          onClick={() => (cameraOn ? camera.stop() : void camera.start())}
        >
          {camera.state === "on" ? t("cameraOff") : t("cameraOn")}
        </button>
      </div>
      {hint ? (
        <p id={`${id}-hint`} className="field-hint">
          {hint}
        </p>
      ) : null}
      {camera.state === "denied" ? <p className="banner banner-warning">{t("cameraDenied")}</p> : null}
      {camera.state === "unavailable" ? <p className="banner banner-warning">{t("cameraUnavailable")}</p> : null}
      <video ref={videoRef} className="scan-video" hidden={!cameraOn} muted playsInline aria-label={t("cameraView")} />
    </div>
  );
}
