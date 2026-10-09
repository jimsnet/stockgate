import { hkdfSync } from "node:crypto";
import { OpenBao } from "./openbao";

export interface WebConfig {
  env: string;
  realm: string;
  /** Keycloak as seen from this container, e.g. http://keycloak:8080/auth */
  keycloakInternalUrl: string;
  /** Path Keycloak is served under on the public host, e.g. /auth */
  keycloakPublicPath: string;
  clientId: string;
  clientSecret: string;
  /** 32-byte AES key derived from the shared session secret */
  sessionKey: Uint8Array;
  /** Hostnames (no port) this deployment may be reached on */
  publicHosts: string[];
  serviceBaseUrl(service: string): string;
}

export const SERVICES = ["platform", "catalog", "inventory", "workflow", "commerce", "qr", "notification"] as const;
export type ServiceName = (typeof SERVICES)[number];

function required(name: string, env: NodeJS.ProcessEnv): string {
  const value = env[name];
  if (!value) throw new Error(`${name} is not set`);
  return value;
}

export function deriveSessionKey(secret: string): Uint8Array {
  if (secret.length < 16) throw new Error("session secret is too short");
  // HKDF so the cookie key is not the raw secret that other components also see
  return new Uint8Array(hkdfSync("sha256", secret, "wms-web", "session-cookie-v1", 32));
}

interface Loaded {
  clientSecret: string;
  sessionSecret: string;
}

async function loadSecrets(env: NodeJS.ProcessEnv): Promise<Loaded> {
  const wmsEnv = env.WMS_ENV ?? "dev";
  if (env.WEB_SECRETS_FROM_ENV === "true") {
    if (wmsEnv === "prod") throw new Error("WEB_SECRETS_FROM_ENV is not allowed in prod");
    return { clientSecret: required("OIDC_CLIENT_SECRET", env), sessionSecret: required("SESSION_SECRET", env) };
  }
  const bao = new OpenBao({
    addr: env.OPENBAO_ADDR ?? "http://openbao:8200",
    approleDir: env.APPROLE_DIR ?? "/approle",
  });
  const [oidc, app] = await Promise.all([bao.read(wmsEnv, "oidc/web"), bao.read(wmsEnv, "app")]);
  const clientSecret = oidc.client_secret;
  const sessionSecret = app.session_secret;
  if (!clientSecret || !sessionSecret) throw new Error("OpenBao secrets oidc/web or app are incomplete");
  return { clientSecret, sessionSecret };
}

export function parseHosts(raw: string | undefined): string[] {
  return (raw ?? "localhost")
    .split(",")
    .map((h) => h.trim().toLowerCase())
    .filter(Boolean);
}

export async function buildConfig(env: NodeJS.ProcessEnv): Promise<WebConfig> {
  const secrets = await loadSecrets(env);
  const template = env.SERVICE_URL_TEMPLATE ?? "http://svc-{service}:8000";
  return {
    env: env.WMS_ENV ?? "dev",
    realm: env.KEYCLOAK_REALM ?? "wms",
    keycloakInternalUrl: (env.KEYCLOAK_INTERNAL_URL ?? "http://keycloak:8080/auth").replace(/\/$/, ""),
    keycloakPublicPath: env.KEYCLOAK_PUBLIC_PATH ?? "/auth",
    clientId: env.OIDC_CLIENT_ID ?? "wms-web",
    clientSecret: secrets.clientSecret,
    sessionKey: deriveSessionKey(secrets.sessionSecret),
    publicHosts: parseHosts(env.PUBLIC_HOSTS),
    serviceBaseUrl: (service: string) => template.replace("{service}", service),
  };
}

let cached: Promise<WebConfig> | null = null;

/** Process-wide config. A failed load is not cached, so the next request retries (OpenBao may still be starting). */
export function getConfig(): Promise<WebConfig> {
  if (!cached) {
    cached = buildConfig(process.env).catch((error: unknown) => {
      cached = null;
      throw error;
    });
  }
  return cached;
}

/** For tests */
export function resetConfigForTests(): void {
  cached = null;
}
