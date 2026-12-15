(function () {
    "use strict";

    // Dark-mode persistence
    const htmlEl = document.documentElement;
    const savedTheme = localStorage.getItem("campussphere-theme") || "light";
    htmlEl.setAttribute("data-bs-theme", savedTheme);

    function updateThemeButton(theme) {
        const btn = document.getElementById("themeToggleBtn");
        if (!btn) return;
        const icon = btn.querySelector("i");
        const label = btn.querySelector(".theme-label");
        if (theme === "dark") {
            if (icon) icon.className = "bi bi-sun-fill";
            if (label) label.textContent = "Light";
        } else {
            if (icon) icon.className = "bi bi-moon-stars-fill";
            if (label) label.textContent = "Dark";
        }
    }

    document.addEventListener("DOMContentLoaded", function () {
        updateThemeButton(htmlEl.getAttribute("data-bs-theme"));
        const btn = document.getElementById("themeToggleBtn");
        if (btn) {
            btn.addEventListener("click", function () {
                const current = htmlEl.getAttribute("data-bs-theme") === "dark" ? "dark" : "light";
                const next = current === "dark" ? "light" : "dark";
                htmlEl.setAttribute("data-bs-theme", next);
                localStorage.setItem("campussphere-theme", next);
                updateThemeButton(next);
            });
        }

        // Refresh client-side countdown elements marked with data-deadline-iso
        function refreshCountdowns() {
            const nodes = document.querySelectorAll("[data-deadline-iso]");
            const nowMs = Date.now();
            nodes.forEach(function (el) {
                const iso = el.getAttribute("data-deadline-iso");
                if (!iso) return;
                const targetMs = Date.parse(iso + "Z");
                if (Number.isNaN(targetMs)) return;
                const diffSec = Math.floor((targetMs - nowMs) / 1000);
                if (diffSec < 0) {
                    const days = Math.floor(Math.abs(diffSec) / 86400);
                    el.textContent = days === 0 ? "Overdue (today)" : (days === 1 ? "Overdue by 1 day" : "Overdue by " + days + " days");
                } else {
                    const days = Math.floor(diffSec / 86400);
                    const hours = Math.floor((diffSec % 86400) / 3600);
                    if (days === 0) {
                        const mins = Math.max(1, Math.floor((diffSec % 3600) / 60));
                        el.textContent = hours <= 1 ? mins + " min left" : hours + " hours left";
                    } else if (days === 1) {
                        el.textContent = "1 day left";
                    } else {
                        el.textContent = days + " days left";
                    }
                }
            });
        }

        refreshCountdowns();
        setInterval(refreshCountdowns, 60000);
    });
})();
