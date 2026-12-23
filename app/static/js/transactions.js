/* SmartSpend Transaction Modal & Custom Category UI helpers */

(function () {
    "use strict";

    const modal = document.getElementById("txModal");
    if (!modal) return;

    const form = document.getElementById("txForm");
    const titleEl = document.getElementById("txModalTitle");
    const submitBtn = document.getElementById("txSubmitBtn");
    const typeInput = document.getElementById("txType");
    const btnExpense = document.getElementById("txTypeExpenseBtn");
    const btnIncome = document.getElementById("txTypeIncomeBtn");
    const catSelect = document.getElementById("txCategory");
    const catLabel = document.getElementById("txCategoryLabel");
    const nextInput = document.getElementById("txNext");

    const expenseOptions = window.SMARTSPEND_CATEGORIES?.expense || [];
    const incomeOptions = window.SMARTSPEND_CATEGORIES?.income || [];
    const todayIso = window.SMARTSPEND_TODAY || new Date().toISOString().slice(0, 10);

    function populateCategories(kind, selectedId) {
        const list = kind === "income" ? incomeOptions : expenseOptions;
        catLabel.textContent = kind === "income" ? "Income Source" : "Category";
        catSelect.innerHTML = "";

        if (!list.length) {
            const opt = document.createElement("option");
            opt.value = "";
            opt.textContent = "No categories available";
            catSelect.appendChild(opt);
            return;
        }

        const placeholder = document.createElement("option");
        placeholder.value = "";
        placeholder.textContent = kind === "income" ? "Select a source" : "Select a category";
        catSelect.appendChild(placeholder);

        list.forEach((cat) => {
            const opt = document.createElement("option");
            opt.value = String(cat.id);
            opt.textContent = cat.is_default ? cat.name : `${cat.name} (Custom)`;
            if (selectedId && String(cat.id) === String(selectedId)) {
                opt.selected = true;
            }
            catSelect.appendChild(opt);
        });
    }

    function setType(kind, selectedCategoryId) {
        const safeKind = kind === "income" ? "income" : "expense";
        typeInput.value = safeKind;
        btnExpense.classList.toggle("active-expense", safeKind === "expense");
        btnIncome.classList.toggle("active-income", safeKind === "income");
        populateCategories(safeKind, selectedCategoryId);
    }

    btnExpense.addEventListener("click", () => setType("expense"));
    btnIncome.addEventListener("click", () => setType("income"));

    function openAddModal(defaultType) {
        form.reset();
        form.action = "/transactions/add";
        titleEl.textContent = defaultType === "income" ? "Add Income" : "Add Expense";
        submitBtn.textContent = "Save Transaction";
        document.getElementById("txDate").value = todayIso;
        if (nextInput) nextInput.value = window.location.pathname + window.location.search;
        setType(defaultType || "expense");
        window.SmartSpend.openModal("txModal");
    }

    function openEditModal(txId) {
        fetch(`/api/transactions/${txId}`, {
            headers: { Accept: "application/json" },
        })
            .then((res) => {
                if (!res.ok) throw new Error("Failed to load transaction");
                return res.json();
            })
            .then((data) => {
                form.action = `/transactions/${data.id}/edit`;
                titleEl.textContent = "Edit Transaction";
                submitBtn.textContent = "Save Changes";
                if (nextInput) nextInput.value = window.location.pathname + window.location.search;

                setType(data.type, data.category_id);
                document.getElementById("txTitle").value = data.title || "";
                document.getElementById("txAmount").value = data.amount ?? "";
                document.getElementById("txDate").value = data.tx_date || todayIso;
                document.getElementById("txPaymentMethod").value = data.payment_method || "UPI";
                document.getElementById("txNotes").value = data.notes || "";
                window.SmartSpend.openModal("txModal");
            })
            .catch(() => {
                window.alert("Could not load this transaction. Please refresh the page and try again.");
            });
    }

    // Bind add buttons
    document.querySelectorAll("[data-add-tx]").forEach((btn) => {
        btn.addEventListener("click", () => {
            openAddModal(btn.getAttribute("data-add-tx") || "expense");
        });
    });

    // Bind edit buttons
    document.querySelectorAll("[data-edit-tx]").forEach((btn) => {
        btn.addEventListener("click", () => {
            openEditModal(btn.getAttribute("data-edit-tx"));
        });
    });

    // Bind delete buttons to confirmation modal
    const deleteForm = document.getElementById("deleteTxForm");
    const deleteTitle = document.getElementById("deleteTxTitle");
    const deleteNext = document.getElementById("deleteTxNext");

    document.querySelectorAll("[data-delete-tx]").forEach((btn) => {
        btn.addEventListener("click", () => {
            const txId = btn.getAttribute("data-delete-tx");
            const txName = btn.getAttribute("data-delete-title") || "this transaction";
            if (!deleteForm) return;
            deleteForm.action = `/transactions/${txId}/delete`;
            if (deleteTitle) deleteTitle.textContent = txName;
            if (deleteNext) deleteNext.value = window.location.pathname + window.location.search;
            window.SmartSpend.openModal("deleteTxModal");
        });
    });

    // Color swatch picker for custom category form
    const colorInput = document.getElementById("customCatColor");
    document.querySelectorAll(".color-swatch").forEach((swatch) => {
        swatch.addEventListener("click", () => {
            document.querySelectorAll(".color-swatch").forEach((s) => s.classList.remove("selected"));
            swatch.classList.add("selected");
            if (colorInput) colorInput.value = swatch.getAttribute("data-color");
        });
    });

    // Auto-open Add Expense modal when launched from the PWA "Add expense" shortcut (?action=add)
    const params = new URLSearchParams(window.location.search);
    if (params.get("action") === "add") {
        params.delete("action");
        const remainingQuery = params.toString();
        const cleanUrl = window.location.pathname + (remainingQuery ? `?${remainingQuery}` : "") + window.location.hash;
        if (window.history && typeof window.history.replaceState === "function") {
            window.history.replaceState({}, document.title, cleanUrl);
        }
        openAddModal("expense");
    }
})();
