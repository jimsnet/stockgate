import { proxyHandler } from "@/lib/handlers";
import { run } from "@/lib/route";

export const dynamic = "force-dynamic";

interface Context {
  params: Promise<{ service: string; path: string[] }>;
}

async function forward(request: Request, context: Context) {
  const { service, path } = await context.params;
  return run((deps) => proxyHandler(request, service, path, deps));
}

export const GET = forward;
export const POST = forward;
export const PUT = forward;
export const PATCH = forward;
export const DELETE = forward;
