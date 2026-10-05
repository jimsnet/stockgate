import { Shell } from "@/components/Shell";
import { requireUser } from "@/lib/server";

export default async function AppLayout({ children }: { children: React.ReactNode }) {
  const user = await requireUser();
  return <Shell user={user}>{children}</Shell>;
}
