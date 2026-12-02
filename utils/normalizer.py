import re


def clean_price(price_str):
    """
    Convert price string to float.
    Examples:
        "₹47,999"   → 47999.0
        "₹1,299.50" → 1299.5
        "$499.99"   → 499.99
        ""          → 0.0
    """
    if not price_str:
        return 0.0
    # Remove commas, then extract the first numeric value
    cleaned = str(price_str).replace(",", "")
    match = re.search(r"\d+(?:\.\d+)?", cleaned)
    if not match:
        return 0.0
    try:
        return float(match.group())
    except ValueError:
        return 0.0


def clean_rating(rating_val):
    """
    Convert rating to float.
    Examples:
        "4.3 out of 5" → 4.3
        4.3            → 4.3
        None           → 0.0
    """
    if rating_val is None:
        return 0.0
    if isinstance(rating_val, (int, float)):
        return float(rating_val)
    # Extract first number from string
    match = re.search(r"\d+\.?\d*", str(rating_val))
    return float(match.group()) if match else 0.0


def clean_availability(avail_str):
    """
    Normalize availability strings from store snippets, attributes, and badges.
    """
    if not avail_str:
        return "In Stock"
    avail_lower = str(avail_str).lower()

    out_markers = (
        "out of stock",
        "currently unavailable",
        "temporarily unavailable",
        "unavailable",
        "sold out",
        "not in stock",
        "no longer available",
        "not available",
        "stock out",
        "notify me",
        "coming soon",
        "discontinued",
        "in stock: false",
        "instock: false",
    )
    if any(m in avail_lower for m in out_markers):
        return "Out of Stock"

    if (
        "limited stock" in avail_lower
        or "few left" in avail_lower
        or "almost gone" in avail_lower
        or re.search(r"\bonly\s+\d+\s+left\b", avail_lower)
    ):
        return "Limited Stock"

    return "In Stock"


def clean_discount(price, original_price):
    """
    Calculate discount percentage if original price is available.
    Returns string like "15% off" or empty string.
    """
    if original_price and original_price > price and price > 0:
        discount = round(((original_price - price) / original_price) * 100)
        if discount > 0:
            return f"{discount}% off"
    return ""


# ─── Product Relevance Splitting (Main vs Related) ───────────────────────────

_STOP_WORDS = {
    "for", "men", "mens", "women", "womens", "unisex", "adult", "adults",
    "boys", "girls", "kids", "with", "and", "the", "in", "of", "on", "to",
    "by", "from", "new", "original", "latest", "only", "pack", "set",
}

_COLOR_SIZE_WORDS = {
    "black", "white", "blue", "red", "green", "cream", "lavender", "mint",
    "silver", "gold", "grey", "gray", "pink", "yellow", "orange", "purple",
    "brown", "beige", "navy", "maroon", "olive", "obsidian", "phantom",
    "titanium", "natural", "starlight", "midnight", "uk", "us", "size",
    "xs", "s", "m", "l", "xl", "xxl",
}

_CATEGORY_SYNONYMS = {
    "shoes":      {"shoes", "shoe", "sneakers", "sneaker", "footwear", "trainers"},
    "sneakers":   {"shoes", "shoe", "sneakers", "sneaker", "footwear", "trainers"},
    "earphones":  {"earphones", "earphone", "earbuds", "earbud", "headphones", "headphone", "headset", "airdopes", "bassheads", "rockerz", "neckband", "tws", "buds"},
    "earbuds":    {"earphones", "earphone", "earbuds", "earbud", "headphones", "headphone", "headset", "airdopes", "neckband", "tws", "buds"},
    "headphones": {"earphones", "earphone", "earbuds", "earbud", "headphones", "headphone", "headset", "rockerz"},
    "tv":         {"tv", "television", "qled", "oled"},
    "watch":      {"watch", "smartwatch"},
    "smartwatch": {"watch", "smartwatch"},
    "phone":      {"phone", "smartphone", "mobile"},
    "mobile":     {"phone", "smartphone", "mobile"},
}

_ACCESSORY_WORDS = {
    "case", "cover", "tempered", "glass", "protector", "charger", "adapter",
    "cable", "pouch", "strap", "band", "skin", "holder", "stand", "mount",
    "earpad", "tips", "guard", "film",
}

_VARIANT_QUALIFIERS = {
    "pro", "max", "plus", "ultra", "fe", "mini", "lite", "se", "edge", "air", "refurbished", "renewed",
}

_ROMAN_EQUIV = {
    "ii": "2", "2": "ii",
    "iii": "3", "3": "iii",
    "iv": "4", "4": "iv",
}


def _tokenize(text):
    return re.findall(r"[a-z0-9]+", (text or "").lower())


_NON_MODEL_ALNUM = {"4g", "5g", "32gb", "64gb", "128gb", "256gb", "512gb", "1tb", "2tb", "4gb", "6gb", "8gb", "12gb", "16gb"}
_PURE_COLORS = {
    "black", "white", "blue", "red", "green", "cream", "lavender", "mint",
    "silver", "gold", "grey", "gray", "pink", "yellow", "orange", "purple",
    "brown", "beige", "navy", "maroon", "olive",
}


def extract_model_codes(text):
    """Extract alphanumeric model/SKU codes like '1648sm01', 'a500s', 's23'."""
    tokens = _tokenize(text)
    codes = []
    for t in tokens:
        if t in _NON_MODEL_ALNUM or len(t) < 3:
            continue
        if any(c.isdigit() for c in t) and any(c.isalpha() for c in t):
            codes.append(t)
    return codes


def clean_search_query(query):
    """Strip noisy trailing size/parenthetical markers like '( M ) (M)' while keeping model codes."""
    q = re.sub(r"\(\s*(?:xs|s|m|l|xl|xxl)\s*\)", " ", query or "", flags=re.IGNORECASE)
    q = re.sub(r"[()]+", " ", q)
    return re.sub(r"\s+", " ", q).strip()


def score_product_match(prod, query):
    """
    Score how closely a product dict matches the searched query.
    Returns: (is_exact: bool, score: float)
    """
    query_tokens = _tokenize(query)
    if not query_tokens:
        return True, 1.0

    title = prod.get("name", "") or ""
    haystack = " ".join([
        title,
        prod.get("description", "") or "",
        prod.get("direct_url", "") or "",
        prod.get("url", "") or "",
    ])
    title_tokens = set(_tokenize(title))
    haystack_tokens = set(_tokenize(haystack))

    q_colors = {t for t in query_tokens if t in _PURE_COLORS}
    t_colors = {t for t in title_tokens if t in _PURE_COLORS}
    color_conflict = bool(q_colors and t_colors and not (q_colors & t_colors))

    model_codes = extract_model_codes(query)
    title_codes = extract_model_codes(title)
    if model_codes:
        # Reject immediately if the product title explicitly names a DIFFERENT model code
        if title_codes and not any(mc in tc or tc in mc for mc in model_codes for tc in title_codes):
            return False, -50.0
        if color_conflict:
            return False, -20.0
        matched_codes = sum(1 for mc in model_codes if mc in haystack_tokens or mc in haystack.lower())
        if matched_codes < len(model_codes):
            overlap = len(set(query_tokens) & title_tokens)
            return False, float(overlap)
        return True, 100.0 + len(set(query_tokens) & title_tokens)

    # Without model code: check core tokens and color consistency
    filtered = [
        t for t in query_tokens
        if t not in _STOP_WORDS
        and t not in _COLOR_SIZE_WORDS
        and not (len(t) == 1 and len(query_tokens) > 2)
    ]
    core_tokens = filtered or [t for t in query_tokens if t not in _STOP_WORDS] or query_tokens

    matched_core = sum(1 for t in core_tokens if _token_matches(t, title_tokens))
    score = matched_core * 10.0 - (20.0 if color_conflict else 0.0)
    is_exact = (matched_core == len(core_tokens)) and not color_conflict
    return is_exact, score


def _token_matches(q_tok, title_tokens):
    if q_tok in title_tokens:
        return True
    if q_tok in _ROMAN_EQUIV and _ROMAN_EQUIV[q_tok] in title_tokens:
        return True
    if q_tok in _CATEGORY_SYNONYMS and (title_tokens & _CATEGORY_SYNONYMS[q_tok]):
        return True
    return False


def split_exact_and_related(products, query):
    """
    Split fetched products into:
      - main_products (up to 9): exact matches for the user's searched product
      - related_products: similar/alternative models, variants, or accessories
    """
    if not products:
        return [], []

    all_tokens = _tokenize(query)
    if not all_tokens:
        return products[:9], products[9:]

    # Keep specific model/brand tokens (strip filler, color/size, and 1-char tokens)
    filtered = [
        t for t in all_tokens
        if t not in _STOP_WORDS
        and t not in _COLOR_SIZE_WORDS
        and not (len(t) == 1 and len(all_tokens) > 2)
    ]
    if not filtered:
        filtered = [t for t in all_tokens if t not in _STOP_WORDS] or all_tokens

    # If removing generic category words still leaves >= 2 specific tokens
    # (e.g. "PUMA Turino II ... Sneakers" -> ["puma", "turino", "ii"]),
    # focus on those specific model tokens so slight naming differences still match.
    non_category = [t for t in filtered if t not in _CATEGORY_SYNONYMS]
    core_tokens = non_category if len(non_category) >= 2 else filtered

    query_token_set = set(all_tokens)
    query_has_accessory = bool(query_token_set & _ACCESSORY_WORDS)
    extra_variants = _VARIANT_QUALIFIERS - query_token_set

    exact_matches = []
    near_matches = []
    other_matches = []

    for prod in products:
        title_tokens = set(_tokenize(prod.get("name", "")))
        is_accessory = not query_has_accessory and bool(title_tokens & _ACCESSORY_WORDS)
        has_extra_variant = bool(title_tokens & extra_variants)

        matched = sum(1 for t in core_tokens if _token_matches(t, title_tokens))
        all_core_matched = (matched == len(core_tokens))

        if all_core_matched and not is_accessory and not has_extra_variant:
            exact_matches.append(prod)
        elif all_core_matched and not is_accessory:
            near_matches.append((matched, prod))
        else:
            other_matches.append((matched, is_accessory, prod))

    if exact_matches:
        # Sort any remaining related items by relevance then price
        related = [p for _, p in near_matches] + [
            p for _, _, p in sorted(
                other_matches,
                key=lambda x: (x[1], -x[0], x[2]["price"] <= 0, x[2]["price"]),
            )
        ]
        return exact_matches[:9], exact_matches[9:] + related

    if near_matches:
        main = [p for _, p in near_matches]
        related = [
            p for _, _, p in sorted(
                other_matches,
                key=lambda x: (x[1], -x[0], x[2]["price"] <= 0, x[2]["price"]),
            )
        ]
        return main[:9], main[9:] + related

    # Fallback: rank by token overlap (non-accessories first), then price
    ranked = [
        p for _, _, p in sorted(
            other_matches,
            key=lambda x: (x[1], -x[0], x[2]["price"] <= 0, x[2]["price"]),
        )
    ]
    return ranked[:9], ranked[9:]
