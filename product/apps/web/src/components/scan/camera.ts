"use client";

import { useCallback, useEffect, useRef, useState } from "react";

interface Detected {
  rawValue: string;
}
interface Detector {
  detect(source: CanvasImageSource): Promise<Detected[]>;
}
type DetectorClass = new (options: { formats: string[] }) => Detector;

const FORMATS = ["qr_code", "data_matrix", "code_128", "code_39", "ean_13", "ean_8", "upc_a"];
const INTERVAL_MS = 150;
/** the same code seen again within this time is the same scan (the camera sees it on every frame) */
const REPEAT_MS = 2500;

export type CameraState = "off" | "starting" | "on" | "denied" | "unavailable";

/**
 * Reads codes from the rear camera. Uses the browser's BarcodeDetector where it exists (QR and common 1D
 * codes), otherwise jsQR (QR only, loaded on first use). The camera stops when the page is hidden or closed.
 */
export function useCamera(video: React.RefObject<HTMLVideoElement | null>, onCode: (value: string) => void) {
  const [state, setState] = useState<CameraState>("off");
  const stream = useRef<MediaStream | null>(null);
  const timer = useRef<number | null>(null);
  const last = useRef<{ value: string; at: number } | null>(null);
  const handler = useRef(onCode);
  useEffect(() => {
    handler.current = onCode;
  }, [onCode]);

  const stop = useCallback(() => {
    if (timer.current !== null) window.clearTimeout(timer.current);
    timer.current = null;
    stream.current?.getTracks().forEach((track) => track.stop());
    stream.current = null;
    if (video.current) video.current.srcObject = null;
    setState("off");
  }, [video]);

  const start = useCallback(async () => {
    if (!navigator.mediaDevices?.getUserMedia) {
      setState("unavailable");
      return;
    }
    setState("starting");
    try {
      stream.current = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: { ideal: "environment" }, width: { ideal: 1280 } },
        audio: false,
      });
    } catch (error) {
      setState(error instanceof DOMException && error.name === "NotAllowedError" ? "denied" : "unavailable");
      return;
    }
    const element = video.current;
    if (!element) return stop();
    element.srcObject = stream.current;
    await element.play().catch(() => undefined);
    setState("on");

    const Native = (window as unknown as { BarcodeDetector?: DetectorClass }).BarcodeDetector;
    const detector = Native ? new Native({ formats: FORMATS }) : null;
    const jsqr = detector ? null : (await import("jsqr")).default;
    const canvas = document.createElement("canvas");
    const context = canvas.getContext("2d", { willReadFrequently: true });

    const tick = async () => {
      if (!stream.current || !video.current) return;
      const v = video.current;
      let value: string | null = null;
      try {
        if (v.readyState >= 2) {
          if (detector) {
            value = (await detector.detect(v))[0]?.rawValue ?? null;
          } else if (jsqr && context) {
            const scale = Math.min(1, 640 / (v.videoWidth || 640));
            canvas.width = Math.round(v.videoWidth * scale);
            canvas.height = Math.round(v.videoHeight * scale);
            context.drawImage(v, 0, 0, canvas.width, canvas.height);
            const image = context.getImageData(0, 0, canvas.width, canvas.height);
            value = jsqr(image.data, image.width, image.height, { inversionAttempts: "dontInvert" })?.data ?? null;
          }
        }
      } catch {
        value = null;
      }
      if (value) {
        const now = Date.now();
        if (!last.current || last.current.value !== value || now - last.current.at > REPEAT_MS) handler.current(value);
        last.current = { value, at: now };
      }
      timer.current = window.setTimeout(() => void tick(), INTERVAL_MS);
    };
    void tick();
  }, [video, stop]);

  useEffect(() => {
    const hidden = () => {
      if (document.hidden) stop();
    };
    document.addEventListener("visibilitychange", hidden);
    return () => {
      document.removeEventListener("visibilitychange", hidden);
      stop();
    };
  }, [stop]);

  return { state, start, stop };
}
