/* SmartSpend Dashboard Charts — powered by real /api/dashboard/charts data */

(function () {
    "use strict";

    if (typeof window.Chart === "undefined") {
        return;
    }

    const incomeExpenseCanvas = document.getElementById("incomeExpenseChart");
    const categoryCanvas = document.getElementById("categoryChart");
    const spendingTrendCanvas = document.getElementById("spendingTrendChart");
    const categoryLegend = document.getElementById("categoryLegend");
    const categoryEmpty = document.getElementById("categoryEmptyState");
    const categorySubtitle = document.getElementById("categoryCardSubtitle");

    if (!incomeExpenseCanvas && !categoryCanvas && !spendingTrendCanvas) {
        return;
    }

    let incomeExpenseChart = null;
    let categoryChart = null;
    let spendingTrendChart = null;
    let currentScope = "month";

    Chart.defaults.color = "#94a3b8";
    Chart.defaults.font.family = '"Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif';
    Chart.defaults.font.size = 12;

    function formatMoney(value, symbol) {
        const num = Number(value || 0);
        return `${symbol}${num.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
    }

    function renderIncomeExpense(data) {
        if (!incomeExpenseCanvas) return;
        const symbol = data.currency_symbol || "₹";
        const m = data.monthly;

        if (incomeExpenseChart) incomeExpenseChart.destroy();
        incomeExpenseChart = new Chart(incomeExpenseCanvas, {
            type: "bar",
            data: {
                labels: m.labels,
                datasets: [
                    {
                        label: "Income",
                        data: m.income,
                        backgroundColor: "rgba(52, 211, 153, 0.78)",
                        borderColor: "#34d399",
                        borderWidth: 1,
                        borderRadius: 6,
                        maxBarThickness: 28,
                    },
                    {
                        label: "Expenses",
                        data: m.expenses,
                        backgroundColor: "rgba(56, 189, 248, 0.78)",
                        borderColor: "#38bdf8",
                        borderWidth: 1,
                        borderRadius: 6,
                        maxBarThickness: 28,
                    },
                ],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                interaction: { mode: "index", intersect: false },
                plugins: {
                    legend: {
                        position: "top",
                        align: "end",
                        labels: { boxWidth: 10, boxHeight: 10, usePointStyle: true, pointStyle: "circle" },
                    },
                    tooltip: {
                        backgroundColor: "#0b1222",
                        borderColor: "rgba(148,163,184,0.22)",
                        borderWidth: 1,
                        padding: 10,
                        callbacks: {
                            title: (items) => {
                                const idx = items[0]?.dataIndex ?? 0;
                                return m.full_labels[idx] || "";
                            },
                            label: (ctx) => ` ${ctx.dataset.label}: ${formatMoney(ctx.parsed.y, symbol)}`,
                        },
                    },
                },
                scales: {
                    x: {
                        grid: { display: false },
                        border: { color: "rgba(148,163,184,0.14)" },
                    },
                    y: {
                        beginAtZero: true,
                        grid: { color: "rgba(148,163,184,0.08)" },
                        border: { display: false },
                        ticks: {
                            callback: (val) => `${symbol}${Number(val).toLocaleString("en-IN")}`,
                        },
                    },
                },
            },
        });
    }

    function renderCategoryBreakdown(data) {
        if (!categoryCanvas) return;
        const symbol = data.currency_symbol || "₹";
        const cats = data.categories || [];

        if (categorySubtitle) {
            categorySubtitle.textContent = data.scope === "all" ? "All recorded expenses" : data.month_label;
        }

        if (categoryChart) {
            categoryChart.destroy();
            categoryChart = null;
        }

        if (!cats.length) {
            categoryCanvas.parentElement.style.display = "none";
            if (categoryLegend) categoryLegend.innerHTML = "";
            if (categoryEmpty) categoryEmpty.style.display = "flex";
            return;
        }

        categoryCanvas.parentElement.style.display = "block";
        if (categoryEmpty) categoryEmpty.style.display = "none";

        categoryChart = new Chart(categoryCanvas, {
            type: "doughnut",
            data: {
                labels: cats.map((c) => c.name),
                datasets: [
                    {
                        data: cats.map((c) => c.total),
                        backgroundColor: cats.map((c) => c.color),
                        borderColor: "#0f172a",
                        borderWidth: 2,
                        hoverOffset: 6,
                    },
                ],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                cutout: "66%",
                plugins: {
                    legend: { display: false },
                    tooltip: {
                        backgroundColor: "#0b1222",
                        borderColor: "rgba(148,163,184,0.22)",
                        borderWidth: 1,
                        padding: 10,
                        callbacks: {
                            label: (ctx) => {
                                const item = cats[ctx.dataIndex];
                                return ` ${item.name}: ${formatMoney(item.total, symbol)} (${item.percentage}%)`;
                            },
                        },
                    },
                },
            },
        });

        if (categoryLegend) {
            categoryLegend.innerHTML = cats
                .map(
                    (c) => `
                    <div class="cat-legend-item">
                        <span class="color-dot" style="background:${c.color}"></span>
                        <span class="cat-legend-name">${escapeHtml(c.name)}</span>
                        <span class="cat-legend-pct">${c.percentage}%</span>
                        <span class="cat-legend-amount">${formatMoney(c.total, symbol)}</span>
                    </div>`
                )
                .join("");
        }
    }

    function renderSpendingTrend(data) {
        if (!spendingTrendCanvas) return;
        const symbol = data.currency_symbol || "₹";
        const m = data.monthly;

        if (spendingTrendChart) spendingTrendChart.destroy();

        const ctx = spendingTrendCanvas.getContext("2d");
        const grad = ctx.createLinearGradient(0, 0, 0, 230);
        grad.addColorStop(0, "rgba(56, 189, 248, 0.28)");
        grad.addColorStop(1, "rgba(56, 189, 248, 0.0)");

        spendingTrendChart = new Chart(spendingTrendCanvas, {
            type: "line",
            data: {
                labels: m.labels,
                datasets: [
                    {
                        label: "Monthly Spending",
                        data: m.expenses,
                        borderColor: "#38bdf8",
                        backgroundColor: grad,
                        fill: true,
                        tension: 0.35,
                        pointRadius: 4,
                        pointHoverRadius: 6,
                        pointBackgroundColor: "#0f172a",
                        pointBorderColor: "#38bdf8",
                        pointBorderWidth: 2,
                    },
                    {
                        label: "Net Savings",
                        data: m.savings,
                        borderColor: "#34d399",
                        borderDash: [4, 4],
                        fill: false,
                        tension: 0.35,
                        pointRadius: 3,
                        pointHoverRadius: 5,
                        pointBackgroundColor: "#34d399",
                    },
                ],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                interaction: { mode: "index", intersect: false },
                plugins: {
                    legend: {
                        position: "top",
                        align: "end",
                        labels: { boxWidth: 10, boxHeight: 10, usePointStyle: true, pointStyle: "circle" },
                    },
                    tooltip: {
                        backgroundColor: "#0b1222",
                        borderColor: "rgba(148,163,184,0.22)",
                        borderWidth: 1,
                        padding: 10,
                        callbacks: {
                            title: (items) => m.full_labels[items[0]?.dataIndex ?? 0] || "",
                            label: (c) => ` ${c.dataset.label}: ${formatMoney(c.parsed.y, symbol)}`,
                        },
                    },
                },
                scales: {
                    x: {
                        grid: { display: false },
                        border: { color: "rgba(148,163,184,0.14)" },
                    },
                    y: {
                        grid: { color: "rgba(148,163,184,0.08)" },
                        border: { display: false },
                        ticks: {
                            callback: (val) => `${symbol}${Number(val).toLocaleString("en-IN")}`,
                        },
                    },
                },
            },
        });
    }

    function escapeHtml(text) {
        const div = document.createElement("div");
        div.textContent = text;
        return div.innerHTML;
    }

    function loadCharts(scope) {
        fetch(`/api/dashboard/charts?scope=${encodeURIComponent(scope)}&months=6`, {
            headers: { Accept: "application/json" },
        })
            .then((res) => {
                if (!res.ok) throw new Error("Chart data request failed");
                return res.json();
            })
            .then((data) => {
                renderIncomeExpense(data);
                renderCategoryBreakdown(data);
                renderSpendingTrend(data);
            })
            .catch(() => {
                // Keep UI graceful if offline or request fails
            });
    }

    document.querySelectorAll("[data-cat-scope]").forEach((btn) => {
        btn.addEventListener("click", () => {
            const nextScope = btn.getAttribute("data-cat-scope");
            if (nextScope === currentScope) return;
            currentScope = nextScope;
            document.querySelectorAll("[data-cat-scope]").forEach((b) => {
                b.classList.toggle("active", b.getAttribute("data-cat-scope") === currentScope);
            });
            loadCharts(currentScope);
        });
    });

    loadCharts(currentScope);
})();
