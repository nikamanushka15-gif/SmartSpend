/* SmartSpend Budgets modal handlers (Add / Edit / Delete) */

(function () {
    "use strict";

    const modal = document.getElementById("budgetModal");
    if (!modal) return;

    const form = document.getElementById("budgetForm");
    const titleEl = document.getElementById("budgetModalTitle");
    const submitBtn = document.getElementById("budgetSubmitBtn");
    const defaultMonth = window.SMARTSPEND_BUDGET_MONTH || new Date().toISOString().slice(0, 7);

    function openAddBudget() {
        form.reset();
        form.action = "/budgets/add";
        titleEl.textContent = "New Budget";
        submitBtn.textContent = "Save Budget";
        document.getElementById("budgetPeriod").value = defaultMonth;
        document.getElementById("budgetCategory").value = "";
        window.SmartSpend.openModal("budgetModal");
    }

    function openEditBudget(budgetId) {
        fetch(`/api/budgets/${budgetId}`, {
            headers: { Accept: "application/json" },
        })
            .then((res) => {
                if (!res.ok) throw new Error("Failed to load budget");
                return res.json();
            })
            .then((data) => {
                form.action = `/budgets/${data.id}/edit`;
                titleEl.textContent = "Edit Budget";
                submitBtn.textContent = "Save Changes";
                document.getElementById("budgetName").value = data.name || "";
                document.getElementById("budgetCategory").value = data.category_id ? String(data.category_id) : "";
                document.getElementById("budgetPeriod").value = data.period_month || defaultMonth;
                document.getElementById("budgetAmount").value = data.amount ?? "";
                window.SmartSpend.openModal("budgetModal");
            })
            .catch(() => {
                window.alert("Could not load this budget. Please refresh the page and try again.");
            });
    }

    const addBtn = document.getElementById("addBudgetBtn");
    const addEmptyBtn = document.getElementById("addBudgetEmptyBtn");
    if (addBtn) addBtn.addEventListener("click", openAddBudget);
    if (addEmptyBtn) addEmptyBtn.addEventListener("click", openAddBudget);

    document.querySelectorAll("[data-edit-budget]").forEach((btn) => {
        btn.addEventListener("click", () => {
            openEditBudget(btn.getAttribute("data-edit-budget"));
        });
    });

    const deleteForm = document.getElementById("deleteBudgetForm");
    const deleteName = document.getElementById("deleteBudgetName");
    document.querySelectorAll("[data-delete-budget]").forEach((btn) => {
        btn.addEventListener("click", () => {
            const id = btn.getAttribute("data-delete-budget");
            const name = btn.getAttribute("data-delete-name") || "this budget";
            if (!deleteForm) return;
            deleteForm.action = `/budgets/${id}/delete`;
            if (deleteName) deleteName.textContent = name;
            window.SmartSpend.openModal("deleteBudgetModal");
        });
    });

    // "Can I buy this?" budget impact checker (XSS-safe DOM rendering)
    const cibForm = document.getElementById("canIBuyForm");
    const cibPrice = document.getElementById("cibPrice");
    const cibCat = document.getElementById("cibCategory");
    const cibBtn = document.getElementById("cibCheckBtn");
    const cibResult = document.getElementById("canIBuyResult");

    function fmtAmt(sym, val) {
        const num = Number(val || 0);
        const sign = num < 0 ? "-" : "";
        return `${sign}${sym}${Math.abs(num).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
    }

    function renderImpactCard(label, impact, sym) {
        const card = document.createElement("div");
        card.className = "comparison-item";
        const head = document.createElement("div");
        head.style.display = "flex";
        head.style.justifyContent = "space-between";
        head.style.gap = "8px";
        const lbl = document.createElement("span");
        lbl.className = "strip-label";
        lbl.textContent = label;
        const badge = document.createElement("span");
        badge.className = impact.after_status === "exceeded"
            ? "badge badge-expense"
            : (impact.after_status === "warning" ? "badge badge-warning" : "badge badge-income");
        badge.textContent = impact.after_status === "exceeded"
            ? "Would Exceed"
            : (impact.after_status === "warning" ? "80%+ Warning" : "Within Limit");
        head.appendChild(lbl);
        head.appendChild(badge);

        const title = document.createElement("strong");
        title.textContent = `${impact.name} (${impact.after_pct}% after)`;

        const detail = document.createElement("span");
        detail.className = "tabular text-secondary";
        detail.style.fontSize = "12.5px";
        detail.textContent = `Spent: ${fmtAmt(sym, impact.before_spent)} → ${fmtAmt(sym, impact.after_spent)} of ${fmtAmt(sym, impact.budget_amount)}`;

        const rem = document.createElement("span");
        rem.className = impact.after_remaining < 0 ? "tabular text-negative" : "tabular text-positive";
        rem.style.fontSize = "12.5px";
        rem.style.fontWeight = "600";
        rem.textContent = impact.after_remaining < 0
            ? `Over budget by ${fmtAmt(sym, impact.over_by)}`
            : `Remaining after: ${fmtAmt(sym, impact.after_remaining)}`;

        card.appendChild(head);
        card.appendChild(title);
        card.appendChild(detail);
        card.appendChild(rem);
        return card;
    }

    if (cibForm && cibResult) {
        cibForm.addEventListener("submit", (e) => {
            e.preventDefault();
            cibResult.innerHTML = "";
            cibBtn.disabled = true;

            fetch("/api/budgets/can-i-buy", {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                    "X-CSRF-Token": window.SmartSpend.getCsrfToken(),
                },
                body: JSON.stringify({
                    price: cibPrice.value,
                    category_id: cibCat.value,
                    period_month: defaultMonth,
                }),
            })
                .then(async (res) => {
                    const data = await res.json().catch(() => ({}));
                    if (!res.ok || !data.ok) {
                        const err = document.createElement("div");
                        err.className = "alert alert-error";
                        err.textContent = data.error || "Could not check purchase impact.";
                        cibResult.appendChild(err);
                        return;
                    }
                    const sym = data.currency_symbol || "₹";
                    const tone = data.verdict === "over_budget"
                        ? "error"
                        : (data.verdict === "caution" ? "warning" : (data.verdict === "affordable" ? "success" : "info"));
                    const banner = document.createElement("div");
                    banner.className = `alert alert-${tone}`;
                    banner.style.marginBottom = "10px";
                    banner.textContent = data.message;
                    cibResult.appendChild(banner);

                    const grid = document.createElement("div");
                    grid.className = "comparison-grid";
                    if (data.category_impact) {
                        grid.appendChild(renderImpactCard("Category Budget", data.category_impact, sym));
                    }
                    if (data.overall_impact) {
                        grid.appendChild(renderImpactCard("Overall Monthly Budget", data.overall_impact, sym));
                    }
                    if (grid.children.length) cibResult.appendChild(grid);

                    if (data.daily_spend_before !== null && data.daily_spend_after !== null) {
                        const p = document.createElement("p");
                        p.className = "field-hint tabular";
                        p.style.marginTop = "8px";
                        p.textContent = `Safe daily spend: ${fmtAmt(sym, data.daily_spend_before)} → ${fmtAmt(sym, data.daily_spend_after)} / day`;
                        cibResult.appendChild(p);
                    }
                })
                .catch(() => {
                    const err = document.createElement("div");
                    err.className = "alert alert-error";
                    err.textContent = "Network error while checking budget impact.";
                    cibResult.appendChild(err);
                })
                .finally(() => {
                    cibBtn.disabled = false;
                });
        });
    }
})();
