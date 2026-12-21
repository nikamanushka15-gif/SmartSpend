/* SmartSpend Recurring Expenses modals */

(function () {
    "use strict";

    const modal = document.getElementById("recModal");
    if (!modal) return;

    const form = document.getElementById("recForm");
    const titleEl = document.getElementById("recModalTitle");
    const submitBtn = document.getElementById("recSubmitBtn");
    const dateInput = document.getElementById("recDate");
    const dateLabel = document.getElementById("recDateLabel");
    const todayIso = window.SMARTSPEND_TODAY || new Date().toISOString().slice(0, 10);

    function openAdd() {
        form.reset();
        form.action = "/recurring/add";
        titleEl.textContent = "New Recurring Expense";
        submitBtn.textContent = "Save Schedule";
        dateInput.name = "start_date";
        dateLabel.textContent = "First Due Date";
        dateInput.value = todayIso;
        document.getElementById("recReminder").value = "2";
        window.SmartSpend.openModal("recModal");
    }

    function openEdit(recId) {
        fetch(`/api/recurring/${recId}`, { headers: { Accept: "application/json" } })
            .then((res) => {
                if (!res.ok) throw new Error("Failed");
                return res.json();
            })
            .then((data) => {
                form.action = `/recurring/${data.id}/edit`;
                titleEl.textContent = "Edit Recurring Expense";
                submitBtn.textContent = "Save Changes";
                dateInput.name = "next_due_date";
                dateLabel.textContent = "Next Due Date";
                document.getElementById("recTitle").value = data.title || "";
                document.getElementById("recAmount").value = data.amount ?? "";
                document.getElementById("recFrequency").value = data.frequency || "monthly";
                document.getElementById("recCategory").value = String(data.category_id || "");
                document.getElementById("recPayment").value = data.payment_method || "UPI";
                dateInput.value = data.next_due_date || todayIso;
                document.getElementById("recReminder").value = String(data.reminder_days_before ?? 2);
                document.getElementById("recNotes").value = data.notes || "";
                window.SmartSpend.openModal("recModal");
            })
            .catch(() => {
                window.alert("Could not load this recurring schedule. Please refresh and try again.");
            });
    }

    const addBtn = document.getElementById("addRecBtn");
    const addEmptyBtn = document.getElementById("addRecEmptyBtn");
    if (addBtn) addBtn.addEventListener("click", openAdd);
    if (addEmptyBtn) addEmptyBtn.addEventListener("click", openAdd);

    document.querySelectorAll("[data-edit-rec]").forEach((btn) => {
        btn.addEventListener("click", () => openEdit(btn.getAttribute("data-edit-rec")));
    });

    const delForm = document.getElementById("deleteRecForm");
    const delTitle = document.getElementById("deleteRecTitle");
    document.querySelectorAll("[data-delete-rec]").forEach((btn) => {
        btn.addEventListener("click", () => {
            if (!delForm) return;
            delForm.action = `/recurring/${btn.getAttribute("data-delete-rec")}/delete`;
            if (delTitle) delTitle.textContent = btn.getAttribute("data-delete-title") || "this schedule";
            window.SmartSpend.openModal("deleteRecModal");
        });
    });
})();
