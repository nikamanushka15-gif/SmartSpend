/* SmartSpend Smart Shopping UI (Leaflet + Overpass + SerpApi India, XSS-safe DOM rendering) */

(function () {
    "use strict";

    const queryEl = document.getElementById("shoppingQuery");
    const latEl = document.getElementById("shopLat");
    const lonEl = document.getElementById("shopLon");
    const radiusEl = document.getElementById("shopRadius");
    const locateBtn = document.getElementById("locateBtn");
    const nearbyBtn = document.getElementById("searchNearbyBtn");
    const onlineBtn = document.getElementById("searchOnlineBtn");
    const nearbySortEl = document.getElementById("nearbySort");
    const onlineSortEl = document.getElementById("onlineSort");
    const nearbyStatus = document.getElementById("nearbyStatus");
    const onlineStatus = document.getElementById("onlineStatus");
    const nearbyResults = document.getElementById("nearbyResults");
    const onlineResults = document.getElementById("onlineResults");
    const nearbyCacheBadge = document.getElementById("nearbyCacheBadge");
    const onlineCacheBadge = document.getElementById("onlineCacheBadge");
    const smartRecCard = document.getElementById("smartRecCard");
    const smartRecGrid = document.getElementById("smartRecGrid");
    const smartRecMethod = document.getElementById("smartRecMethod");

    if (!queryEl || !nearbyResults || !onlineResults) return;

    let map = null;
    let markerLayer = null;
    let lastNearby = null;
    let lastOnline = null;

    function initMap(lat, lon) {
        if (typeof window.L === "undefined") return;
        if (!map) {
            map = window.L.map("osmMap").setView([lat, lon], 13);
            window.L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
                maxZoom: 19,
                attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener noreferrer">OpenStreetMap contributors</a>',
            }).addTo(map);
            markerLayer = window.L.layerGroup().addTo(map);
        } else {
            map.setView([lat, lon], 13);
            markerLayer.clearLayers();
        }
    }

    function setStatus(container, message, tone, onRetry) {
        container.innerHTML = "";
        if (!message) return;
        const div = document.createElement("div");
        div.className = `alert alert-${tone || "info"}`;
        div.style.marginBottom = "12px";
        div.style.justifyContent = "space-between";
        div.style.flexWrap = "wrap";
        const span = document.createElement("span");
        span.textContent = message;
        div.appendChild(span);
        if (typeof onRetry === "function") {
            const retryBtn = document.createElement("button");
            retryBtn.type = "button";
            retryBtn.className = "btn btn-secondary btn-sm";
            retryBtn.textContent = "Retry";
            retryBtn.addEventListener("click", onRetry);
            div.appendChild(retryBtn);
        }
        container.appendChild(div);
    }

    function createMetaLine(label, value) {
        const p = document.createElement("p");
        p.className = "shop-meta-line";
        const strong = document.createElement("strong");
        strong.textContent = `${label}: `;
        p.appendChild(strong);
        p.appendChild(document.createTextNode(value));
        return p;
    }

    function renderRecommendations() {
        smartRecGrid.innerHTML = "";
        const cards = [];

        if (lastNearby && lastNearby.nearest_store) {
            const s = lastNearby.nearest_store;
            cards.push({
                label: "Nearest Physical Store",
                title: s.name,
                value: `${s.distance_label} · Price unavailable`,
                sub: s.address,
                badge: "OpenStreetMap",
                badgeClass: "badge-phase",
            });
        }

        const recs = lastOnline && lastOnline.recommendations ? lastOnline.recommendations : {};
        if (recs.cheapest) {
            cards.push({
                label: "Lowest Listed Online Price",
                title: recs.cheapest.title,
                value: recs.cheapest.price_display,
                sub: recs.cheapest.seller,
                badge: "SerpApi Listing",
                badgeClass: "badge-phase",
            });
        }
        if (recs.highest_rated) {
            cards.push({
                label: "Highest-Rated Online Option",
                title: recs.highest_rated.title,
                value: `${recs.highest_rated.rating_display} · ${recs.highest_rated.price_display}`,
                sub: recs.highest_rated.seller,
                badge: "Rated",
                badgeClass: "badge-phase",
            });
        }
        if (recs.best_value) {
            const bv = recs.best_value;
            cards.push({
                label: "Best Overall Value (Online)",
                title: bv.title,
                value: `${bv.price_display} · ${bv.rating_display}`,
                sub: bv.value_score !== null ? `Score: ${bv.value_score}/100 (${bv.seller})` : bv.seller,
                badge: "Value Score",
                badgeClass: "badge-income",
            });
        }

        if (!cards.length) {
            smartRecCard.style.display = "none";
            return;
        }

        smartRecCard.style.display = "block";
        smartRecMethod.textContent = recs.value_method || "Physical stores and online offers are shown separately because OSM does not include prices or ratings.";

        cards.forEach((c) => {
            const item = document.createElement("div");
            item.className = "comparison-item";
            const top = document.createElement("div");
            top.style.display = "flex";
            top.style.justifyContent = "space-between";
            top.style.gap = "8px";
            const lbl = document.createElement("span");
            lbl.className = "strip-label";
            lbl.textContent = c.label;
            const badge = document.createElement("span");
            badge.className = `badge ${c.badgeClass}`;
            badge.textContent = c.badge;
            top.appendChild(lbl);
            top.appendChild(badge);

            const title = document.createElement("strong");
            title.style.fontSize = "13.5px";
            title.textContent = c.title;

            const val = document.createElement("span");
            val.className = "tabular text-accent";
            val.style.fontWeight = "650";
            val.textContent = c.value;

            const sub = document.createElement("span");
            sub.className = "text-muted";
            sub.style.fontSize = "11.5px";
            sub.textContent = c.sub;

            item.appendChild(top);
            item.appendChild(title);
            item.appendChild(val);
            item.appendChild(sub);
            smartRecGrid.appendChild(item);
        });
    }

    function renderNearbyStores(data, userLat, userLon) {
        nearbyResults.innerHTML = "";
        nearbyCacheBadge.style.display = data.cached ? "inline-flex" : "none";
        lastNearby = data;

        if (!data.stores || !data.stores.length) {
            setStatus(nearbyStatus, "No matching shops found in this radius on OpenStreetMap. Try a larger radius or search Google Maps.", "info");
            const emptyBox = document.createElement("div");
            emptyBox.className = "empty-state";
            const emptyTitle = document.createElement("p");
            emptyTitle.className = "empty-title";
            emptyTitle.textContent = "No matching shops found on OpenStreetMap";
            const emptyDesc = document.createElement("p");
            emptyDesc.className = "empty-desc";
            emptyDesc.textContent = "SmartSpend never invents shops. You can check the same keyword and location directly on Google Maps.";
            emptyBox.appendChild(emptyTitle);
            emptyBox.appendChild(emptyDesc);
            const fallbackUrl = data.google_maps_search_url ||
                `https://www.google.com/maps/search/${encodeURIComponent(queryEl.value.trim())}/@${userLat.toFixed(5)},${userLon.toFixed(5)},15z`;
            const gmLink = document.createElement("a");
            gmLink.href = fallbackUrl;
            gmLink.target = "_blank";
            gmLink.rel = "noopener noreferrer";
            gmLink.className = "btn btn-primary btn-sm";
            gmLink.textContent = "Search on Google Maps";
            emptyBox.appendChild(gmLink);
            nearbyResults.appendChild(emptyBox);
            renderRecommendations();
            return;
        }

        setStatus(nearbyStatus, `Found ${data.count} nearby place(s) via ${data.provider}.`, "success");
        initMap(userLat, userLon);

        if (map && markerLayer && typeof window.L !== "undefined") {
            const bounds = [[userLat, userLon]];
            window.L.circleMarker([userLat, userLon], {
                radius: 7,
                color: "#38bdf8",
                fillColor: "#2563eb",
                fillOpacity: 0.9,
            }).bindPopup("Your location").addTo(markerLayer);

            data.stores.forEach((s) => {
                bounds.push([s.lat, s.lon]);
                const popup = document.createElement("div");
                const nameEl = document.createElement("strong");
                nameEl.textContent = s.name;
                popup.appendChild(nameEl);
                popup.appendChild(document.createElement("br"));
                popup.appendChild(document.createTextNode(`${s.distance_label} · ${s.opening_hours}`));
                window.L.marker([s.lat, s.lon]).bindPopup(popup).addTo(markerLayer);
            });
            map.fitBounds(bounds, { padding: [24, 24] });
        }

        data.stores.forEach((s) => {
            const card = document.createElement("article");
            card.className = "shop-card";

            const head = document.createElement("div");
            head.className = "shop-card-head";
            const name = document.createElement("h3");
            name.className = "shop-card-title";
            name.textContent = s.name;
            const dist = document.createElement("span");
            dist.className = "badge badge-phase tabular";
            dist.textContent = s.distance_label;
            head.appendChild(name);
            head.appendChild(dist);

            card.appendChild(head);
            card.appendChild(createMetaLine("Type", s.category));
            card.appendChild(createMetaLine("Address", s.address));
            card.appendChild(createMetaLine("Hours", s.opening_hours));
            card.appendChild(createMetaLine("Rating", s.rating_label));
            card.appendChild(createMetaLine("Price", s.price_label));

            const foot = document.createElement("div");
            foot.className = "shop-card-foot";
            const dirLink = document.createElement("a");
            dirLink.href = s.directions_url;
            dirLink.target = "_blank";
            dirLink.rel = "noopener noreferrer";
            dirLink.className = "btn btn-secondary btn-sm";
            dirLink.textContent = "Directions (OSM)";
            foot.appendChild(dirLink);
            card.appendChild(foot);

            nearbyResults.appendChild(card);
        });

        renderRecommendations();
    }

    function renderOnlineProducts(data) {
        onlineResults.innerHTML = "";
        onlineCacheBadge.style.display = data.cached ? "inline-flex" : "none";
        lastOnline = data;

        if (!data.products || !data.products.length) {
            setStatus(onlineStatus, "No online products returned for that query.", "info");
            renderRecommendations();
            return;
        }

        setStatus(onlineStatus, `Showing ${data.count} product(s) from ${data.provider}${data.cached ? " (cached)" : ""}.`, "success");

        data.products.forEach((p) => {
            const card = document.createElement("article");
            card.className = "shop-card product-card";

            if (p.image) {
                const img = document.createElement("img");
                img.src = p.image;
                img.alt = p.title;
                img.className = "product-thumb";
                img.loading = "lazy";
                img.referrerPolicy = "no-referrer";
                card.appendChild(img);
            }

            const body = document.createElement("div");
            body.style.flex = "1";
            body.style.minWidth = "0";

            const title = document.createElement("h3");
            title.className = "shop-card-title";
            title.textContent = p.title;
            body.appendChild(title);

            const priceRow = document.createElement("div");
            priceRow.style.display = "flex";
            priceRow.style.alignItems = "center";
            priceRow.style.gap = "8px";
            priceRow.style.margin = "6px 0";
            const price = document.createElement("strong");
            price.className = p.price_verified ? "tabular text-positive" : "text-muted";
            price.textContent = p.price_display;
            priceRow.appendChild(price);
            if (!p.price_verified) {
                const prov = document.createElement("span");
                prov.className = "badge";
                prov.textContent = "Unavailable";
                priceRow.appendChild(prov);
            }
            body.appendChild(priceRow);

            body.appendChild(createMetaLine("Seller", p.seller));
            const ratingText = p.reviews ? `${p.rating_display} (${p.reviews} reviews)` : p.rating_display;
            body.appendChild(createMetaLine("Rating", ratingText));
            if (p.delivery) body.appendChild(createMetaLine("Delivery", p.delivery));

            const foot = document.createElement("div");
            foot.className = "shop-card-foot";
            if (p.link) {
                const link = document.createElement("a");
                link.href = p.link;
                link.target = "_blank";
                link.rel = "noopener noreferrer";
                link.className = "btn btn-primary btn-sm";
                link.textContent = "View Product";
                foot.appendChild(link);
            }
            const watchBtn = document.createElement("button");
            watchBtn.type = "button";
            watchBtn.className = "btn btn-secondary btn-sm";
            watchBtn.textContent = "Watch Price";
            watchBtn.addEventListener("click", () => {
                const qEl = document.getElementById("pwQuery");
                const tEl = document.getElementById("pwTitle");
                const sEl = document.getElementById("pwSeller");
                const lEl = document.getElementById("pwLink");
                const pEl = document.getElementById("pwTarget");
                const sec = document.getElementById("price-watch-section");
                if (qEl) qEl.value = queryEl.value.trim();
                if (tEl) tEl.value = p.title || "";
                if (sEl) sEl.value = p.seller || "";
                if (lEl) lEl.value = p.link || "";
                if (pEl && p.extracted_price) pEl.value = Math.max(1, Math.floor(p.extracted_price * 0.9));
                if (sec) sec.scrollIntoView({ behavior: "smooth", block: "start" });
            });
            foot.appendChild(watchBtn);
            body.appendChild(foot);

            card.appendChild(body);
            onlineResults.appendChild(card);
        });

        renderRecommendations();
    }

    function runNearbySearch() {
        const query = queryEl.value.trim();
        const lat = parseFloat(latEl.value);
        const lon = parseFloat(lonEl.value);
        if (query.length < 2) {
            setStatus(nearbyStatus, "Enter a search term (at least 2 characters) first.", "warning");
            return;
        }
        if (Number.isNaN(lat) || Number.isNaN(lon)) {
            setStatus(nearbyStatus, "Click 'Use My Location' or enter latitude and longitude under Location controls.", "warning");
            return;
        }

        nearbyBtn.disabled = true;
        setStatus(nearbyStatus, "Searching OpenStreetMap Overpass API...", "info");

        fetch("/api/shopping/nearby", {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "Accept": "application/json",
                "X-CSRF-Token": window.SmartSpend.getCsrfToken(),
            },
            body: JSON.stringify({
                query,
                lat,
                lon,
                radius_m: parseInt(radiusEl.value || "2000", 10),
                sort: nearbySortEl.value,
            }),
        })
            .then(async (res) => {
                const data = await res.json().catch(() => ({}));
                if (!res.ok || !data.ok) {
                    setStatus(
                        nearbyStatus,
                        data.error || "Nearby search failed.",
                        "error",
                        data.can_retry || res.status >= 500 ? runNearbySearch : null
                    );
                    return;
                }
                renderNearbyStores(data, lat, lon);
            })
            .catch(() => {
                setStatus(nearbyStatus, "Network error while searching nearby stores.", "error", runNearbySearch);
            })
            .finally(() => {
                nearbyBtn.disabled = false;
            });
    }

    function runOnlineSearch() {
        const query = queryEl.value.trim();
        if (query.length < 2) {
            setStatus(onlineStatus, "Enter a search term (at least 2 characters) first.", "warning");
            return;
        }

        onlineBtn.disabled = true;
        setStatus(onlineStatus, "Searching online products...", "info");

        fetch("/api/shopping/online", {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "Accept": "application/json",
                "X-CSRF-Token": window.SmartSpend.getCsrfToken(),
            },
            body: JSON.stringify({ query, sort: onlineSortEl.value }),
        })
            .then(async (res) => {
                const data = await res.json().catch(() => ({}));
                if (data.status === "not_connected" || data.status === "demo_disabled") {
                    setStatus(onlineStatus, data.error, "warning");
                    return;
                }
                if (!res.ok || !data.ok) {
                    setStatus(onlineStatus, data.error || "Online search failed.", "error");
                    return;
                }
                renderOnlineProducts(data);
            })
            .catch(() => {
                setStatus(onlineStatus, "Network error while searching online products.", "error");
            })
            .finally(() => {
                onlineBtn.disabled = false;
            });
    }

    if (locateBtn) {
        locateBtn.addEventListener("click", () => {
            if (!navigator.geolocation) {
                setStatus(nearbyStatus, "Geolocation is not supported by this browser. Enter coordinates manually under Location controls.", "warning");
                return;
            }
            setStatus(nearbyStatus, "Requesting location permission...", "info");
            navigator.geolocation.getCurrentPosition(
                (pos) => {
                    latEl.value = pos.coords.latitude.toFixed(5);
                    lonEl.value = pos.coords.longitude.toFixed(5);
                    initMap(pos.coords.latitude, pos.coords.longitude);
                    if (queryEl.value.trim().length >= 2) {
                        runNearbySearch();
                    } else {
                        setStatus(nearbyStatus, "Location saved! Enter a search term and click 'Find Nearby Shops' or pick a quick chip.", "success");
                    }
                },
                () => {
                    setStatus(nearbyStatus, "Location permission denied. You can still enter latitude/longitude manually under Location controls.", "warning");
                },
                { timeout: 10000 }
            );
        });
    }

    if (nearbyBtn) nearbyBtn.addEventListener("click", runNearbySearch);
    if (onlineBtn) onlineBtn.addEventListener("click", runOnlineSearch);
    if (nearbySortEl) nearbySortEl.addEventListener("change", () => { if (lastNearby) runNearbySearch(); });
    if (onlineSortEl) onlineSortEl.addEventListener("change", () => { if (lastOnline) runOnlineSearch(); });

    document.querySelectorAll("[data-quick-shop]").forEach((chip) => {
        chip.addEventListener("click", () => {
            queryEl.value = chip.getAttribute("data-quick-shop") || "";
            if (latEl.value && lonEl.value) runNearbySearch();
            if (window.SMARTSPEND_SERPAPI_CONNECTED) runOnlineSearch();
        });
    });

    // Voice Search (Web Speech API: en-IN, mr-IN, hi-IN)
    const voiceBtn = document.getElementById("voiceSearchBtn");
    const voiceLabel = document.getElementById("voiceSearchLabel");
    const voiceLangEl = document.getElementById("voiceLang");
    const voiceStatus = document.getElementById("voiceStatus");
    const SpeechRecognitionAPI = window.SpeechRecognition || window.webkitSpeechRecognition;

    if (voiceBtn && voiceStatus) {
        if (!SpeechRecognitionAPI) {
            voiceBtn.addEventListener("click", () => {
                setStatus(
                    voiceStatus,
                    "Voice search is not supported in this browser. Try Chrome or Edge, or type your search instead.",
                    "warning"
                );
            });
            voiceBtn.setAttribute("title", "Voice search not supported in this browser");
        } else {
            let recognition = null;
            let listening = false;
            let gotResult = false;
            let silenceTimer = null;

            function setListeningState(active) {
                listening = active;
                voiceBtn.setAttribute("aria-pressed", active ? "true" : "false");
                voiceBtn.classList.toggle("btn-voice-listening", active);
                if (voiceLabel) voiceLabel.textContent = active ? "Listening..." : "Voice";
            }

            function clearSilenceTimer() {
                if (silenceTimer) {
                    clearTimeout(silenceTimer);
                    silenceTimer = null;
                }
            }

            function triggerSearchFromVoice(transcript, lang) {
                const cleaned = transcript.replace(/[।.,!?]+$/g, "").trim().slice(0, 80);
                if (!cleaned) {
                    setStatus(voiceStatus, "No speech detected. Please tap Voice and speak clearly.", "warning");
                    return;
                }
                queryEl.value = cleaned;

                const hasCoords = Boolean(latEl.value && lonEl.value);
                const canOnline = Boolean(window.SMARTSPEND_SERPAPI_CONNECTED);

                if (hasCoords || canOnline) {
                    setStatus(voiceStatus, `Recognised (${lang}): "${cleaned}" — searching...`, "success");
                    if (hasCoords) runNearbySearch();
                    if (canOnline) runOnlineSearch();
                } else {
                    setStatus(
                        voiceStatus,
                        `Recognised (${lang}): "${cleaned}". Click "Use My Location" or "Compare Online" to search.`,
                        "success"
                    );
                }
            }

            voiceBtn.addEventListener("click", () => {
                if (listening && recognition) {
                    clearSilenceTimer();
                    recognition.stop();
                    return;
                }

                const lang = voiceLangEl ? voiceLangEl.value : "en-IN";
                gotResult = false;
                recognition = new SpeechRecognitionAPI();
                recognition.lang = lang;
                recognition.interimResults = false;
                recognition.maxAlternatives = 1;
                recognition.continuous = false;

                recognition.onstart = () => {
                    setListeningState(true);
                    setStatus(voiceStatus, `Listening (${lang})... speak a product or shop name.`, "info");
                    clearSilenceTimer();
                    silenceTimer = setTimeout(() => {
                        if (listening && !gotResult && recognition) {
                            recognition.stop();
                            setStatus(voiceStatus, "No speech detected (timed out). Tap Voice and try again.", "warning");
                        }
                    }, 7000);
                };

                recognition.onresult = (event) => {
                    gotResult = true;
                    clearSilenceTimer();
                    const res = event.results && event.results[0] && event.results[0][0];
                    const transcript = res && res.transcript ? res.transcript : "";
                    triggerSearchFromVoice(transcript, lang);
                };

                recognition.onerror = (event) => {
                    clearSilenceTimer();
                    const code = event && event.error ? event.error : "unknown";
                    if (code === "not-allowed" || code === "service-not-allowed") {
                        gotResult = true;
                        setStatus(
                            voiceStatus,
                            "Microphone permission was denied. Allow microphone access in your browser settings and try again.",
                            "error"
                        );
                    } else if (code === "no-speech") {
                        gotResult = true;
                        setStatus(voiceStatus, "No speech detected. Please tap Voice and speak clearly.", "warning");
                    } else if (code === "audio-capture") {
                        gotResult = true;
                        setStatus(voiceStatus, "No microphone was found on this device.", "error");
                    } else if (code === "network") {
                        gotResult = true;
                        setStatus(voiceStatus, "Voice recognition network error. Check your connection and try again.", "error");
                    } else if (code !== "aborted") {
                        gotResult = true;
                        setStatus(voiceStatus, "Could not capture voice input. Please try again or type your search.", "warning");
                    }
                };

                recognition.onend = () => {
                    clearSilenceTimer();
                    setListeningState(false);
                    if (!gotResult) {
                        setStatus(voiceStatus, "No speech detected. Please tap Voice and try again.", "warning");
                    }
                };

                try {
                    recognition.start();
                } catch (_err) {
                    clearSilenceTimer();
                    setListeningState(false);
                    setStatus(voiceStatus, "Could not start voice search. Please try again.", "error");
                }
            });
        }
    }

    // Show clean default map centered on India until user approves location
    initMap(20.5937, 78.9629);
    if (map) map.setZoom(4);
})();
