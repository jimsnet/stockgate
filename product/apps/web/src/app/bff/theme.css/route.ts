import { themeCssHandler } from "@/lib/handlers";
import { run } from "@/lib/route";

export const dynamic = "force-dynamic";

export const GET = (request: Request) => run((deps) => themeCssHandler(request, deps));
