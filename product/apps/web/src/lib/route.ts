import type { NextResponse } from "next/server";
import { getConfig } from "./config";
import type { Deps } from "./handlers";
import { errorResponse } from "./problem";

/** Runs a BFF handler with the process configuration; every failure becomes a problem+json response. */
export async function run(handler: (deps: Deps) => Promise<NextResponse>): Promise<NextResponse> {
  try {
    return await handler({ config: await getConfig() });
  } catch (error) {
    return errorResponse(error);
  }
}
