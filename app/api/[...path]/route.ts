import { NextRequest, NextResponse } from "next/server";

export const runtime = "nodejs";
const bridge = process.env.ADLC_API_URL ?? "http://127.0.0.1:8765";

async function proxy(request: NextRequest) {
  // The bridge trusts this proxy, so block other websites from posting through it.
  if (request.method === "POST" && (!request.headers.get("content-type")?.startsWith("application/json") || request.headers.get("sec-fetch-site") === "cross-site")) {
    return NextResponse.json({ error: "Cross-site requests are not allowed." }, { status: 403 });
  }
  const target = `${bridge}${request.nextUrl.pathname}${request.nextUrl.search}`;
  try {
    const response = await fetch(target, {
      method: request.method,
      headers: request.method === "GET" ? undefined : { "content-type": "application/json" },
      body: request.method === "GET" ? undefined : await request.text(),
      cache: "no-store",
      signal: AbortSignal.timeout(20_000),
    });
    return new NextResponse(response.body, { status: response.status, headers: { "content-type": "application/json" } });
  } catch {
    return NextResponse.json({ error: "ADLC Python bridge is unavailable. Start it with python -m adlc.server." }, { status: 502 });
  }
}

export const GET = proxy;
export const POST = proxy;
