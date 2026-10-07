import { cookies, headers } from "next/headers";
import { redirect } from "next/navigation";
import { cache } from "react";
import { readSession, type CookieStore } from "./auth";
import { loadBootstrap, type BootstrapResult } from "./bootstrap";
import { getConfig } from "./config";
import { DEFAULT_LOCALE, LOCALE_COOKIE, isLocale, type Locale } from "./locales";
import { resolvePublicOrigin, type PublicOrigin } from "./origin";
import { toUser, type SessionUser } from "./session";
import { safeReturnTo } from "./oidc";
import {
  FACILITY_COOKIE,
  LOGIN_PATH,
  MAX_FACILITY_SELECTION,
  NAV_COOKIE,
  NAV_GROUPS,
  NAV_GROUPS_COOKIE,
  NONCE_HEADER,
  PATH_HEADER,
  THEME_COOKIE,
  THEME_ID,
} from "./constants";

export { NAV_COOKIE, NONCE_HEADER, PATH_HEADER };

export const getOrigin = cache(async (): Promise<PublicOrigin> => {
  const config = await getConfig();
  return resolvePublicOrigin(await headers(), config.publicHosts);
});

export const getBootstrap = cache(async (): Promise<BootstrapResult> => {
  const [config, origin] = await Promise.all([getConfig(), getOrigin()]);
  return loadBootstrap(config, origin);
});

export const getLocale = cache(async (): Promise<Locale> => {
  const { data } = await getBootstrap();
  const chosen = (await cookies()).get(LOCALE_COOKIE)?.value;
  if (isLocale(chosen) && data.enabledLocales.includes(chosen)) return chosen;
  return data.defaultLocale ?? DEFAULT_LOCALE;
});

/** Server components cannot set cookies, so they get a read-only view of the session cookies. */
async function readonlyStore(): Promise<CookieStore> {
  const jar = await cookies();
  return {
    getAll: () => jar.getAll().map(({ name, value }) => ({ name, value })),
    get: (name) => {
      const found = jar.get(name);
      return found ? { value: found.value } : undefined;
    },
    set: () => undefined,
  };
}

export const getSessionUser = cache(async (): Promise<SessionUser | null> => {
  const config = await getConfig();
  const session = await readSession(await readonlyStore(), config);
  return session ? toUser(session) : null;
});

/** For pages behind sign-in. The middleware only checks that a session cookie exists; this checks it is valid. */
export async function requireUser(): Promise<SessionUser> {
  const user = await getSessionUser();
  if (user) return user;
  const path = safeReturnTo((await headers()).get(PATH_HEADER));
  redirect(`${LOGIN_PATH}?return_to=${encodeURIComponent(path)}`);
}

export async function getNavCollapsed(): Promise<boolean> {
  return (await cookies()).get(NAV_COOKIE)?.value === "collapsed";
}

/** The sidebar sections the user folded. */
export async function getFoldedNavGroups(): Promise<string[]> {
  const value = (await cookies()).get(NAV_GROUPS_COOKIE)?.value;
  return value && NAV_GROUPS.test(value) ? value.split(",") : [];
}

/** The theme the user picked ("default" when none); the stylesheet route checks it still exists. */
export async function getThemeChoice(): Promise<string> {
  const chosen = (await cookies()).get(THEME_COOKIE)?.value;
  return chosen && THEME_ID.test(chosen) ? chosen : "default";
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** Facilities chosen in the top bar; anything that is not a facility id is ignored. */
export async function getFacilitySelection(): Promise<string[]> {
  const raw = (await cookies()).get(FACILITY_COOKIE)?.value ?? "";
  const ids = raw.replace(/%2C/gi, ",").split(",").filter((id) => UUID.test(id));
  return [...new Set(ids)].slice(0, MAX_FACILITY_SELECTION);
}
