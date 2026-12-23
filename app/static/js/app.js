/* SmartSpend global UI helpers: icons, sidebar drawer, modals, password toggle */

(function () {
    "use strict";

    // Initialize Lucide icons if CDN script loaded
    if (typeof window.lucide !== "undefined") {
        window.lucide.createIcons();
    }

    // Responsive sidebar toggle (desktop collapse + mobile slide-over drawer)
    const appShell = document.getElementById("appShell");
    const sidebar = document.getElementById("sidebar");
    const backdrop = document.getElementById("sidebarBackdrop");
    const menuBtn = document.getElementById("mobileMenuBtn");
    const closeBtn = document.getElementById("sidebarCloseBtn");
    const mobileQuery = window.matchMedia("(max-width: 960px)");
    const SIDEBAR_STORAGE_KEY = "smartspend_sidebar_collapsed";

    function readCollapsedPref() {
        try {
            return window.localStorage.getItem(SIDEBAR_STORAGE_KEY) === "1";
        } catch (_err) {
            return false;
        }
    }

    function saveCollapsedPref(collapsed) {
        try {
            window.localStorage.setItem(SIDEBAR_STORAGE_KEY, collapsed ? "1" : "0");
        } catch (_err) {
            // Ignore storage errors (e.g., restricted private browsing)
        }
    }

    function syncSidebarAria() {
        if (!sidebar) return;
        const isMobile = mobileQuery.matches;
        const isOpen = isMobile
            ? sidebar.classList.contains("open")
            : !(appShell && appShell.classList.contains("sidebar-collapsed"));

        sidebar.setAttribute("aria-hidden", isOpen ? "false" : "true");
        if (menuBtn) {
            menuBtn.setAttribute("aria-expanded", isOpen ? "true" : "false");
        }
    }

    function openSidebar() {
        if (!sidebar) return;
        if (mobileQuery.matches) {
            sidebar.classList.add("open");
            if (backdrop) backdrop.classList.add("open");
        } else if (appShell) {
            appShell.classList.remove("sidebar-collapsed");
            saveCollapsedPref(false);
        }
        syncSidebarAria();
    }

    function closeSidebar() {
        if (!sidebar) return;
        if (mobileQuery.matches) {
            sidebar.classList.remove("open");
            if (backdrop) backdrop.classList.remove("open");
        } else if (appShell) {
            appShell.classList.add("sidebar-collapsed");
            saveCollapsedPref(true);
        }
        syncSidebarAria();
    }

    function handleViewportChange() {
        if (!sidebar) return;
        if (mobileQuery.matches) {
            // Entering mobile: always start closed as a slide-over drawer
            sidebar.classList.remove("open");
            if (backdrop) backdrop.classList.remove("open");
        } else {
            // Entering desktop: close any mobile drawer state and apply saved preference
            sidebar.classList.remove("open");
            if (backdrop) backdrop.classList.remove("open");
            if (appShell) {
                appShell.classList.toggle("sidebar-collapsed", readCollapsedPref());
            }
        }
        syncSidebarAria();
    }

    if (menuBtn) menuBtn.addEventListener("click", openSidebar);
    if (closeBtn) closeBtn.addEventListener("click", closeSidebar);
    if (backdrop) backdrop.addEventListener("click", closeSidebar);
    if (typeof mobileQuery.addEventListener === "function") {
        mobileQuery.addEventListener("change", handleViewportChange);
    } else if (typeof mobileQuery.addListener === "function") {
        mobileQuery.addListener(handleViewportChange);
    }

    // Apply initial sidebar state on load
    handleViewportChange();

    // Dismiss flash alerts
    document.querySelectorAll("[data-dismiss-alert]").forEach((btn) => {
        btn.addEventListener("click", () => {
            const alert = btn.closest(".alert");
            if (alert) alert.remove();
        });
    });

    // Password visibility toggles
    document.querySelectorAll("[data-toggle-password]").forEach((btn) => {
        btn.addEventListener("click", () => {
            const targetId = btn.getAttribute("data-toggle-password");
            const input = document.getElementById(targetId);
            if (!input) return;

            const isHidden = input.type === "password";
            input.type = isHidden ? "text" : "password";
            btn.setAttribute("aria-label", isHidden ? "Hide password" : "Show password");
            btn.innerHTML = isHidden
                ? '<i data-lucide="eye-off"></i>'
                : '<i data-lucide="eye"></i>';
            if (typeof window.lucide !== "undefined") {
                window.lucide.createIcons({ nodes: [btn] });
            }
        });
    });

    // Generic modal open/close helpers
    window.SmartSpend = window.SmartSpend || {};

    window.SmartSpend.openModal = function (modalId) {
        const el = document.getElementById(modalId);
        if (!el) return;
        el.classList.add("open");
        document.body.style.overflow = "hidden";
    };

    window.SmartSpend.closeModal = function (modalId) {
        const el = document.getElementById(modalId);
        if (!el) return;
        el.classList.remove("open");
        document.body.style.overflow = "";
    };

    document.querySelectorAll("[data-open-modal]").forEach((btn) => {
        btn.addEventListener("click", () => {
            window.SmartSpend.openModal(btn.getAttribute("data-open-modal"));
        });
    });

    document.querySelectorAll("[data-close-modal]").forEach((btn) => {
        btn.addEventListener("click", () => {
            const modal = btn.closest(".modal-overlay");
            if (modal && modal.id) window.SmartSpend.closeModal(modal.id);
        });
    });

    document.querySelectorAll(".modal-overlay").forEach((overlay) => {
        overlay.addEventListener("click", (event) => {
            if (event.target === overlay && overlay.id) {
                window.SmartSpend.closeModal(overlay.id);
            }
        });
    });

    document.addEventListener("keydown", (event) => {
        if (event.key === "Escape") {
            if (mobileQuery.matches) {
                closeSidebar();
            }
            document.querySelectorAll(".modal-overlay.open").forEach((modal) => {
                if (modal.id) window.SmartSpend.closeModal(modal.id);
            });
        }
    });

    // Read CSRF token from meta tag for fetch requests
    window.SmartSpend.getCsrfToken = function () {
        const meta = document.querySelector('meta[name="csrf-token"]');
        return meta ? meta.getAttribute("content") : "";
    };

    // Instant visual selection for theme option cards
    document.querySelectorAll('.theme-option input[type="radio"]').forEach((radio) => {
        radio.addEventListener("change", () => {
            document.querySelectorAll(".theme-option").forEach((card) => card.classList.remove("selected"));
            const parent = radio.closest(".theme-option");
            if (parent) parent.classList.add("selected");
        });
    });

    // Register PWA service worker (public static assets only — never caches private data)
    if ("serviceWorker" in navigator) {
        window.addEventListener("load", () => {
            navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(() => {});
        });
    }

    // Optional install button powered by beforeinstallprompt
    let deferredInstallPrompt = null;
    const installBtn = document.getElementById("pwaInstallBtn");
    window.addEventListener("beforeinstallprompt", (event) => {
        event.preventDefault();
        deferredInstallPrompt = event;
        if (installBtn) {
            installBtn.style.display = "inline-flex";
        }
    });
    if (installBtn) {
        installBtn.addEventListener("click", async () => {
            if (!deferredInstallPrompt) return;
            deferredInstallPrompt.prompt();
            try {
                await deferredInstallPrompt.userChoice;
            } catch (_err) {
                // Ignore dismissal errors
            }
            deferredInstallPrompt = null;
            installBtn.style.display = "none";
        });
    }
    window.addEventListener("appinstalled", () => {
        deferredInstallPrompt = null;
        if (installBtn) installBtn.style.display = "none";
    });
})();
