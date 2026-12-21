/* SmartSpend AI Financial Assistant chat client (XSS-safe textContent rendering) */

(function () {
    "use strict";

    const form = document.getElementById("assistantForm");
    const input = document.getElementById("assistantInput");
    const sendBtn = document.getElementById("assistantSendBtn");
    const messages = document.getElementById("assistantMessages");
    const charCount = document.getElementById("assistantCharCount");
    const maxLen = window.SMARTSPEND_ASSISTANT_MAX_LEN || 500;

    if (!form || !input || !messages) return;

    function updateCounter() {
        if (charCount) {
            charCount.textContent = `${input.value.length} / ${maxLen}`;
        }
    }

    function appendMessage(role, text, meta) {
        const bubble = document.createElement("div");
        bubble.className = `chat-bubble ${role}`;

        if (meta && meta.badgeText) {
            const metaRow = document.createElement("div");
            metaRow.className = "chat-meta";
            const badge = document.createElement("span");
            badge.className = `badge ${meta.badgeClass || "badge-phase"}`;
            badge.textContent = meta.badgeText;
            metaRow.appendChild(badge);
            bubble.appendChild(metaRow);
        }

        if (meta && meta.reason) {
            const reasonEl = document.createElement("div");
            reasonEl.className = "chat-reason";
            reasonEl.textContent = meta.reason;
            bubble.appendChild(reasonEl);
        }

        const p = document.createElement("p");
        p.style.whiteSpace = "pre-line";
        p.textContent = text;
        bubble.appendChild(p);

        if (meta && Array.isArray(meta.facts) && meta.facts.length && meta.mode === "gemini") {
            const details = document.createElement("details");
            details.className = "goal-history";
            details.style.marginTop = "10px";
            const summary = document.createElement("summary");
            summary.textContent = "Verified Python-calculated facts";
            details.appendChild(summary);
            const ul = document.createElement("ul");
            ul.className = "chat-facts-list";
            meta.facts.forEach((f) => {
                const li = document.createElement("li");
                li.textContent = f;
                ul.appendChild(li);
            });
            details.appendChild(ul);
            bubble.appendChild(details);
        }

        messages.appendChild(bubble);
        messages.scrollTop = messages.scrollHeight;
        return bubble;
    }

    function submitQuestion(rawQuestion) {
        const question = (rawQuestion || "").trim();
        if (question.length < 2) {
            appendMessage("error", "Please enter at least 2 characters.");
            return;
        }
        if (question.length > maxLen) {
            appendMessage("error", `Question must be ${maxLen} characters or fewer.`);
            return;
        }

        appendMessage("user", question);
        input.value = "";
        updateCounter();
        sendBtn.disabled = true;

        const thinking = appendMessage("bot", "Calculating from your records...", {
            badgeText: "Thinking",
            badgeClass: "badge-phase",
        });

        fetch("/api/assistant/ask", {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "Accept": "application/json",
                "X-CSRF-Token": window.SmartSpend.getCsrfToken(),
            },
            body: JSON.stringify({ question }),
        })
            .then(async (res) => {
                const data = await res.json().catch(() => ({}));
                thinking.remove();
                if (!res.ok) {
                    appendMessage("error", data.error || "Could not process your question. Please try again.");
                    return;
                }

                const isGemini = data.mode === "gemini";
                appendMessage("bot", data.answer || "No answer returned.", {
                    mode: data.mode,
                    badgeText: isGemini ? `Gemini AI (${data.model})` : "Rule-Based Fallback",
                    badgeClass: isGemini ? "badge-income" : "badge-warning",
                    reason: data.fallback_reason || null,
                    facts: data.facts || [],
                });
            })
            .catch(() => {
                thinking.remove();
                appendMessage("error", "Network error while contacting SmartSpend. Please try again.");
            })
            .finally(() => {
                sendBtn.disabled = false;
                input.focus();
            });
    }

    form.addEventListener("submit", (event) => {
        event.preventDefault();
        submitQuestion(input.value);
    });

    input.addEventListener("input", updateCounter);
    input.addEventListener("keydown", (event) => {
        if (event.key === "Enter" && !event.shiftKey) {
            event.preventDefault();
            submitQuestion(input.value);
        }
    });

    document.querySelectorAll("[data-suggested-question]").forEach((btn) => {
        btn.addEventListener("click", () => {
            submitQuestion(btn.getAttribute("data-suggested-question"));
        });
    });

    updateCounter();
})();
