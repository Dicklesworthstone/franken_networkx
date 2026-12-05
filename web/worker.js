export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.hostname === "www.franken-networkx.com") {
      url.hostname = "franken-networkx.com";
      return Response.redirect(url.href, 308);
    }
    const response = await env.ASSETS.fetch(request);
    // The engine is content-addressed; serve it with its MIME type so browsers can compile it while it streams.
    if (url.pathname.endsWith(".wasm")) {
      const headers = new Headers(response.headers);
      headers.set("Content-Type", "application/wasm");
      headers.set("Cache-Control", "public, max-age=31536000, immutable");
      return new Response(response.body, { status: response.status, headers });
    }
    return response;
  },
};
