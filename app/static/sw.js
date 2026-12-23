/* SmartSpend Service Worker
 *
 * SECURITY RULE:
 * Never cache private pages, authenticated HTML, API responses, webhooks, or user data.
 * Only an explicit allowlist of public static shell assets is cached.
 */

const CACHE_NAME = "smartspend-static-v2";
const OFFLINE_URL = "/static/offline.html";

const STATIC_ALLOWLIST = new Set([
    "/static/offline.html",
    "/static/manifest.json",
    "/static/icons/icon-192.png",
    "/static/icons/icon-512.png",
    "/static/icons/icon-maskable-512.png",
    "/static/icons/apple-touch-icon.png",
    "/static/css/style.css",
    "/static/css/landing.css",
]);

function isCacheableStaticRequest(request) {
    if (request.method !== "GET") return false;
    let url;
    try {
        url = new URL(request.url);
    } catch (_err) {
        return false;
    }
    if (url.origin !== self.location.origin) return false;
    // Never cache API, webhooks, or private app routes
    if (!url.pathname.startsWith("/static/")) return false;
    return STATIC_ALLOWLIST.has(url.pathname);
}

self.addEventListener("install", (event) => {
    event.waitUntil(
        caches
            .open(CACHE_NAME)
            .then((cache) => cache.addAll(Array.from(STATIC_ALLOWLIST)))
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
                        .filter((key) => key !== CACHE_NAME)
                        .map((oldKey) => caches.delete(oldKey))
                )
            )
            .then(() => self.clients.claim())
    );
});

self.addEventListener("fetch", (event) => {
    const { request } = event;
    if (request.method !== "GET") return;

    // Navigation requests (HTML pages): always go to the network.
    // Never cache private HTML; only serve the public offline fallback on failure.
    if (request.mode === "navigate") {
        event.respondWith(
            fetch(request).catch(() => caches.match(OFFLINE_URL))
        );
        return;
    }

    // Explicitly cache-first only for the public static allowlist.
    if (isCacheableStaticRequest(request)) {
        const url = new URL(request.url);
        event.respondWith(
            caches.match(url.pathname).then((cached) => {
                if (cached) return cached;
                return fetch(request).then((response) => {
                    if (response && response.ok && response.type === "basic") {
                        const clone = response.clone();
                        caches.open(CACHE_NAME).then((cache) => cache.put(url.pathname, clone));
                    }
                    return response;
                });
            })
        );
        return;
    }

    // Everything else (/api/*, dynamic pages, external requests): network only, no cache.
});
