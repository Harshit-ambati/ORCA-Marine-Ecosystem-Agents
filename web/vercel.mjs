const originError = "Set ORCA_BACKEND_URL to the Render HTTPS service origin, with no API path.";
const value = process.env.ORCA_BACKEND_URL?.trim();
let backend;
try {
  backend = new URL(value);
} catch {
  throw new Error(originError);
}

if (backend.protocol !== "https:" || backend.pathname !== "/" || backend.search ||
    backend.hash || backend.username || backend.password) {
  throw new Error(originError);
}

export const config = {
  framework: null,
  buildCommand: "mkdir -p public/static && cp index.html public/ && cp app.js styles.css public/static/",
  outputDirectory: "public",
  rewrites: [
    {source: "/api/:path*", destination: backend.origin + "/api/:path*"},
  ],
};
