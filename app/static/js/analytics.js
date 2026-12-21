/* SmartSpend Analytics Charts — powered strictly by /api/analytics/data */

(function () {
    "use strict";

    if (typeof window.Chart === "undefined") {
        return;
    }

    const q = window.SMARTSPEND_ANALYTICS_QUERY;
    if (!q) return;

    const incomeEl = document.getElementById("anMonthlyIncomeChart");
    const expenseEl = document.getElementById("anMonthlyExpenseChart");
    const compareEl = document.getElementById("anCompareChart");
    const pieEl = document.getElementById("anCategoryPieChart");
    const weeklyEl = document.getElementById("anWeeklyChart");

    if (!incomeEl && !expenseEl && !compareEl && !pieEl && !weeklyEl) {
        return;
    }

    const isLight = document.documentElement.getAttribute("data-theme") === "light";
    Chart.defaults.color = isLight ? "#475569" : "#94a3b8";
    Chart.defaults.font.family = '"Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif';
    Chart.defaults.font.size = 12;

    const gridColor = isLight ? "rgba(15, 23, 42, 0.08)" : "rgba(148, 163, 184, 0.08)";
    const borderColor = isLight ? "rgba(15, 23, 42, 0.14)" : "rgba(148, 163, 184, 0.14)";
    const tooltipBg = isLight ? "#ffffff" : "#0b1222";
    const tooltipText = isLight ? "#0f172a" : "#f1f5f9";

    function fmt(val, symbol) {
        const n = Number(val || 0);
        return `${symbol}${n.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
    }

    function baseTooltip(symbol, fullLabels) {
        return {
            backgroundColor: tooltipBg,
            titleColor: tooltipText,
            bodyColor: tooltipText,
            borderColor: borderColor,
            borderWidth: 1,
            padding: 10,
            callbacks: {
                title: (items) => {
                    const idx = items[0]?.dataIndex ?? 0;
                    return fullLabels ? (fullLabels[idx] || "") : (items[0]?.label || "");
                },
                label: (ctx) => ` ${ctx.dataset.label}: ${fmt(ctx.parsed.y ?? ctx.parsed, symbol)}`,
            },
        };
    }

    const params = new URLSearchParams();
    if (q.date_from) params.set("date_from", q.date_from);
    if (q.date_to) params.set("date_to", q.date_to);
    if (q.preset && q.preset !== "custom") params.set("preset", q.preset);

    fetch(`/api/analytics/data?${params.toString()}`, {
        headers: { Accept: "application/json" },
    })
        .then((res) => {
            if (!res.ok) throw new Error("Analytics fetch failed");
            return res.json();
        })
        .then((data) => {
            const symbol = data.currency_symbol || "₹";
            const m = data.monthly;
            const cats = data.categories || [];
            const w = data.weekly;

            if (incomeEl) {
                new Chart(incomeEl, {
                    type: "bar",
                    data: {
                        labels: m.labels,
                        datasets: [{
                            label: "Income",
                            data: m.income,
                            backgroundColor: "rgba(52, 211, 153, 0.8)",
                            borderColor: "#34d399",
                            borderWidth: 1,
                            borderRadius: 6,
                            maxBarThickness: 34,
                        }],
                    },
                    options: {
                        responsive: true,
                        maintainAspectRatio: false,
                        plugins: { legend: { display: false }, tooltip: baseTooltip(symbol, m.full_labels) },
                        scales: {
                            x: { grid: { display: false }, border: { color: borderColor } },
                            y: {
                                beginAtZero: true,
                                grid: { color: gridColor },
                                border: { display: false },
                                ticks: { callback: (v) => `${symbol}${Number(v).toLocaleString("en-IN")}` },
                            },
                        },
                    },
                });
            }

            if (expenseEl) {
                new Chart(expenseEl, {
                    type: "bar",
                    data: {
                        labels: m.labels,
                        datasets: [{
                            label: "Expenses",
                            data: m.expenses,
                            backgroundColor: "rgba(248, 113, 113, 0.78)",
                            borderColor: "#f87171",
                            borderWidth: 1,
                            borderRadius: 6,
                            maxBarThickness: 34,
                        }],
                    },
                    options: {
                        responsive: true,
                        maintainAspectRatio: false,
                        plugins: { legend: { display: false }, tooltip: baseTooltip(symbol, m.full_labels) },
                        scales: {
                            x: { grid: { display: false }, border: { color: borderColor } },
                            y: {
                                beginAtZero: true,
                                grid: { color: gridColor },
                                border: { display: false },
                                ticks: { callback: (v) => `${symbol}${Number(v).toLocaleString("en-IN")}` },
                            },
                        },
                    },
                });
            }

            if (compareEl) {
                new Chart(compareEl, {
                    type: "bar",
                    data: {
                        labels: m.labels,
                        datasets: [
                            {
                                label: "Income",
                                data: m.income,
                                backgroundColor: "rgba(52, 211, 153, 0.78)",
                                borderRadius: 5,
                                maxBarThickness: 24,
                            },
                            {
                                label: "Expenses",
                                data: m.expenses,
                                backgroundColor: "rgba(56, 189, 248, 0.78)",
                                borderRadius: 5,
                                maxBarThickness: 24,
                            },
                            {
                                label: "Net Savings",
                                data: m.savings,
                                type: "line",
                                borderColor: "#818cf8",
                                backgroundColor: "#818cf8",
                                tension: 0.35,
                                pointRadius: 4,
                                fill: false,
                            },
                        ],
                    },
                    options: {
                        responsive: true,
                        maintainAspectRatio: false,
                        interaction: { mode: "index", intersect: false },
                        plugins: {
                            legend: { position: "top", align: "end", labels: { boxWidth: 10, boxHeight: 10, usePointStyle: true } },
                            tooltip: baseTooltip(symbol, m.full_labels),
                        },
                        scales: {
                            x: { grid: { display: false }, border: { color: borderColor } },
                            y: {
                                grid: { color: gridColor },
                                border: { display: false },
                                ticks: { callback: (v) => `${symbol}${Number(v).toLocaleString("en-IN")}` },
                            },
                        },
                    },
                });
            }

            if (pieEl && cats.length) {
                new Chart(pieEl, {
                    type: "pie",
                    data: {
                        labels: cats.map((c) => c.name),
                        datasets: [{
                            data: cats.map((c) => c.total),
                            backgroundColor: cats.map((c) => c.color),
                            borderColor: isLight ? "#ffffff" : "#0f172a",
                            borderWidth: 2,
                        }],
                    },
                    options: {
                        responsive: true,
                        maintainAspectRatio: false,
                        plugins: {
                            legend: { display: false },
                            tooltip: {
                                backgroundColor: tooltipBg,
                                titleColor: tooltipText,
                                bodyColor: tooltipText,
                                borderColor: borderColor,
                                borderWidth: 1,
                                padding: 10,
                                callbacks: {
                                    label: (ctx) => {
                                        const item = cats[ctx.dataIndex];
                                        return ` ${item.name}: ${fmt(item.total, symbol)} (${item.percentage}%)`;
                                    },
                                },
                            },
                        },
                    },
                });
            }

            if (weeklyEl && w && w.has_data) {
                new Chart(weeklyEl, {
                    type: "bar",
                    data: {
                        labels: w.labels,
                        datasets: [{
                            label: "Weekly Spending",
                            data: w.values,
                            backgroundColor: "rgba(56, 189, 248, 0.78)",
                            borderColor: "#38bdf8",
                            borderWidth: 1,
                            borderRadius: 6,
                            maxBarThickness: 32,
                        }],
                    },
                    options: {
                        responsive: true,
                        maintainAspectRatio: false,
                        plugins: { legend: { display: false }, tooltip: baseTooltip(symbol, w.full_labels) },
                        scales: {
                            x: { grid: { display: false }, border: { color: borderColor } },
                            y: {
                                beginAtZero: true,
                                grid: { color: gridColor },
                                border: { display: false },
                                ticks: { callback: (v) => `${symbol}${Number(v).toLocaleString("en-IN")}` },
                            },
                        },
                    },
                });
            }
        })
        .catch(() => {
            // Leave page graceful if offline or fetch fails
        });
})();
