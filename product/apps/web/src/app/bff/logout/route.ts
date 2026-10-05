import { logoutHandler } from "@/lib/handlers";
import { run } from "@/lib/route";

export const dynamic = "force-dynamic";

export const POST = (request: Request) => run((deps) => logoutHandler(request, deps));
