/* SmartSpend Split Expenses modal interactions and live custom-share sum preview */

(function () {
    "use strict";

    const splitTypeInput = document.getElementById("splitTypeInput");
    const equalBtn = document.getElementById("splitEqualBtn");
    const customBtn = document.getElementById("splitCustomBtn");
    const equalPanel = document.getElementById("equalSplitPanel");
    const customPanel = document.getElementById("customSplitPanel");
    const totalInput = document.getElementById("splitAmount");
    const sumHint = document.getElementById("customShareTotalHint");

    function setSplitMode(mode) {
        if (!splitTypeInput) return;
        splitTypeInput.value = mode;
        const isCustom = mode === "custom";
        if (equalBtn) equalBtn.classList.toggle("active-income", !isCustom);
        if (customBtn) customBtn.classList.toggle("active-income", isCustom);
        if (equalPanel) equalPanel.style.display = isCustom ? "none" : "block";
        if (customPanel) customPanel.style.display = isCustom ? "block" : "none";
        updateCustomSum();
    }

    function updateCustomSum() {
        if (!sumHint) return;
        const inputs = document.querySelectorAll(".custom-share-input");
        let sum = 0;
        inputs.forEach((inp) => {
            const val = parseFloat(inp.value);
            if (!Number.isNaN(val) && val > 0) sum += Math.round(val * 100);
        });
        const total = Math.round((parseFloat(totalInput?.value) || 0) * 100);
        const diff = sum - total;
        const sumText = (sum / 100).toFixed(2);
        if (total > 0 && diff === 0) {
            sumHint.textContent = `Sum: ${sumText} (Matches total)`;
            sumHint.style.color = "var(--positive)";
        } else if (total > 0) {
            sumHint.textContent = `Sum: ${sumText} (Diff: ${(diff / 100).toFixed(2)})`;
            sumHint.style.color = "var(--negative)";
        } else {
            sumHint.textContent = `Sum: ${sumText}`;
            sumHint.style.color = "var(--text-muted)";
        }
    }

    if (equalBtn) equalBtn.addEventListener("click", () => setSplitMode("equal"));
    if (customBtn) customBtn.addEventListener("click", () => setSplitMode("custom"));
    if (totalInput) totalInput.addEventListener("input", updateCustomSum);
    document.querySelectorAll(".custom-share-input").forEach((inp) => {
        inp.addEventListener("input", updateCustomSum);
    });

    // Quick-fill settlement modal from "Who Owes Whom" rows
    document.querySelectorAll("[data-quick-settle]").forEach((btn) => {
        btn.addEventListener("click", () => {
            const fromEl = document.getElementById("settleFrom");
            const toEl = document.getElementById("settleTo");
            const amtEl = document.getElementById("settleAmount");
            if (fromEl) fromEl.value = btn.getAttribute("data-from") || "";
            if (toEl) toEl.value = btn.getAttribute("data-to") || "";
            if (amtEl) amtEl.value = btn.getAttribute("data-amount") || "";
            window.SmartSpend.openModal("settlementModal");
        });
    });
})();
