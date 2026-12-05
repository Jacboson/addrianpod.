const CACHE_VERSION = "addrianpod-pyodide-v1";
const FONTS_CACHE = "addrianpod-fonts-v1";

const PRECACHE_URLS = [
  "/",
  "/index.html",
  "/manifest.webmanifest",
  "/static/styles.css",
  "/icon.svg",
  "/apple-touch-icon.png",
  "/pwa-192x192.png",
  "/pwa-512x512.png",
  "/pwa-maskable-512x512.png",
  "/static/images/bg_skate_graffiti_1794974607915.jpg",
  "/static/images/bg_band_stage_1794974609394.jpg",
  "/static/images/bg_y2k_lounge_1794974609923.jpg",
  "/static/vendor/three/build/three.module.js",
  "/static/vendor/three/build/three.core.js",
  "/static/vendor/three/examples/jsm/environments/RoomEnvironment.js",
  "/static/vendor/three/examples/jsm/lights/RectAreaLightUniformsLib.js",
  "/static/vendor/three/examples/jsm/lights/RectAreaLightTexturesLib.js",
  "/static/vendor/pyodide/pyodide.mjs",
  "/static/vendor/pyodide/pyodide.asm.js",
  "/static/vendor/pyodide/pyodide.asm.wasm",
  "/static/vendor/pyodide/pyodide-lock.json",
  "/static/vendor/pyodide/python_stdlib.zip",
  "/python_client/__init__.py",
  "/python_client/interop.py",
  "/python_client/icons.py",
  "/python_client/lcd_renderer.py",
  "/python_client/ipod_scene.py",
  "/python_client/offline_cache.py",
  "/python_client/audio_engine.py",
  "/python_client/main.py"
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(CACHE_VERSION)
      .then((cache) =>
        Promise.allSettled(PRECACHE_URLS.map((url) => cache.add(url)))
      )
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys
            .filter((k) => k !== CACHE_VERSION && k !== FONTS_CACHE)
            .map((k) => caches.delete(k))
        )
      )
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET" || req.headers.has("range")) {
    return;
  }

  const url = new URL(req.url);

  // Cache-first for Google Fonts stylesheets & font files
  if (
    url.origin === "https://fonts.googleapis.com" ||
    url.origin === "https://fonts.gstatic.com"
  ) {
    event.respondWith(
      caches.open(FONTS_CACHE).then(async (cache) => {
        const hit = await cache.match(req);
        if (hit) return hit;
        try {
          const net = await fetch(req);
          if (net && (net.ok || net.type === "opaque")) {
            cache.put(req, net.clone());
          }
          return net;
        } catch {
          return hit || Response.error();
        }
      })
    );
    return;
  }

  // Only handle same-origin non-API GET requests via cache
  if (url.origin !== self.location.origin || url.pathname.startsWith("/api/")) {
    return;
  }

  // Network-first for Python modules and HTML shell so updates arrive immediately while still working offline
  if (
    url.pathname === "/" ||
    url.pathname === "/index.html" ||
    url.pathname.startsWith("/python_client/")
  ) {
    event.respondWith(
      caches.open(CACHE_VERSION).then(async (cache) => {
        try {
          const net = await fetch(req);
          if (net && net.ok) {
            cache.put(req, net.clone());
          }
          return net;
        } catch {
          const hit = await cache.match(req);
          return hit || (await cache.match("/index.html")) || Response.error();
        }
      })
    );
    return;
  }

  // Cache-first for immutable vendor WASM, Three.js, CSS, icons, and panoramic backdrops
  event.respondWith(
    caches.open(CACHE_VERSION).then(async (cache) => {
      const hit = await cache.match(req);
      if (hit) return hit;
      const net = await fetch(req);
      if (net && net.ok) {
        cache.put(req, net.clone());
      }
      return net;
    })
  );
});
