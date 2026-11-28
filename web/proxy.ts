import { timingSafeEqual } from "node:crypto";
import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";

// HTTP Basic Auth on every route; handoff writes commands, so no anonymous access.
// No `config.matcher` on purpose: adding one would drop auth for server actions.
const deny = () =>
  new NextResponse("Authentication required", { status: 401, headers: { "WWW-Authenticate": 'Basic realm="Homing"' } });

export function proxy(req: NextRequest) {
  // Jury demo: no password, but read-only. Server actions are POST, so every write is refused here.
  if (process.env.DEMO_READONLY === "1") {
    return req.method === "GET" || req.method === "HEAD"
      ? NextResponse.next()
      : new NextResponse("Read-only demo", { status: 405, headers: { Allow: "GET, HEAD" } });
  }
  const password = process.env.WEB_PASSWORD;
  if (!password) return new NextResponse("WEB_PASSWORD is not set", { status: 503 });
  const header = req.headers.get("authorization") ?? "";
  if (!header.startsWith("Basic ")) return deny();
  try {
    const decoded = Buffer.from(header.slice(6), "base64").toString("utf8");
    const given = Buffer.from(decoded.slice(decoded.indexOf(":") + 1));
    const want = Buffer.from(password);
    if (given.length === want.length && timingSafeEqual(given, want)) return NextResponse.next();
  } catch {
    // malformed header falls through to 401
  }
  return deny();
}
