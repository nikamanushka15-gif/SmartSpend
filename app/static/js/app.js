/* SmartSpend global UI helpers: icons, sidebar drawer, modals, password toggle */

(function () {
    "use strict";

    // Initialize Lucide icons if CDN script loaded
    if (typeof window.lucide !== "undefined") {
        window.lucide.createIcons();
    }

    // Mobile sidebar drawer
    const sidebar = document.getElementById("sidebar");
    const backdrop = document.getElementById("sidebarBackdrop");
    const menuBtn = document.getElementById("mobileMenuBtn");
    const closeBtn = document.getElementById("sidebarCloseBtn");

    function openSidebar() {
        if (sidebar) sidebar.classList.add("open");
        if (backdrop) backdrop.classList.add("open");
    }

    function closeSidebar() {
        if (sidebar) sidebar.classList.remove("open");
        if (backdrop) backdrop.classList.remove("open");
    }

    if (menuBtn) menuBtn.addEventListener("click", openSidebar);
    if (closeBtn) closeBtn.addEventListener("click", closeSidebar);
    if (backdrop) backdrop.addEventListener("click", closeSidebar);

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
            closeSidebar();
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
})();
