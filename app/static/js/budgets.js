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
})();
