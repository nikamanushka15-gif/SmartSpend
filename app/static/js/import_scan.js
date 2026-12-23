/* SmartSpend CSV Import & Client-Side UPI Screenshot OCR (Tesseract.js)
 *
 * PRIVACY: UPI screenshots are processed strictly inside the browser.
 * Image bytes are NEVER uploaded to or stored on the SmartSpend server.
 */

(function () {
    "use strict";

    const dataEl = document.getElementById("importBootstrapData");
    if (!dataEl) return;

    const config = JSON.parse(dataEl.textContent);
    const csrfMeta = document.querySelector('meta[name="csrf-token"]');
    const csrfToken = csrfMeta ? csrfMeta.getAttribute("content") : "";

    const TESSERACT_CDN = "https://cdn.jsdelivr.net/npm/tesseract.js@5/dist/tesseract.min.js";
    let tesseractLoaderPromise = null;
    let currentImageFile = null;
    let currentObjectUrl = null;
    let previewRows = [];

    const alertBox = document.getElementById("importAlertBox");
    const parseErrorsCard = document.getElementById("parseErrorsCard");
    const parseErrorsList = document.getElementById("parseErrorsList");
    const reviewCard = document.getElementById("reviewCard");
    const reviewSummary = document.getElementById("reviewSummary");
    const reviewTableBody = document.getElementById("reviewTableBody");
    const selectAllRows = document.getElementById("selectAllRows");
    const confirmSaveBtn = document.getElementById("confirmSaveBtn");
    const recheckDupBtn = document.getElementById("recheckDupBtn");
    const clearRowsBtn = document.getElementById("clearRowsBtn");

    const upiFileInput = document.getElementById("upiFileInput");
    const upiDropzone = document.getElementById("upiDropzone");
    const upiScanBtn = document.getElementById("upiScanBtn");
    const upiClearBtn = document.getElementById("upiClearBtn");
    const addBlankRowBtn = document.getElementById("addBlankRowBtn");
    const ocrPreviewWrap = document.getElementById("ocrPreviewWrap");
    const ocrProgressWrap = document.getElementById("ocrProgressWrap");
    const ocrProgressLabel = document.getElementById("ocrProgressLabel");
    const ocrProgressPct = document.getElementById("ocrProgressPct");
    const ocrProgressFill = document.getElementById("ocrProgressFill");
    const ocrRawDetails = document.getElementById("ocrRawDetails");
    const ocrRawText = document.getElementById("ocrRawText");

    const csvFileInput = document.getElementById("csvFileInput");
    const csvDropzone = document.getElementById("csvDropzone");
    const downloadSampleCsvBtn = document.getElementById("downloadSampleCsvBtn");

    function escapeHtml(value) {
        return String(value ?? "")
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
    }

    function showAlert(kind, htmlMessage) {
        const cls =
            kind === "success" ? "alert-success" :
            kind === "error" ? "alert-error" :
            kind === "warning" ? "alert-warning" : "alert-info";
        alertBox.innerHTML = `<div class="alert ${cls}"><span>${htmlMessage}</span></div>`;
    }

    function clearAlert() {
        alertBox.innerHTML = "";
    }

    function renderParseErrors(errors) {
        if (!errors || !errors.length) {
            parseErrorsCard.style.display = "none";
            parseErrorsList.innerHTML = "";
            return;
        }
        parseErrorsCard.style.display = "block";
        parseErrorsList.innerHTML = errors
            .map((e) => `<li>Row ${escapeHtml(e.row)}: ${escapeHtml(e.error)}</li>`)
            .join("");
    }

    function getCategoriesForType(type) {
        return type === "income" ? config.incomeSources : config.expenseCategories;
    }

    function defaultCategoryIdForType(type) {
        const cats = getCategoriesForType(type);
        const other = cats.find((c) => c.name.toLowerCase() === "other");
        return other ? other.id : (cats[0] ? cats[0].id : "");
    }

    function categoryIdByHint(type, text) {
        const cats = getCategoriesForType(type);
        const lower = (text || "").toLowerCase();
        const keywordMap = [
            { cat: "food", keys: ["swiggy", "zomato", "cafe", "coffee", "restaurant", "pizza", "burger", "tea", "chai", "hotel", "bakery", "blinkit", "zepto", "instamart", "bigbasket", "grocery", "groceries", "supermarket", "kirana", "dairy", "milk"] },
            { cat: "transportation", keys: ["uber", "ola", "rapido", "metro", "bus", "auto", "cab", "petrol", "diesel", "fuel", "irctc", "train", "fastag"] },
            { cat: "shopping", keys: ["amazon", "flipkart", "myntra", "ajio", "meesho", "mart", "store", "retail", "mall", "decathlon", "croma", "reliance digital"] },
            { cat: "bills", keys: ["electricity", "mseb", "bescom", "tata power", "water", "gas", "broadband", "wifi", "jio", "airtel", "vi ", "vodafone", "recharge", "bill", "postpaid"] },
            { cat: "subscriptions", keys: ["netflix", "spotify", "prime", "hotstar", "youtube", "apple", "google one", "chatgpt", "notion", "icloud"] },
            { cat: "healthcare", keys: ["apollo", "medplus", "pharmeasy", "1mg", "pharmacy", "medical", "hospital", "clinic", "doctor", "lab", "diagnostics"] },
            { cat: "education", keys: ["udemy", "coursera", "college", "tuition", "school", "book", "stationery", "exam", "fee"] },
            { cat: "rent", keys: ["rent", "landlord", "pg ", "hostel"] },
            { cat: "entertainment", keys: ["bookmyshow", "pvr", "inox", "cinema", "movie", "game", "steam"] },
        ];
        if (type === "expense") {
            for (const rule of keywordMap) {
                if (rule.keys.some((k) => lower.includes(k))) {
                    const matched = cats.find((c) => c.name.toLowerCase() === rule.cat);
                    if (matched) return matched.id;
                }
            }
        }
        return defaultCategoryIdForType(type);
    }

    // Tab switching
    document.querySelectorAll(".import-tab").forEach((btn) => {
        btn.addEventListener("click", () => {
            const target = btn.getAttribute("data-tab");
            document.querySelectorAll(".import-tab").forEach((t) => {
                const active = t === btn;
                t.classList.toggle("active", active);
                t.setAttribute("aria-selected", active ? "true" : "false");
            });
            document.querySelectorAll(".import-panel").forEach((panel) => {
                panel.classList.toggle("active", panel.id === `panel-${target}`);
            });
        });
    });

    function buildCategoryOptions(type, selectedId) {
        return getCategoriesForType(type)
            .map((c) => `<option value="${escapeHtml(c.id)}" ${Number(c.id) === Number(selectedId) ? "selected" : ""}>${escapeHtml(c.name)}</option>`)
            .join("");
    }

    function buildPaymentOptions(selected) {
        return config.paymentMethods
            .map((m) => `<option value="${escapeHtml(m)}" ${m === selected ? "selected" : ""}>${escapeHtml(m)}</option>`)
            .join("");
    }

    function updateSummary() {
        const total = previewRows.length;
        const selected = previewRows.filter((r) => r.selected).length;
        const dups = previewRows.filter((r) => r.is_duplicate).length;
        reviewSummary.textContent = `${total} row${total === 1 ? "" : "s"} ready · ${selected} selected · ${dups} duplicate${dups === 1 ? "" : "s"} flagged`;
        confirmSaveBtn.disabled = selected === 0;
        const nonDupRows = previewRows.filter((r) => !r.is_duplicate);
        selectAllRows.checked = nonDupRows.length > 0 && nonDupRows.every((r) => r.selected);
    }

    function renderReviewTable() {
        if (!previewRows.length) {
            reviewCard.style.display = "none";
            reviewTableBody.innerHTML = "";
            return;
        }
        reviewCard.style.display = "block";
        reviewTableBody.innerHTML = previewRows
            .map((row, idx) => {
                const statusBadge = row.is_duplicate
                    ? `<span class="badge badge-phase" style="background:rgba(245,158,11,0.18);color:#fbbf24;">${row.duplicate_reason === "duplicate_in_batch" ? "Duplicate in file" : "Already saved"}</span>`
                    : `<span class="badge badge-income">New</span>`;
                return `
                <tr data-row-idx="${idx}" class="${row.is_duplicate ? "row-duplicate" : ""}">
                    <td>
                        <input type="checkbox" data-field="selected" ${row.selected ? "checked" : ""} aria-label="Include row ${idx + 1}">
                    </td>
                    <td>${statusBadge}</td>
                    <td><input type="date" class="form-control" data-field="tx_date" value="${escapeHtml(row.tx_date)}"></td>
                    <td>
                        <select class="form-control" data-field="type">
                            <option value="expense" ${row.type === "expense" ? "selected" : ""}>Expense</option>
                            <option value="income" ${row.type === "income" ? "selected" : ""}>Income</option>
                        </select>
                    </td>
                    <td><input type="text" class="form-control" data-field="title" maxlength="120" value="${escapeHtml(row.title)}" placeholder="Merchant or title"></td>
                    <td><input type="number" step="0.01" min="0.01" class="form-control tabular" data-field="amount" value="${escapeHtml(row.amount)}"></td>
                    <td>
                        <select class="form-control" data-field="category_id">
                            ${buildCategoryOptions(row.type, row.category_id)}
                        </select>
                    </td>
                    <td>
                        <select class="form-control" data-field="payment_method">
                            ${buildPaymentOptions(row.payment_method)}
                        </select>
                    </td>
                    <td><input type="text" class="form-control" data-field="notes" maxlength="500" value="${escapeHtml(row.notes || "")}" placeholder="Optional"></td>
                    <td>
                        <button type="button" class="btn btn-ghost btn-sm" data-remove-row="${idx}" aria-label="Remove row">&times;</button>
                    </td>
                </tr>`;
            })
            .join("");
        updateSummary();
    }

    reviewTableBody.addEventListener("change", (ev) => {
        const target = ev.target;
        const tr = target.closest("tr[data-row-idx]");
        if (!tr) return;
        const idx = Number(tr.getAttribute("data-row-idx"));
        const field = target.getAttribute("data-field");
        if (!field || !previewRows[idx]) return;

        if (field === "selected") {
            previewRows[idx].selected = target.checked;
        } else if (field === "type") {
            previewRows[idx].type = target.value;
            previewRows[idx].category_id = defaultCategoryIdForType(target.value);
            renderReviewTable();
            return;
        } else if (field === "category_id") {
            previewRows[idx].category_id = Number(target.value);
        } else {
            previewRows[idx][field] = target.value;
        }
        updateSummary();
    });

    reviewTableBody.addEventListener("input", (ev) => {
        const target = ev.target;
        const tr = target.closest("tr[data-row-idx]");
        if (!tr) return;
        const idx = Number(tr.getAttribute("data-row-idx"));
        const field = target.getAttribute("data-field");
        if (field && field !== "selected" && field !== "type" && field !== "category_id" && previewRows[idx]) {
            previewRows[idx][field] = target.value;
        }
    });

    reviewTableBody.addEventListener("click", (ev) => {
        const removeBtn = ev.target.closest("[data-remove-row]");
        if (!removeBtn) return;
        const idx = Number(removeBtn.getAttribute("data-remove-row"));
        previewRows.splice(idx, 1);
        renderReviewTable();
    });

    selectAllRows.addEventListener("change", () => {
        const checked = selectAllRows.checked;
        previewRows.forEach((r) => {
            r.selected = checked && !r.is_duplicate;
        });
        renderReviewTable();
    });

    clearRowsBtn.addEventListener("click", () => {
        previewRows = [];
        renderParseErrors([]);
        renderReviewTable();
        clearAlert();
    });

    addBlankRowBtn.addEventListener("click", () => {
        previewRows.push({
            selected: true,
            is_duplicate: false,
            duplicate_reason: "",
            type: "expense",
            tx_date: config.todayIso,
            title: "",
            amount: "",
            category_id: defaultCategoryIdForType("expense"),
            payment_method: "UPI",
            notes: "",
        });
        renderReviewTable();
    });

    async function checkDuplicatesOnServer() {
        if (!previewRows.length) return;
        try {
            const resp = await fetch(config.checkDupUrl, {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    "X-CSRF-Token": csrfToken,
                },
                body: JSON.stringify({ rows: previewRows }),
            });
            const data = await resp.json();
            if (!resp.ok) {
                showAlert("error", escapeHtml(data.error || "Could not check duplicates."));
                return;
            }
            previewRows = data.rows.map((r, i) => ({
                ...previewRows[i],
                is_duplicate: Boolean(r.is_duplicate),
                duplicate_reason: r.duplicate_reason || "",
                selected: r.is_duplicate ? false : previewRows[i].selected,
            }));
            renderReviewTable();
        } catch (_err) {
            showAlert("warning", "Network error while checking duplicates. Duplicates will still be skipped on save.");
        }
    }

    recheckDupBtn.addEventListener("click", checkDuplicatesOnServer);

    confirmSaveBtn.addEventListener("click", async () => {
        const selectedRows = previewRows.filter((r) => r.selected);
        if (!selectedRows.length) {
            showAlert("warning", "Select at least one row to save.");
            return;
        }

        confirmSaveBtn.disabled = true;
        clearAlert();

        try {
            const resp = await fetch(config.confirmUrl, {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    "X-CSRF-Token": csrfToken,
                },
                body: JSON.stringify({ rows: selectedRows }),
            });
            const data = await resp.json();

            if (!resp.ok && !data.inserted && !data.skipped_duplicates) {
                renderParseErrors(data.errors || []);
                showAlert("error", escapeHtml(data.error || "No rows could be saved. Please fix the highlighted issues."));
                confirmSaveBtn.disabled = false;
                return;
            }

            renderParseErrors(data.errors || []);
            const parts = [];
            parts.push(`<strong>${data.inserted || 0}</strong> transaction${data.inserted === 1 ? "" : "s"} saved`);
            if (data.skipped_duplicates) {
                parts.push(`<strong>${data.skipped_duplicates}</strong> duplicate${data.skipped_duplicates === 1 ? "" : "s"} skipped`);
            }
            if (data.budget_alerts) {
                parts.push(`${data.budget_alerts} budget alert${data.budget_alerts === 1 ? "" : "s"} added`);
            }
            const kind = data.errors && data.errors.length ? "warning" : "success";
            showAlert(
                kind,
                `${parts.join(" · ")}. <a href="${escapeHtml(config.transactionsUrl)}" style="text-decoration:underline;color:inherit;">View Transactions</a>`
            );

            if ((data.inserted || 0) > 0 && (!data.errors || data.errors.length === 0)) {
                previewRows = [];
                renderReviewTable();
            } else {
                await checkDuplicatesOnServer();
            }
        } catch (_err) {
            showAlert("error", "Could not save transactions. Please try again.");
        } finally {
            confirmSaveBtn.disabled = false;
            updateSummary();
        }
    });

    // ---------------- CSV Import ----------------

    async function handleCsvFile(file) {
        if (!file) return;
        clearAlert();
        renderParseErrors([]);
        const formData = new FormData();
        formData.append("file", file);

        try {
            const resp = await fetch(config.parseCsvUrl, {
                method: "POST",
                headers: { "X-CSRF-Token": csrfToken },
                body: formData,
            });
            const data = await resp.json();
            if (!resp.ok) {
                showAlert("error", escapeHtml(data.error || "Failed to parse CSV file."));
                return;
            }

            previewRows = (data.rows || []).map((r) => ({
                selected: !r.is_duplicate,
                is_duplicate: Boolean(r.is_duplicate),
                duplicate_reason: r.duplicate_reason || "",
                type: r.type,
                tx_date: r.tx_date,
                title: r.title,
                amount: r.amount,
                category_id: r.category_id || defaultCategoryIdForType(r.type),
                payment_method: r.payment_method || "UPI",
                notes: r.notes || "",
            }));

            renderParseErrors(data.row_errors || []);
            renderReviewTable();

            if (!previewRows.length) {
                showAlert("warning", "No valid transactions were found in this CSV.");
            } else {
                const dupNote = data.duplicate_count
                    ? ` ${data.duplicate_count} possible duplicate${data.duplicate_count === 1 ? "" : "s"} unchecked.`
                    : "";
                showAlert("info", `Parsed <strong>${previewRows.length}</strong> row${previewRows.length === 1 ? "" : "s"}.${dupNote} Review and click <strong>Confirm &amp; Save Selected</strong>.`);
            }
        } catch (_err) {
            showAlert("error", "Network error while reading CSV file.");
        } finally {
            csvFileInput.value = "";
        }
    }

    csvFileInput.addEventListener("change", () => {
        if (csvFileInput.files && csvFileInput.files[0]) {
            handleCsvFile(csvFileInput.files[0]);
        }
    });

    if (csvDropzone) {
        ["dragover", "dragenter"].forEach((name) => {
            csvDropzone.addEventListener(name, (e) => {
                e.preventDefault();
                csvDropzone.classList.add("dragover");
            });
        });
        ["dragleave", "drop"].forEach((name) => {
            csvDropzone.addEventListener(name, (e) => {
                e.preventDefault();
                csvDropzone.classList.remove("dragover");
            });
        });
        csvDropzone.addEventListener("drop", (e) => {
            const file = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
            if (file) handleCsvFile(file);
        });
    }

    downloadSampleCsvBtn.addEventListener("click", () => {
        const sample = [
            "Date,Description,Amount,Type,Category,Payment Method,Notes",
            `${config.todayIso},Canteen Lunch,140,expense,Food,UPI,Sample row`,
            `${config.todayIso},Monthly Stipend,5000,income,Pocket Money,Bank Transfer,Sample row`,
        ].join("\n");
        const blob = new Blob([sample], { type: "text/csv;charset=utf-8;" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = "smartspend_sample.csv";
        document.body.appendChild(a);
        a.click();
        a.remove();
        URL.revokeObjectURL(url);
    });

    // ---------------- Client-Side UPI Screenshot Scan (Tesseract.js) ----------------

    function revokePreviewUrl() {
        if (currentObjectUrl) {
            URL.revokeObjectURL(currentObjectUrl);
            currentObjectUrl = null;
        }
    }

    function clearSelectedImage() {
        revokePreviewUrl();
        currentImageFile = null;
        upiFileInput.value = "";
        upiScanBtn.disabled = true;
        upiClearBtn.disabled = true;
        ocrProgressWrap.style.display = "none";
        ocrPreviewWrap.innerHTML = `<span class="text-secondary" style="font-size:0.86rem;">Local browser preview (never uploaded)</span>`;
    }

    function selectImageFile(file) {
        if (!file) return;
        if (!file.type || !file.type.startsWith("image/")) {
            showAlert("error", "Please select a valid image file (PNG, JPG, WebP).");
            return;
        }
        clearAlert();
        revokePreviewUrl();
        currentImageFile = file;
        currentObjectUrl = URL.createObjectURL(file);
        ocrPreviewWrap.innerHTML = `
            <img src="${currentObjectUrl}" alt="Local UPI screenshot preview" class="ocr-preview-img">
            <span class="text-secondary" style="font-size:0.8rem;">${escapeHtml(file.name)} · stays in your browser</span>
        `;
        upiScanBtn.disabled = false;
        upiClearBtn.disabled = false;
    }

    upiFileInput.addEventListener("change", () => {
        if (upiFileInput.files && upiFileInput.files[0]) {
            selectImageFile(upiFileInput.files[0]);
        }
    });
    upiClearBtn.addEventListener("click", clearSelectedImage);
    window.addEventListener("beforeunload", revokePreviewUrl);

    if (upiDropzone) {
        ["dragover", "dragenter"].forEach((name) => {
            upiDropzone.addEventListener(name, (e) => {
                e.preventDefault();
                upiDropzone.classList.add("dragover");
            });
        });
        ["dragleave", "drop"].forEach((name) => {
            upiDropzone.addEventListener(name, (e) => {
                e.preventDefault();
                upiDropzone.classList.remove("dragover");
            });
        });
        upiDropzone.addEventListener("drop", (e) => {
            const file = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
            if (file) selectImageFile(file);
        });
    }

    function loadTesseract() {
        if (window.Tesseract) return Promise.resolve(window.Tesseract);
        if (tesseractLoaderPromise) return tesseractLoaderPromise;
        tesseractLoaderPromise = new Promise((resolve, reject) => {
            const script = document.createElement("script");
            script.src = TESSERACT_CDN;
            script.async = true;
            script.onload = () => {
                if (window.Tesseract) resolve(window.Tesseract);
                else reject(new Error("Tesseract.js loaded without global export."));
            };
            script.onerror = () => {
                tesseractLoaderPromise = null;
                reject(new Error("Could not load Tesseract.js from CDN. Check your internet connection."));
            };
            document.head.appendChild(script);
        });
        return tesseractLoaderPromise;
    }

    function parseUpiOcrText(rawText) {
        const text = (rawText || "").replace(/\r/g, "");
        const lines = text.split("\n").map((l) => l.trim()).filter(Boolean);
        const lowerFull = text.toLowerCase();

        // 1) Direction / type
        const isIncome =
            /\breceived from\b|\bcredited to\b|\bpaid you\b|\bcredit\b|\bmoney received\b/i.test(text) &&
            !/\bpaid to\b|\bdebited from\b/i.test(text);
        const type = isIncome ? "income" : "expense";

        // 2) Amount (prefer ₹ / Rs / INR patterns; ignore 12-digit UTRs)
        let amount = "";
        const currencyRegexes = [
            /(?:₹|rs\.?|inr)\s*([0-9]{1,3}(?:,[0-9]{2,3})*(?:\.[0-9]{1,2})?|[0-9]+(?:\.[0-9]{1,2})?)/gi,
            /\b([0-9]{1,3}(?:,[0-9]{2,3})+\.[0-9]{1,2})\b/g,
        ];
        for (const regex of currencyRegexes) {
            const matches = [];
            let m;
            while ((m = regex.exec(text)) !== null) {
                const val = parseFloat(m[1].replace(/,/g, ""));
                if (!Number.isNaN(val) && val > 0 && val < 10000000) {
                    matches.push(val);
                }
            }
            if (matches.length) {
                amount = matches[0].toFixed(2);
                break;
            }
        }

        // 3) Date (ISO, DD/MM/YYYY, DD MMM YYYY)
        let txDate = config.todayIso;
        const monthNames = {
            jan: "01", feb: "02", mar: "03", apr: "04", may: "05", jun: "06",
            jul: "07", aug: "08", sep: "09", sept: "09", oct: "10", nov: "11", dec: "12",
        };
        const mTextDate = text.match(/\b(\d{1,2})\s+(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*,?\s+(20\d{2})\b/i);
        const mIsoDate = text.match(/\b(20\d{2})[-/](\d{1,2})[-/](\d{1,2})\b/);
        const mDmyDate = text.match(/\b(\d{1,2})[-/](\d{1,2})[-/](20\d{2})\b/);
        if (mTextDate) {
            const d = mTextDate[1].padStart(2, "0");
            const mo = monthNames[mTextDate[2].toLowerCase()];
            txDate = `${mTextDate[3]}-${mo}-${d}`;
        } else if (mIsoDate) {
            txDate = `${mIsoDate[1]}-${mIsoDate[2].padStart(2, "0")}-${mIsoDate[3].padStart(2, "0")}`;
        } else if (mDmyDate) {
            txDate = `${mDmyDate[3]}-${mDmyDate[2].padStart(2, "0")}-${mDmyDate[1].padStart(2, "0")}`;
        }

        // 4) Merchant / Payee title
        let title = "";
        for (let i = 0; i < lines.length; i++) {
            const line = lines[i];
            const inlineMatch = line.match(/^(?:paid to|sent to|received from|to|from)\s+(.+)$/i);
            if (inlineMatch && inlineMatch[1].trim().length >= 2) {
                title = inlineMatch[1].trim();
                break;
            }
            if (/^(?:paid to|sent to|received from|payment to)$/i.test(line) && lines[i + 1]) {
                title = lines[i + 1].trim();
                break;
            }
        }
        if (!title) {
            const candidate = lines.find(
                (l) =>
                    l.length >= 3 &&
                    l.length <= 60 &&
                    !/^(success|completed|payment successful|transaction successful|upi|share|done|view details)$/i.test(l) &&
                    !/^[0-9₹rs.,:\s\-+/]+$/i.test(l)
            );
            title = candidate || "UPI Payment";
        }
        title = title.replace(/\s+/g, " ").slice(0, 120);

        // 5) UPI Reference / UTR for notes
        let notes = "";
        const utrMatch = text.match(/(?:utr|upi\s*(?:ref|transaction\s*id|id)|ref(?:\.|erence)?\s*(?:no|id)?\.?)\s*[:#-]?\s*([A-Za-z0-9]{8,22})/i);
        if (utrMatch) {
            notes = `UPI Ref: ${utrMatch[1]}`;
        } else if (/\b[0-9]{12}\b/.test(text)) {
            notes = `UPI Ref: ${text.match(/\b([0-9]{12})\b/)[1]}`;
        }

        // Hint app name into notes only if helpful
        let detectedApp = "";
        if (lowerFull.includes("phonepe")) detectedApp = "PhonePe";
        else if (lowerFull.includes("google pay") || lowerFull.includes("gpay")) detectedApp = "GPay";
        else if (lowerFull.includes("paytm")) detectedApp = "Paytm";
        else if (lowerFull.includes("bhim")) detectedApp = "BHIM";
        if (detectedApp) {
            notes = notes ? `${detectedApp} · ${notes}` : `${detectedApp} screenshot scan`;
        }

        return {
            selected: true,
            is_duplicate: false,
            duplicate_reason: "",
            type,
            tx_date: txDate,
            title,
            amount,
            category_id: categoryIdByHint(type, `${title} ${text}`),
            payment_method: "UPI",
            notes: notes.slice(0, 500),
        };
    }

    upiScanBtn.addEventListener("click", async () => {
        if (!currentImageFile) return;
        clearAlert();
        upiScanBtn.disabled = true;
        ocrProgressWrap.style.display = "block";
        ocrProgressFill.style.width = "5%";
        ocrProgressPct.textContent = "5%";
        ocrProgressLabel.textContent = "Loading Tesseract.js in browser...";

        try {
            const Tesseract = await loadTesseract();
            const result = await Tesseract.recognize(currentImageFile, "eng", {
                logger: (m) => {
                    if (m.status) {
                        ocrProgressLabel.textContent = m.status;
                    }
                    if (typeof m.progress === "number") {
                        const pct = Math.max(5, Math.min(100, Math.round(m.progress * 100)));
                        ocrProgressFill.style.width = `${pct}%`;
                        ocrProgressPct.textContent = `${pct}%`;
                    }
                },
            });

            const rawText = (result && result.data && result.data.text) || "";
            ocrRawText.value = rawText;
            ocrRawDetails.style.display = "block";

            const parsed = parseUpiOcrText(rawText);
            previewRows.push(parsed);
            renderReviewTable();
            await checkDuplicatesOnServer();

            // Free local image preview URL after scan (image is never uploaded)
            ocrProgressLabel.textContent = "Scan complete (image kept local only)";
            if (!parsed.amount) {
                showAlert("warning", "OCR finished, but no clear amount was detected. Please enter the amount manually before saving.");
            } else {
                showAlert("info", "Scanned locally in your browser. Please verify the merchant, amount, date, and category before clicking <strong>Confirm &amp; Save Selected</strong>.");
            }
        } catch (err) {
            showAlert("error", escapeHtml((err && err.message) || "OCR scan failed. Try a clearer image or add the row manually."));
            ocrProgressWrap.style.display = "none";
        } finally {
            upiScanBtn.disabled = !currentImageFile;
        }
    });
})();
