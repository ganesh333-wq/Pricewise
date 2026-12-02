import re
import requests
from urllib.parse import quote_plus
from utils.normalizer import (
    clean_price, clean_rating, clean_availability, clean_discount,
    extract_model_codes, clean_search_query, score_product_match,
)
from config import Config


SERPER_ENDPOINT        = "https://google.serper.dev/shopping"
SERPER_SEARCH_ENDPOINT = "https://google.serper.dev/search"
SERPER_IMAGES_ENDPOINT = "https://google.serper.dev/images"


# ─── Direct store search URLs (fallback if organic lookup finds nothing) ─────
STORE_SEARCH_URLS = {
    "amazon":           "https://www.amazon.in/s?k={}",
    "flipkart":         "https://www.flipkart.com/search?q={}",
    "myntra":           "https://www.myntra.com/{}",
    "ajio":             "https://www.ajio.com/search/?text={}",
    "nykaa fashion":    "https://www.nykaafashion.com/catalogsearch/result/?q={}",
    "nykaa":            "https://www.nykaa.com/search/result/?q={}",
    "titan":            "https://www.titan.co.in/search?q={}",
    "fastrack":         "https://www.fastrack.in/search?q={}",
    "meesho":           "https://www.meesho.com/search?q={}",
    "snapdeal":         "https://www.snapdeal.com/search?keyword={}",
    "jiomart":          "https://www.jiomart.com/search/{}",
    "croma":            "https://www.croma.com/searchB?q={}",
    "reliance digital": "https://www.reliancedigital.in/search?q={}",
    "tatacliq":         "https://www.tatacliq.com/search/?searchCategory=all&text={}",
    "tata cliq":        "https://www.tatacliq.com/search/?searchCategory=all&text={}",
    "vijay sales":      "https://www.vijaysales.com/search/{}",
    "samsung shop":     "https://www.samsung.com/in/search/?searchvalue={}",
    "apple":            "https://www.apple.com/in/shop/buy/search/{}",
    "imagine":          "https://www.imagineonline.store/catalogsearch/result/?q={}",
    "cashify":          "https://www.cashify.in/search?q={}",
    "puma":             "https://in.puma.com/in/en/search?q={}",
    "nike":             "https://www.nike.com/in/w?q={}",
    "adidas":           "https://www.adidas.co.in/search?q={}",
    "decathlon":        "https://www.decathlon.in/search?query={}",
    "firstcry":         "https://www.firstcry.com/search?q={}",
}

STORE_DOMAINS = {
    "amazon":           "amazon.in",
    "flipkart":         "flipkart.com",
    "myntra":           "myntra.com",
    "ajio":             "ajio.com",
    "nykaa fashion":    "nykaafashion.com",
    "nykaa":            "nykaa.com",
    "titan":            "titan.co.in",
    "fastrack":         "fastrack.in",
    "helios":           "helioswatchstore.com",
    "meesho":           "meesho.com",
    "snapdeal":         "snapdeal.com",
    "jiomart":          "jiomart.com",
    "croma":            "croma.com",
    "reliance digital": "reliancedigital.in",
    "tatacliq":         "tatacliq.com",
    "tata cliq":        "tatacliq.com",
    "vijay sales":      "vijaysales.com",
    "samsung shop":     "samsung.com/in",
    "apple":            "apple.com/in",
    "imagine":          "imagineonline.store",
    "cashify":          "cashify.in",
    "puma":             "in.puma.com",
    "nike":             "nike.com/in",
    "adidas":           "adidas.co.in",
    "decathlon":        "decathlon.in",
    "firstcry":         "firstcry.com",
    "boat":             "boat-lifestyle.com",
}


def _get_store_url(store_name, product_name):
    """
    Build a direct search URL on the actual store website.
    Falls back to a Google search scoped to the store domain.
    """
    store_lower = store_name.lower()
    encoded = quote_plus(product_name)

    for key, url_template in STORE_SEARCH_URLS.items():
        if key in store_lower:
            return url_template.format(encoded)

    # Fallback: Google search scoped to the store (opens real store pages)
    return f"https://www.google.com/search?q={encoded}+site:{quote_plus(store_name)}"


def _extract_organic_availability(item):
    """Inspect snippet and structured attributes of a Serper organic item for stock status."""
    parts = [item.get("title", ""), item.get("snippet", "")]
    attrs = item.get("attributes")
    if isinstance(attrs, dict):
        for k, v in attrs.items():
            parts.append(f"{k}: {v}")
    return clean_availability(" ".join(str(p) for p in parts if p))


def _resolve_store_domain(store_name):
    """Map a store name or URL string to its canonical domain (longest match first)."""
    store_lower = (store_name or "").lower().replace("https://", "").replace("http://", "").replace("www.", "").strip("/")
    for key in sorted(STORE_DOMAINS.keys(), key=len, reverse=True):
        if key in store_lower:
            return STORE_DOMAINS[key]
    if "." in store_lower and " " not in store_lower:
        return store_lower.split("/")[0]
    return None


def _score_organic_result(item, product_name, model_codes):
    """Rank Google Search organic results so exact product pages beat wrong models/search pages."""
    link = (item.get("link") or "").lower()
    title = (item.get("title") or "").lower()
    snippet = (item.get("snippet") or "").lower()
    combined = f"{link} {title} {snippet}"

    score = 0.0
    for mc in model_codes:
        if mc in combined:
            score += 100.0

    product_markers = ("/p/", "/dp/", "/gp/product/", "/p-", "/product/", "/products/", "/buy/", ".html")
    if any(m in link for m in product_markers):
        score += 20.0
    if any(bad in link for bad in ("/search", "/s?", "catalogsearch", "/collection", "/collections/", "google.com/")):
        score -= 100.0

    q_words = [w for w in re.findall(r"[a-z0-9]+", product_name.lower()) if len(w) > 1]
    if q_words:
        hits = sum(1 for w in q_words if w in combined)
        score += 25.0 * (hits / len(q_words))

    return score


def resolve_product_info(store_name, product_name, api_key, fallback_url="#", query_hint=""):
    """
    Resolve the exact single product listing URL, page description snippet,
    and availability status on the store's website using Serper Google Search.
    Returns: {"url": str, "description": str, "availability": str}
    """
    if not api_key or not product_name:
        return {"url": fallback_url, "description": "", "availability": "In Stock"}

    domain = _resolve_store_domain(store_name)
    hint_clean = clean_search_query(query_hint or product_name)
    model_codes = extract_model_codes(f"{query_hint} {product_name}")

    if model_codes and domain:
        query = f"{model_codes[0]} {hint_clean} site:{domain}"
    elif domain:
        query = f"{hint_clean} site:{domain}"
    else:
        query = f"{hint_clean} {store_name}"

    try:
        resp = requests.post(
            SERPER_SEARCH_ENDPOINT,
            headers={"X-API-KEY": api_key, "Content-Type": "application/json"},
            json={"q": query, "gl": "in", "hl": "en", "num": 6},
            timeout=12,
        )
        if resp.status_code != 200:
            return {"url": fallback_url, "description": "", "availability": "In Stock"}

        organic = resp.json().get("organic", [])
        if not organic:
            return {"url": fallback_url, "description": "", "availability": "In Stock"}

        best = max(organic, key=lambda it: _score_organic_result(it, hint_clean, model_codes))
        return {
            "url": best.get("link") or fallback_url,
            "description": best.get("snippet", ""),
            "availability": _extract_organic_availability(best),
        }
    except Exception:
        return {"url": fallback_url, "description": "", "availability": "In Stock"}


def resolve_product_url(store_name, product_name, api_key, fallback_url="#", query_hint=""):
    """Convenience wrapper returning only the resolved product URL."""
    return resolve_product_info(store_name, product_name, api_key, fallback_url, query_hint=query_hint)["url"]


def search_products(query, api_key, stores=None):
    """
    Search Google Shopping via Serper.dev API.

    Args:
        query   : product search term (e.g. "Samsung Galaxy S23")
        api_key : Serper.dev API key
        stores  : list of store name keywords to filter
                  (e.g. ["amazon", "flipkart"])
                  If None → uses Config.ALLOWED_STORES

    Returns:
        list of product dicts, sorted by price low→high
        empty list [] on error
    """

    if not api_key:
        return []

    allowed = stores if stores else Config.ALLOWED_STORES

    headers = {
        "X-API-KEY":    api_key,
        "Content-Type": "application/json"
    }

    payload = {
        "q":   query,
        "gl":  "in",    # India
        "hl":  "en",
        "num": 40       # Fetch 40 so after filtering we still have enough
    }

    try:
        response = requests.post(
            SERPER_ENDPOINT,
            headers=headers,
            json=payload,
            timeout=10
        )

        # ── Handle API errors ─────────────────────────────────────────────
        if response.status_code in (401, 403):
            return {"error": "invalid_key"}

        if response.status_code in (402, 429):
            return {"error": "credits_exhausted"}

        if response.status_code != 200:
            return []

        # ── Parse response ────────────────────────────────────────────────
        data  = response.json()
        items = data.get("shopping", [])

        products = []

        for item in items:
            store_name = item.get("source", "") or "Store"

            # Filter only if an explicit store allow-list is configured
            if allowed:
                store_compact = store_name.lower().replace(" ", "")
                if not any(a.lower().replace(" ", "") in store_compact for a in allowed):
                    continue

            # Clean and normalize all fields
            price_str  = item.get("price", "0")
            price      = clean_price(price_str)
            orig_str   = item.get("oldPrice") or item.get("originalPrice") or ""
            orig_price = clean_price(orig_str)
            discount   = clean_discount(price, orig_price)
            rating     = clean_rating(item.get("rating"))
            offer_text = str(item.get("delivery") or "").strip()

            # Build initial description from any snippet/extensions/delivery Serper provides
            desc_parts = []
            if item.get("snippet"):
                desc_parts.append(str(item["snippet"]).strip())
            if isinstance(item.get("extensions"), list) and item["extensions"]:
                if not offer_text:
                    offer_text = str(item["extensions"][0]).strip()
                desc_parts.append(" · ".join(str(x) for x in item["extensions"][:3]))
            if offer_text and offer_text not in " ".join(desc_parts):
                desc_parts.append(offer_text)

            if item.get("inStock") is False:
                availability = "Out of Stock"
            else:
                avail_signal = " ".join(
                    str(x) for x in [
                        item.get("availability", ""),
                        item.get("delivery", ""),
                        item.get("snippet", ""),
                        " ".join(str(e) for e in item.get("extensions", [])) if isinstance(item.get("extensions"), list) else "",
                        item.get("title", ""),
                    ] if x
                )
                availability = clean_availability(avail_signal)

            products.append({
                "name":           item.get("title", "Unknown Product"),
                "price":          price,
                "price_display":  price_str,
                "original_price": orig_str if orig_price > price else "",
                "discount":       discount,
                "offer":          offer_text,
                "store":          store_name,
                "url":            _get_store_url(store_name, item.get("title", query)),
                "direct_url":     "",
                "description":    " · ".join(desc_parts),
                "image":          item.get("imageUrl", ""),
                "rating":         rating,
                "rating_count":   item.get("ratingCount", 0),
                "availability":   availability
            })

        # Sort by price: lowest positive price first, unpriced (0.0) last
        products.sort(key=lambda x: (x["price"] <= 0, x["price"]))

        # Deduplicate same product / same price on the same platform, keeping only the lowest price
        return _deduplicate_by_platform(products)

    except requests.exceptions.Timeout:
        return []
    except Exception as e:
        print(f"[Serper Error] {e}")
        return []


def _normalize_platform(store_name):
    s = (store_name or "").lower().strip()
    for key in (
        "amazon", "flipkart", "croma", "reliance", "tatacliq", "tata cliq",
        "myntra", "ajio", "nykaa", "meesho", "snapdeal", "jiomart",
        "vijay sales", "samsung", "apple", "imagine", "cashify",
    ):
        if key in s:
            return key.replace(" ", "")
    return re.sub(r"\.(com|in|co\.in)$", "", s).strip()


def _deduplicate_by_platform(products):
    """
    Keep only the lowest-priced result for the same product (or same-price duplicate)
    on each platform, removing duplicate listings from different resellers.
    Assumes products are already sorted lowest price first.
    """
    kept = []
    seen_by_platform = {}  # platform -> list of (price, tokens, variants)

    for prod in products:
        platform = _normalize_platform(prod.get("store", ""))
        price = prod.get("price", 0.0)
        tokens = set(re.findall(r"[a-z0-9]+", (prod.get("name") or "").lower()))
        variants = {t for t in tokens if re.match(r"^(32|64|128|256|512)gb$|^(1|2)tb$", t)}

        is_dup = False
        for k_price, k_tokens, k_variants in seen_by_platform.get(platform, []):
            if variants != k_variants:
                continue
            union = tokens | k_tokens
            inter = tokens & k_tokens
            overlap = (len(inter) / len(union)) if union else 0.0

            # Same platform + same price + overlapping title, OR very similar product on same platform
            if (price > 0 and price == k_price and (overlap >= 0.4 or len(inter) >= 3)) or overlap >= 0.65:
                is_dup = True
                break

        if not is_dup:
            kept.append(prod)
            seen_by_platform.setdefault(platform, []).append((price, tokens, variants))

    return kept


def test_api_key(api_key):
    """
    Test if a Serper API key is valid.
    Returns: "valid" | "invalid_key" | "credits_exhausted" | "error"
    """
    headers = {
        "X-API-KEY":    api_key,
        "Content-Type": "application/json"
    }
    payload = {"q": "test", "gl": "in", "num": 1}

    try:
        response = requests.post(SERPER_ENDPOINT, headers=headers,
                                 json=payload, timeout=8)
        if response.status_code == 200:
            return "valid"
        elif response.status_code in (401, 403):
            return "invalid_key"
        elif response.status_code in (402, 429):
            return "credits_exhausted"
        else:
            return "error"
    except Exception:
        return "error"


def _fetch_live_page_details(url):
    """
    Lightweight fetch of a direct product URL to extract live price, og:image,
    and stock status when Serper organic snippets omit the price.
    """
    if not url or not url.startswith("http") or "google.com/" in url.lower():
        return {}

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
        ),
        "Accept-Language": "en-IN,en;q=0.9",
    }

    try:
        resp = requests.get(url, headers=headers, timeout=6)
        if resp.status_code != 200:
            return {}
        html = resp.text

        price_val = 0.0
        # 1. Amazon price markers
        m = re.search(r'class=["\']a-price-whole["\'][^>]*>\s*([\d,]+)', html)
        if not m:
            m = re.search(r'"priceAmount"\s*:\s*([\d]+(?:\.\d+)?)', html)
        # 2. Flipkart / JSON-LD / OpenGraph price markers
        if not m:
            m = re.search(r'property=["\']product:price:amount["\'][^>]*content=["\']([\d,.]+)["\']', html, re.IGNORECASE)
        if not m:
            m = re.search(r'content=["\']([\d,.]+)["\'][^>]*property=["\']product:price:amount["\']', html, re.IGNORECASE)
        if not m:
            m = re.search(r'"@type"\s*:\s*"Offer".*?"price"\s*:\s*"?([\d,]+(?:\.\d+)?)"?', html, re.DOTALL)
        if not m:
            m = re.search(r'"finalPrice"\s*:\s*([\d]+(?:\.\d+)?)', html)
        if not m:
            m = re.search(r'"price"\s*:\s*([\d]{2,7}(?:\.\d{1,2})?)\s*[,}]', html)

        if m:
            price_val = clean_price(m.group(1))

        # Extract og:image if available
        img_url = ""
        mi = re.search(r'property=["\']og:image["\'][^>]*content=["\']([^"\']+)["\']', html, re.IGNORECASE)
        if not mi:
            mi = re.search(r'content=["\']([^"\']+)["\'][^>]*property=["\']og:image["\']', html, re.IGNORECASE)
        if mi:
            img_url = mi.group(1).strip()

        return {"price": price_val, "image": img_url}
    except Exception:
        return {}


def _fetch_product_image(query_text, api_key):
    """Fetch a clean product image URL via Serper Images when organic results lack one."""
    if not api_key or not query_text:
        return ""
    try:
        resp = requests.post(
            SERPER_IMAGES_ENDPOINT,
            headers={"X-API-KEY": api_key, "Content-Type": "application/json"},
            json={"q": query_text, "gl": "in", "num": 3},
            timeout=10,
        )
        if resp.status_code != 200:
            return ""
        images = resp.json().get("images", [])
        for img in images:
            url = img.get("imageUrl") or img.get("thumbnailUrl") or ""
            if url:
                return url
    except Exception:
        pass
    return ""


def _organic_product_key(link):
    """Extract canonical product identifier from URL to collapse language/query duplicates."""
    m = re.search(r"(/dp/[A-Z0-9]+|/p/[a-z0-9]+|/product/[^/?#]+|/products/[^/?#]+)", link or "", re.IGNORECASE)
    if m:
        return m.group(1).lower()
    return (link or "").split("?")[0].lower()


def _is_direct_product_url(link):
    l = (link or "").lower()
    if any(bad in l for bad in ("/search", "/s?", "catalogsearch", "/collection", "/collections/", "google.com/")):
        return False
    return True


def _organic_to_products(query, raw_store, domain, api_key):
    """Fetch and rank direct product pages from Serper Web Search for a store domain."""
    clean_q = clean_search_query(query)
    model_codes = extract_model_codes(query)
    sku_q = model_codes[0].upper() if model_codes else ""
    if sku_q and domain:
        web_query = f"{sku_q} site:{domain}"
    elif domain:
        web_query = f"{clean_q} site:{domain}"
    else:
        web_query = f"{clean_q} {raw_store}"

    try:
        resp = requests.post(
            SERPER_SEARCH_ENDPOINT,
            headers={"X-API-KEY": api_key, "Content-Type": "application/json"},
            json={"q": web_query, "gl": "in", "hl": "en", "num": 8},
            timeout=15,
        )
        if resp.status_code in (401, 403):
            return {"error": "invalid_key"}
        if resp.status_code in (402, 429):
            return {"error": "credits_exhausted"}
        if resp.status_code != 200:
            return []

        organic = [
            it for it in resp.json().get("organic", [])
            if _is_direct_product_url(it.get("link"))
        ]
        # If site: query only returned search/category/google wrapper URLs, retry without site: and filter by domain
        if not organic and domain:
            alt_q = f"{sku_q} {raw_store}" if sku_q else f"{clean_q} {raw_store}"
            alt_resp = requests.post(
                SERPER_SEARCH_ENDPOINT,
                headers={"X-API-KEY": api_key, "Content-Type": "application/json"},
                json={"q": alt_q, "gl": "in", "hl": "en", "num": 10},
                timeout=15,
            )
            if alt_resp.status_code == 200:
                dom_host = domain.split("/")[0].lower()
                organic = [
                    it for it in alt_resp.json().get("organic", [])
                    if dom_host in (it.get("link") or "").lower() and _is_direct_product_url(it.get("link"))
                ]
        if not organic:
            return []

        # Sort by match score, preferring ASCII/English titles over translated duplicates
        organic.sort(
            key=lambda it: (
                _score_organic_result(it, clean_q, model_codes),
                (it.get("title") or "").isascii(),
            ),
            reverse=True,
        )

        results = []
        seen_keys = set()
        for item in organic:
            link = item.get("link", "#")
            pkey = _organic_product_key(link)
            if pkey in seen_keys:
                continue
            seen_keys.add(pkey)

            price_val = clean_price(item.get("price") or item.get("priceRange") or "")
            if price_val <= 0 and item.get("snippet"):
                m = re.search(r"(?:₹|Rs\.?\s*)([\d,]+)", item["snippet"])
                if m:
                    price_val = clean_price(m.group(1))
            price_disp = f"₹{int(price_val):,}" if price_val > 0 else "Check on Store"
            prod = {
                "name":           item.get("title", clean_q),
                "price":          price_val,
                "price_display":  price_disp,
                "original_price": "",
                "discount":       "",
                "offer":          "",
                "store":          raw_store,
                "url":            link,
                "direct_url":     link,
                "description":    item.get("snippet", ""),
                "image":          item.get("imageUrl") or item.get("thumbnailUrl") or "",
                "rating":         clean_rating(item.get("rating")),
                "rating_count":   item.get("ratingCount", 0),
                "availability":   _extract_organic_availability(item),
            }
            is_exact, _ = score_product_match(prod, query)
            prod["is_exact_match"] = is_exact
            results.append(prod)
            if len(results) >= 5:
                break

        exact_only = [p for p in results if p["is_exact_match"]]
        chosen = exact_only[:3] if exact_only else results[:3]

        # Fetch live price & image from the actual product page if snippet lacked price
        for p in chosen:
            if p.get("price", 0.0) <= 0 or not p.get("image"):
                live = _fetch_live_page_details(p.get("direct_url") or p.get("url"))
                if live.get("price", 0.0) > 0 and p.get("price", 0.0) <= 0:
                    p["price"] = live["price"]
                    p["price_display"] = f"₹{int(round(live['price'])):,}"
                if live.get("image") and not p.get("image"):
                    p["image"] = live["image"]

        # Populate any still-missing images via Serper Images (1 call for the store)
        if chosen and any(not p.get("image") for p in chosen):
            img_q = f"{model_codes[0]} {chosen[0]['name']}" if model_codes else chosen[0]["name"]
            fallback_img = _fetch_product_image(img_q, api_key)
            if fallback_img:
                for p in chosen:
                    if not p.get("image"):
                        p["image"] = fallback_img

        return chosen
    except Exception:
        return []


def search_for_store(query, store_input, api_key):
    """
    Search for the exact product on a user-specified store or website domain
    for side-by-side 2-store comparison.
    Returns: {"results": list[dict], "exact_found": bool} or {"error": ...}
    """
    if not api_key or not query or not store_input:
        return {"results": [], "exact_found": False}

    raw_store = store_input.strip()
    store_lower = raw_store.lower().replace("https://", "").replace("http://", "").replace("www.", "").strip("/")
    store_keyword = store_lower.split(".")[0].split("/")[0]
    domain = _resolve_store_domain(raw_store)

    clean_q = clean_search_query(query)
    model_codes = extract_model_codes(query)

    # 1. Try Google Shopping (if model code exists, search by model code first for exact SKU)
    shopping_queries = [f"{model_codes[0]} {store_keyword}"] if model_codes else []
    shopping_queries.append(f"{clean_q} {store_keyword}")

    all_candidates = []
    seen_names = set()
    for sq in shopping_queries:
        res = search_products(sq, api_key, stores=[store_keyword])
        if isinstance(res, dict) and "error" in res:
            return res
        if isinstance(res, list):
            for p in res:
                key = (p.get("name", ""), p.get("price", 0))
                if key not in seen_names:
                    seen_names.add(key)
                    all_candidates.append(p)
        # Stop early if we already found an exact match
        if any(score_product_match(p, query)[0] for p in all_candidates):
            break

    # 2. Enrich top Shopping candidates BEFORE final exact-match check
    #    (stores like Nykaa/Flipkart often put model codes like 1648SM01 in the page URL/snippet rather than title)
    pre_scored = []
    for p in all_candidates:
        is_exact, sc = score_product_match(p, query)
        pre_scored.append((is_exact, sc, p))
    pre_scored.sort(key=lambda x: (-int(x[0]), -x[1], x[2]["price"] <= 0, x[2]["price"]))

    top_candidates = [p for _, _, p in pre_scored[:3]]
    for prod in top_candidates:
        info = resolve_product_info(
            prod.get("store", raw_store),
            prod.get("name", clean_q),
            api_key,
            fallback_url=prod.get("url", "#"),
        )
        if info.get("url"):
            prod["direct_url"] = info["url"]
        if info.get("description"):
            prod["description"] = info["description"]
        if info.get("availability") and info["availability"] != "In Stock":
            prod["availability"] = info["availability"]

    # Re-score now that direct_url & description are populated
    scored = []
    for p in all_candidates:
        is_exact, sc = score_product_match(p, query)
        p["is_exact_match"] = is_exact
        scored.append((is_exact, sc, p))

    exact_shopping = [p for is_ex, _, p in sorted(scored, key=lambda x: (-int(x[0]), -x[1], x[2]["price"] <= 0, x[2]["price"])) if is_ex]

    if exact_shopping:
        return {"results": exact_shopping[:3], "exact_found": True}

    # 3. Try direct Serper Web Search on the store domain (finds exact model SKUs even when Shopping didn't)
    org_res = _organic_to_products(query, raw_store, domain, api_key)
    if isinstance(org_res, dict) and "error" in org_res:
        return org_res
    if isinstance(org_res, list):
        exact_org = [p for p in org_res if p.get("is_exact_match")]
        if exact_org:
            # If an organic match still lacks price, try matching Google Shopping candidates
            # (or query Google Shopping using the organic page's full product title)
            for p in exact_org:
                if p.get("price", 0.0) <= 0:
                    pool_cands = list(all_candidates)
                    if not pool_cands and p.get("name"):
                        extra = search_products(f"{clean_search_query(p['name'])} {store_keyword}", api_key, stores=[store_keyword])
                        if isinstance(extra, list):
                            pool_cands = extra
                    p_codes = set(extract_model_codes(p.get("name", "")))
                    for cand in pool_cands:
                        cand_codes = set(extract_model_codes(cand.get("name", "")))
                        if cand_codes and p_codes and not (cand_codes & p_codes):
                            continue
                        if cand.get("price", 0.0) > 0:
                            _, c_score = score_product_match(cand, clean_q)
                            if c_score >= 10.0:
                                p["price"] = cand["price"]
                                p["price_display"] = cand["price_display"]
                                if not p.get("image") and cand.get("image"):
                                    p["image"] = cand["image"]
                                break
            return {"results": exact_org[:3], "exact_found": True}

    # 4. No exact match found on this store — return closest fallback items clearly marked exact_found=False
    fallback_items = [p for _, _, p in sorted(scored, key=lambda x: (-x[1], x[2]["price"] <= 0, x[2]["price"]))][:3]
    if not fallback_items and isinstance(org_res, list):
        fallback_items = org_res[:3]

    return {"results": fallback_items, "exact_found": False}
