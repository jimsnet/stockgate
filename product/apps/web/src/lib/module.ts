import type { Metadata } from "next";
import { getTranslations } from "next-intl/server";
import { canAccess, moduleById, type ModuleId } from "./nav";
import { requireUser } from "./server";
import type { SessionUser } from "./session";

/** Signed-in user plus whether their roles include the module (pages render NoAccess when not). */
export async function loadModule(id: ModuleId): Promise<{ user: SessionUser; allowed: boolean }> {
  const user = await requireUser();
  const def = moduleById(id);
  return { user, allowed: def !== undefined && canAccess(def, user.roles) };
}

export async function moduleMetadata(id: ModuleId, section?: string): Promise<Metadata> {
  const t = await getTranslations();
  const title = t(`nav.${id}`);
  return { title: section ? `${t(section as never)} · ${title}` : title };
}
