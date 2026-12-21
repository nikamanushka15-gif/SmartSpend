/* SmartSpend Savings Goals modals (Add/Edit Goal, Add Contribution, Delete) */

(function () {
    "use strict";

    const goalModal = document.getElementById("goalModal");
    if (!goalModal) return;

    const goalForm = document.getElementById("goalForm");
    const goalTitle = document.getElementById("goalModalTitle");
    const goalSubmit = document.getElementById("goalSubmitBtn");
    const todayIso = window.SMARTSPEND_TODAY || new Date().toISOString().slice(0, 10);

    function openAddGoal() {
        goalForm.reset();
        goalForm.action = "/savings/add";
        goalTitle.textContent = "New Savings Goal";
        goalSubmit.textContent = "Save Goal";
        window.SmartSpend.openModal("goalModal");
    }

    function openEditGoal(goalId) {
        fetch(`/api/savings/${goalId}`, {
            headers: { Accept: "application/json" },
        })
            .then((res) => {
                if (!res.ok) throw new Error("Failed to load goal");
                return res.json();
            })
            .then((data) => {
                goalForm.action = `/savings/${data.id}/edit`;
                goalTitle.textContent = "Edit Savings Goal";
                goalSubmit.textContent = "Save Changes";
                document.getElementById("goalName").value = data.name || "";
                document.getElementById("goalTarget").value = data.target_amount ?? "";
                document.getElementById("goalDate").value = data.target_date || "";
                document.getElementById("goalNotes").value = data.notes || "";
                window.SmartSpend.openModal("goalModal");
            })
            .catch(() => {
                window.alert("Could not load this savings goal. Please refresh and try again.");
            });
    }

    const addBtn = document.getElementById("addGoalBtn");
    const addEmptyBtn = document.getElementById("addGoalEmptyBtn");
    if (addBtn) addBtn.addEventListener("click", openAddGoal);
    if (addEmptyBtn) addEmptyBtn.addEventListener("click", openAddGoal);

    document.querySelectorAll("[data-edit-goal]").forEach((btn) => {
        btn.addEventListener("click", () => {
            openEditGoal(btn.getAttribute("data-edit-goal"));
        });
    });

    const contribForm = document.getElementById("contribForm");
    const contribName = document.getElementById("contribGoalName");
    document.querySelectorAll("[data-contribute-goal]").forEach((btn) => {
        btn.addEventListener("click", () => {
            const id = btn.getAttribute("data-contribute-goal");
            const name = btn.getAttribute("data-contribute-name") || "Goal";
            if (!contribForm) return;
            contribForm.reset();
            contribForm.action = `/savings/${id}/contribute`;
            if (contribName) contribName.textContent = name;
            document.getElementById("contribDate").value = todayIso;
            window.SmartSpend.openModal("contribModal");
        });
    });

    const deleteForm = document.getElementById("deleteGoalForm");
    const deleteName = document.getElementById("deleteGoalName");
    document.querySelectorAll("[data-delete-goal]").forEach((btn) => {
        btn.addEventListener("click", () => {
            const id = btn.getAttribute("data-delete-goal");
            const name = btn.getAttribute("data-delete-name") || "this goal";
            if (!deleteForm) return;
            deleteForm.action = `/savings/${id}/delete`;
            if (deleteName) deleteName.textContent = name;
            window.SmartSpend.openModal("deleteGoalModal");
        });
    });
})();
