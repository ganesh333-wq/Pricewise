// ============================================================
// PriceWise – main.js
// ============================================================

// ─── Test Connection button ──────────────────────────────────────────────────
// Sends the key in the input field to Flask, shows result without page reload
document.addEventListener("DOMContentLoaded", function () {

    var testBtn = document.getElementById("testKeyBtn");
    if (testBtn) {
        testBtn.addEventListener("click", function () {
            var key    = document.getElementById("serperKeyInput").value.trim();
            var msgBox = document.getElementById("testResult");

            if (!key) {
                msgBox.innerHTML = '<span class="text-warning">⚠️ Please paste a key first.</span>';
                return;
            }

            msgBox.innerHTML = '<span class="text-muted"><span class="spinner-border spinner-border-sm me-1"></span>Testing...</span>';
            testBtn.disabled = true;

            var formData = new FormData();
            formData.append("serper_key", key);

            fetch("/profile/test-key", { method: "POST", body: formData })
                .then(function (res) { return res.json(); })
                .then(function (data) {
                    var colorMap = {
                        "valid":     "text-success",
                        "invalid":   "text-danger",
                        "exhausted": "text-warning",
                        "error":     "text-danger"
                    };
                    var cls = colorMap[data.status] || "text-secondary";
                    msgBox.innerHTML = '<span class="' + cls + '">' + data.message + '</span>';
                })
                .catch(function () {
                    msgBox.innerHTML = '<span class="text-danger">❌ Connection failed.</span>';
                })
                .finally(function () {
                    testBtn.disabled = false;
                });
        });
    }

    // ─── Password show/hide toggle ───────────────────────────────────────────
    document.querySelectorAll(".toggle-password").forEach(function (btn) {
        btn.addEventListener("click", function () {
            var input = document.querySelector(this.getAttribute("data-target"));
            if (input) {
                if (input.type === "password") {
                    input.type = "text";
                    this.querySelector("i").classList.replace("bi-eye-slash", "bi-eye");
                } else {
                    input.type = "password";
                    this.querySelector("i").classList.replace("bi-eye", "bi-eye-slash");
                }
            }
        });
    });

    // ─── Add to Cart buttons ─────────────────────────────────────────────────
    document.querySelectorAll(".btn-add-cart").forEach(function (btn) {
        btn.addEventListener("click", function () {
            var origHtml = btn.innerHTML;
            btn.disabled = true;

            fetch("/cart/add", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    name:          btn.dataset.name,
                    price:         btn.dataset.price,
                    price_display: btn.dataset.priceDisplay,
                    store:         btn.dataset.store,
                    url:           btn.dataset.url,
                    image:         btn.dataset.image,
                    rating:        btn.dataset.rating
                })
            })
            .then(function (r) {
                if (r.redirected) {
                    window.location.href = r.url;
                    return null;
                }
                return r.json();
            })
            .then(function (data) {
                if (!data) return;
                if (data.status === "ok") {
                    var badge = document.getElementById("navCartCount");
                    if (badge) {
                        badge.textContent = data.cart_count;
                        badge.classList.remove("d-none");
                    }
                    btn.innerHTML = '<i class="bi bi-check2 me-1"></i>Added';
                    btn.classList.remove("btn-warning");
                    btn.classList.add("btn-success", "text-white");
                    setTimeout(function () {
                        btn.innerHTML = origHtml;
                        btn.classList.remove("btn-success", "text-white");
                        btn.classList.add("btn-warning");
                        btn.disabled = false;
                    }, 1500);
                } else {
                    btn.disabled = false;
                }
            })
            .catch(function () {
                btn.disabled = false;
            });
        });
    });

    // ─── Results Page Filters & Sorting (Flipkart / Amazon style) ────────────
    var resultsGrid = document.getElementById("resultsGrid");
    if (resultsGrid) {
        var cards          = Array.from(resultsGrid.querySelectorAll(".product-col"));
        var storeListEl    = document.getElementById("storeFilterList");
        var smartContEl    = document.getElementById("smartFiltersContainer");
        var filterColEl    = document.getElementById("filterColumn");
        var resultsColEl   = document.getElementById("resultsColumn");
        var toggleFiltBtn  = document.getElementById("toggleFiltersBtn");
        var minPriceInput  = document.getElementById("minPriceInput");
        var maxPriceInput  = document.getElementById("maxPriceInput");
        var inStockChk     = document.getElementById("inStockOnly");
        var discountChk    = document.getElementById("discountOnly");
        var visibleCountEl = document.getElementById("visibleCount");
        var noMatchEl      = document.getElementById("noFilterMatch");
        var currentSort    = "relevance";

        // Toggle Hide / Show Filters
        if (toggleFiltBtn && filterColEl && resultsColEl) {
            toggleFiltBtn.addEventListener("click", function () {
                var hidden = filterColEl.classList.toggle("d-none");
                if (hidden) {
                    resultsColEl.classList.remove("col-lg-9");
                    resultsColEl.classList.add("col-12");
                    toggleFiltBtn.innerHTML = '<i class="bi bi-sliders me-1"></i>Show Filters';
                } else {
                    resultsColEl.classList.remove("col-12");
                    resultsColEl.classList.add("col-lg-9");
                    toggleFiltBtn.innerHTML = '<i class="bi bi-sliders me-1"></i>Hide Filters';
                }
            });
        }

        // Smart attribute extraction (Brand, RAM, Storage/ROM, Color, Size, Screen)
        var KNOWN_BRANDS = [
            "Apple", "Samsung", "OnePlus", "Google", "Xiaomi", "Redmi", "Poco",
            "Realme", "Vivo", "Oppo", "Nothing", "Motorola", "iQOO", "Sony",
            "JBL", "boAt", "Noise", "HP", "Dell", "Lenovo", "Asus", "Acer",
            "LG", "Philips", "Puma", "Nike", "Adidas", "Reebok", "Levi's",
            "Fossil", "Titan", "Casio", "Dyson", "IFB", "Daikin", "Hawkins",
            "Prestige", "Wakefit", "Yonex", "Steelbird", "Spigen"
        ];
        var KNOWN_COLORS = [
            "Black", "White", "Blue", "Pink", "Yellow", "Green", "Red",
            "Silver", "Gold", "Grey", "Gray", "Purple", "Cream", "Lavender",
            "Mint", "Titanium", "Obsidian", "Midnight", "Starlight", "Coral",
            "Teal", "Navy", "Brown", "Beige", "Orange"
        ];

        function extractSmartAttrs(text) {
            var attrs = { brand: [], ram: [], rom: [], color: [], size: [] };
            var t = text || "";

            KNOWN_BRANDS.forEach(function (b) {
                var re = new RegExp("\\b" + b.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "\\b", "i");
                if (re.test(t)) attrs.brand.push(b);
            });

            // RAM patterns (e.g. "8GB RAM", "12 GB RAM", "8GB/128GB")
            var ramMatches = t.match(/\b(2|3|4|6|8|12|16|24|32|64)\s*GB(?=\s*(?:RAM|Unified|\/))/gi) || [];
            ramMatches.forEach(function (m) {
                var norm = m.replace(/\s+/g, "").toUpperCase();
                if (attrs.ram.indexOf(norm) === -1) attrs.ram.push(norm);
            });

            // Storage / ROM patterns (e.g. 64GB, 128GB, 256GB, 512GB, 1TB, 2TB not followed by RAM)
            var romRegex = /\b(32\s*GB|64\s*GB|128\s*GB|256\s*GB|512\s*GB|1\s*TB|2\s*TB)(?!\s*RAM)\b/gi;
            var rm;
            while ((rm = romRegex.exec(t)) !== null) {
                var rNorm = rm[1].replace(/\s+/g, "").toUpperCase();
                if (attrs.rom.indexOf(rNorm) === -1) attrs.rom.push(rNorm);
            }

            // Colors
            KNOWN_COLORS.forEach(function (c) {
                var re = new RegExp("\\b" + c + "\\b", "i");
                if (re.test(t)) {
                    var normC = c === "Gray" ? "Grey" : c;
                    if (attrs.color.indexOf(normC) === -1) attrs.color.push(normC);
                }
            });

            // Shoe / Apparel sizes when mentioned with UK / Size
            var sizeMatches = t.match(/\b(?:UK|Size)\s*(\d{1,2}|XS|S|M|L|XL|XXL)\b/gi) || [];
            sizeMatches.forEach(function (s) {
                var sNorm = s.toUpperCase().replace(/\s+/g, " ");
                if (attrs.size.indexOf(sNorm) === -1) attrs.size.push(sNorm);
            });

            // Store on card for fast filtering
            return attrs;
        }

        var smartGroups = [
            { key: "brand", title: "Brand", values: [] },
            { key: "ram",   title: "RAM",   values: [] },
            { key: "rom",   title: "Internal Storage (ROM)", values: [] },
            { key: "color", title: "Color", values: [] },
            { key: "size",  title: "Size",  values: [] }
        ];

        cards.forEach(function (c) {
            var attrs = extractSmartAttrs(c.dataset.text || "");
            c._smartAttrs = attrs;
            smartGroups.forEach(function (g) {
                attrs[g.key].forEach(function (val) {
                    if (g.values.indexOf(val) === -1) g.values.push(val);
                });
            });
        });

        // Sort storage / RAM numerically when possible
        function sortSpecValues(arr) {
            return arr.sort(function (a, b) {
                var na = parseInt(a, 10) * (a.indexOf("TB") !== -1 ? 1024 : 1);
                var nb = parseInt(b, 10) * (b.indexOf("TB") !== -1 ? 1024 : 1);
                if (!isNaN(na) && !isNaN(nb)) return na - nb;
                return a.localeCompare(b);
            });
        }

        if (smartContEl) {
            smartGroups.forEach(function (g) {
                if (!g.values.length) return;
                if (g.key === "ram" || g.key === "rom") sortSpecValues(g.values);
                else g.values.sort();

                var grpDiv = document.createElement("div");
                grpDiv.className = "filter-group";
                var html = '<div class="filter-title">' + g.title + '</div><div class="d-flex flex-column gap-1">';
                g.values.forEach(function (val, idx) {
                    var safeId = "smart_" + g.key + "_" + idx;
                    var safeVal = val.replace(/"/g, "&quot;");
                    html +=
                        '<div class="form-check">' +
                            '<input class="form-check-input smart-filter-chk" type="checkbox" data-group="' + g.key + '" value="' + safeVal + '" id="' + safeId + '">' +
                            '<label class="form-check-label small" for="' + safeId + '">' + val + '</label>' +
                        '</div>';
                });
                html += '</div>';
                grpDiv.innerHTML = html;
                smartContEl.appendChild(grpDiv);
            });
        }

        // Build unique store checkboxes dynamically
        var stores = [];
        cards.forEach(function (c) {
            var s = c.dataset.store || "Store";
            if (stores.indexOf(s) === -1) stores.push(s);
        });
        stores.forEach(function (s, idx) {
            var div = document.createElement("div");
            div.className = "form-check";
            div.innerHTML =
                '<input class="form-check-input store-filter-chk" type="checkbox" value="' + s.replace(/"/g, "&quot;") + '" id="storeChk_' + idx + '">' +
                '<label class="form-check-label small" for="storeChk_' + idx + '">' + s + '</label>';
            storeListEl.appendChild(div);
        });

        function applyFiltersAndSort() {
            var checkedStores = Array.from(document.querySelectorAll(".store-filter-chk:checked")).map(function (el) { return el.value; });
            var activeSmart = {};
            document.querySelectorAll(".smart-filter-chk:checked").forEach(function (el) {
                var g = el.dataset.group;
                if (!activeSmart[g]) activeSmart[g] = [];
                activeSmart[g].push(el.value);
            });

            var minP = minPriceInput.value !== "" ? parseFloat(minPriceInput.value) : null;
            var maxP = maxPriceInput.value !== "" ? parseFloat(maxPriceInput.value) : null;
            var minRatingEl = document.querySelector(".rating-filter:checked");
            var minRating = minRatingEl ? parseFloat(minRatingEl.value) : 0;
            var needStock = inStockChk.checked;
            var needOffer = discountChk.checked;

            // Sort cards first
            var sorted = cards.slice().sort(function (a, b) {
                var pa = parseFloat(a.dataset.price) || 0;
                var pb = parseFloat(b.dataset.price) || 0;
                var ra = parseFloat(a.dataset.rating) || 0;
                var rb = parseFloat(b.dataset.rating) || 0;
                if (currentSort === "price_asc") {
                    if (pa <= 0 && pb > 0) return 1;
                    if (pb <= 0 && pa > 0) return -1;
                    return pa - pb;
                }
                if (currentSort === "price_desc") return pb - pa;
                if (currentSort === "rating_desc") return rb - ra;
                return parseInt(a.dataset.order, 10) - parseInt(b.dataset.order, 10);
            });

            var shown = 0;
            sorted.forEach(function (card) {
                resultsGrid.appendChild(card);
                var price = parseFloat(card.dataset.price) || 0;
                var rating = parseFloat(card.dataset.rating) || 0;
                var store = card.dataset.store || "";
                var avail = card.dataset.availability || "";
                var hasOffer = card.dataset.hasOffer === "1";

                var ok = true;
                if (checkedStores.length && checkedStores.indexOf(store) === -1) ok = false;

                // Smart group filters (AND across groups, OR within group)
                Object.keys(activeSmart).forEach(function (gKey) {
                    var wanted = activeSmart[gKey];
                    var cardVals = (card._smartAttrs && card._smartAttrs[gKey]) || [];
                    if (!wanted.some(function (w) { return cardVals.indexOf(w) !== -1; })) {
                        ok = false;
                    }
                });

                if (minP !== null && price < minP) ok = false;
                if (maxP !== null && price > maxP) ok = false;
                if (minRating > 0 && rating < minRating) ok = false;
                if (needStock && avail !== "In Stock") ok = false;
                if (needOffer && !hasOffer) ok = false;

                card.style.display = ok ? "" : "none";
                if (ok) shown += 1;
            });

            if (visibleCountEl) visibleCountEl.textContent = shown;
            if (noMatchEl) noMatchEl.style.display = shown === 0 ? "block" : "none";
        }

        function resetAllFilters() {
            document.querySelectorAll(".store-filter-chk, .smart-filter-chk").forEach(function (el) { el.checked = false; });
            minPriceInput.value = "";
            maxPriceInput.value = "";
            document.querySelectorAll(".price-preset-btn").forEach(function (b) { b.classList.remove("active"); });
            var rateAll = document.getElementById("rateAll");
            if (rateAll) rateAll.checked = true;
            inStockChk.checked = false;
            discountChk.checked = false;
            applyFiltersAndSort();
        }

        storeListEl.addEventListener("change", applyFiltersAndSort);
        if (smartContEl) smartContEl.addEventListener("change", applyFiltersAndSort);
        minPriceInput.addEventListener("input", applyFiltersAndSort);
        maxPriceInput.addEventListener("input", applyFiltersAndSort);
        inStockChk.addEventListener("change", applyFiltersAndSort);
        discountChk.addEventListener("change", applyFiltersAndSort);
        document.querySelectorAll(".rating-filter").forEach(function (r) {
            r.addEventListener("change", applyFiltersAndSort);
        });
        document.querySelectorAll(".price-preset-btn").forEach(function (btn) {
            btn.addEventListener("click", function () {
                document.querySelectorAll(".price-preset-btn").forEach(function (b) { b.classList.remove("active"); });
                btn.classList.add("active");
                minPriceInput.value = btn.dataset.min;
                maxPriceInput.value = btn.dataset.max;
                applyFiltersAndSort();
            });
        });
        document.querySelectorAll(".sort-btn").forEach(function (btn) {
            btn.addEventListener("click", function () {
                document.querySelectorAll(".sort-btn").forEach(function (b) { b.classList.remove("active"); });
                btn.classList.add("active");
                currentSort = btn.dataset.sort;
                applyFiltersAndSort();
            });
        });
        var clearBtn = document.getElementById("clearFiltersBtn");
        var resetInlineBtn = document.getElementById("resetFiltersInlineBtn");
        if (clearBtn) clearBtn.addEventListener("click", resetAllFilters);
        if (resetInlineBtn) resetInlineBtn.addEventListener("click", resetAllFilters);
    }
});
