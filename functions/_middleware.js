// Runs before every request on the bad4buckingham Pages project.
//  1. www.bad4buckingham.com -> bad4buckingham.com (one canonical host).
//  2. Files too big for Pages (>25 MiB, i.e. the RTKR records PDF) are stored as
//     byte-exact pieces under /_split/ (see tools/staticize.py split_large); this joins
//     them back and serves the original file at its original URL.
let manifest = null;

export async function onRequest(ctx) {
  const url = new URL(ctx.request.url);
  if (url.hostname === "www.bad4buckingham.com") {
    url.hostname = "bad4buckingham.com";
    return Response.redirect(url.toString(), 301);
  }
  if (url.pathname.startsWith("/_split/")) return new Response("not found", { status: 404 });

  if (ctx.request.method === "GET" || ctx.request.method === "HEAD") {
    if (!manifest) {
      const r = await ctx.env.ASSETS.fetch(new URL("/_split/manifest.json", url).toString());
      manifest = r.ok ? await r.json() : {};
    }
    const entry = manifest[decodeURIComponent(url.pathname)];
    if (entry) {
      const headers = {
        "content-type": url.pathname.endsWith(".pdf") ? "application/pdf" : "application/octet-stream",
        "content-length": String(entry.size),
        "cache-control": "public, max-age=86400",
        "x-content-type-options": "nosniff",
      };
      if (ctx.request.method === "HEAD") return new Response(null, { headers });
      const { readable, writable } = new FixedLengthStream(entry.size);
      ctx.waitUntil((async () => {
        for (const part of entry.parts) {
          const r = await ctx.env.ASSETS.fetch(new URL(part, url).toString());
          if (!r.ok) throw new Error(`missing piece ${part}: ${r.status}`);
          await r.body.pipeTo(writable, { preventClose: true });
        }
        await writable.close();
      })());
      return new Response(readable, { headers });
    }
  }
  return ctx.next();
}
