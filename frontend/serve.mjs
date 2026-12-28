/**
 * Serves the built interface and nothing else. The files are read once at
 * start, so a request can only ever name one of them.
 */
import { readFileSync, readdirSync } from "node:fs";
import { createServer } from "node:http";
import { extname, join, relative, sep } from "node:path";
import { gzipSync } from "node:zlib";

const ROOT = new URL("./dist/", import.meta.url);
const PORT = Number(process.env.PORT ?? 4173);
const API = process.env.API_ORIGIN ?? "http://127.0.0.1:18080";
const ADDRESS = "127.0.0.1";
const TYPES = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".woff2": "font/woff2",
  ".woff": "font/woff",
  ".svg": "image/svg+xml",
};
const HEADERS = {
  // Inline styles are needed by the 3D canvas and the diagram library.
  "Content-Security-Policy": [
    "default-src 'none'",
    "script-src 'self'",
    "style-src 'self' 'unsafe-inline'",
    "font-src 'self' data:",
    "img-src 'self' data: blob:",
    `connect-src ${API}`,
    "base-uri 'none'",
    "form-action 'none'",
    "frame-ancestors 'none'",
  ].join("; "),
  "X-Content-Type-Options": "nosniff",
  "X-Frame-Options": "DENY",
  "Referrer-Policy": "no-referrer",
  "Cross-Origin-Opener-Policy": "same-origin",
  "Cross-Origin-Resource-Policy": "same-origin",
  Vary: "Accept-Encoding",
};

const root = ROOT.pathname;
const files = new Map(
  readdirSync(root, { recursive: true, withFileTypes: true })
    .filter((entry) => entry.isFile())
    .map((entry) => {
      const path = join(entry.parentPath, entry.name);
      const body = readFileSync(path);
      const url = `/${relative(root, path).split(sep).join("/")}`;
      return [url, { body, zipped: gzipSync(body), type: TYPES[extname(path)] ?? "application/octet-stream" }];
    }),
);
const index = files.get("/index.html");
if (!index) throw new Error("dist/index.html is missing. Build the interface first.");

const server = createServer((request, response) => {
  const reply = (status, headers = {}, body = "") => {
    response.writeHead(status, { ...HEADERS, ...headers });
    response.end(request.method === "HEAD" ? undefined : body);
  };
  // A page elsewhere that points its own name at this machine still sends that name.
  const [, name, port] = /^(.*?)(:\d+)?$/.exec(request.headers.host ?? "");
  if (name.toLowerCase() === "localhost" && request.url?.startsWith("/")) {
    // Browsers try ::1 for localhost first, where another program could be
    // listening. A session is never kept under a name that may lead there, and
    // one an earlier version left there is cleared.
    return reply(307, {
      Location: `http://${ADDRESS}${port ?? ""}${request.url}`,
      "Clear-Site-Data": '"storage"',
      "Cache-Control": "no-store",
    });
  }
  if (name !== ADDRESS) return reply(421);
  if (request.method !== "GET" && request.method !== "HEAD") return reply(405, { Allow: "GET, HEAD" });
  const path = (request.url ?? "/").split("?")[0];
  // Any address without a file extension is a page of the application.
  const file = files.get(path) ?? (extname(path) ? undefined : index);
  if (!file) return reply(404);
  const zip = /\bgzip\b/.test(request.headers["accept-encoding"] ?? "");
  reply(
    200,
    {
      "Content-Type": file.type,
      // File names under assets change with their contents.
      "Cache-Control": path.startsWith("/assets/") ? "public, max-age=31536000, immutable" : "no-cache",
      ...(zip && { "Content-Encoding": "gzip" }),
    },
    zip ? file.zipped : file.body,
  );
});
server.listen(PORT, () => console.log(`Interface on port ${PORT}, ${files.size} files`));
for (const signal of ["SIGINT", "SIGTERM"]) process.on(signal, () => server.close(() => process.exit(0)));
