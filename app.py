import json
import math
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from flask import (Flask, render_template, request, redirect,
                   url_for, flash, session, jsonify)
from flask_login import (LoginManager, login_user, logout_user,
                          login_required, current_user)
from flask_bcrypt import Bcrypt
from sqlalchemy.exc import IntegrityError

from config import Config
from models import db, User, SearchHistory, SearchCache, CartItem, utc_now
from scrapers.serper_scraper import (search_products, test_api_key,
                                     resolve_product_url, resolve_product_info,
                                     search_for_store)
from utils.normalizer import split_exact_and_related


# ─── App Initialization ───────────────────────────────────────────────────────
app = Flask(__name__)
app.config.from_object(Config)

db.init_app(app)
bcrypt  = Bcrypt(app)

login_manager = LoginManager(app)
login_manager.login_view     = "login_page"  # type: ignore[assignment]
login_manager.login_message  = "Please log in to search for products."
login_manager.login_message_category = "warning"


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


# Create all database tables on first run
with app.app_context():
    db.create_all()


@app.context_processor
def inject_cart_count():
    if current_user.is_authenticated:
        items = db.session.query(CartItem).filter_by(user_id=current_user.id).all()
        return {"cart_count": sum(i.quantity for i in items)}
    return {"cart_count": 0}


# ─── HELPER FUNCTION ─────────────────────────────────────────────────────────
def get_active_key():
    """
    Returns the best available Serper API key:
    1. User's own saved key (priority)
    2. System default key from config (fallback)
    """
    if current_user.is_authenticated and current_user.serper_key:
        return current_user.serper_key
    return Config.DEFAULT_SERPER_KEY


# ─── HOME CATEGORY DEFINITIONS ───────────────────────────────────────────────
CATEGORIES = [
    {
        "slug": "for-you",
        "label": "For You",
        "query": "trending smartphones sneakers earbuds smartwatch",
        "subs": ["Trending Deals", "5G Phones", "Sneakers", "Wireless Earbuds", "Smartwatches", "LED TVs"],
        "samples": [
            {"name": "Apple iPhone 15 (128GB)", "price_display": "₹59,999", "store": "Flipkart", "rating": 4.6, "tag": "Mobiles"},
            {"name": "boAt Airdopes 141 TWS Earbuds", "price_display": "₹1,299", "store": "Amazon.in", "rating": 4.2, "tag": "Audio"},
            {"name": "Nike Revolution 7 Running Shoes", "price_display": "₹3,695", "store": "Myntra", "rating": 4.4, "tag": "Fashion"},
            {"name": "Samsung 43-inch Crystal 4K Smart TV", "price_display": "₹29,990", "store": "Croma", "rating": 4.5, "tag": "Appliances"},
            {"name": "Noise ColorFit Pulse 3 Smartwatch", "price_display": "₹1,499", "store": "Amazon.in", "rating": 4.1, "tag": "Electronics"},
            {"name": "HP Pavilion 15 Ryzen 5 Laptop", "price_display": "₹49,990", "store": "Reliance Digital", "rating": 4.4, "tag": "Laptops"},
        ],
    },
    {
        "slug": "fashion",
        "label": "Fashion",
        "query": "men women sneakers jacket watch handbag sunglasses",
        "subs": ["All Fashion", "Men's Sneakers", "Women's Kurtis", "Denim Jeans", "Wrist Watches", "Backpacks & Handbags"],
        "samples": [
            {"name": "PUMA Turino II Sneakers", "price_display": "₹3,299", "store": "Amazon.in", "rating": 4.4, "tag": "Footwear"},
            {"name": "Levi's Men's 511 Slim Fit Jeans", "price_display": "₹1,899", "store": "Myntra", "rating": 4.3, "tag": "Apparel"},
            {"name": "Fossil Analog Men's Watch", "price_display": "₹6,495", "store": "Ajio", "rating": 4.5, "tag": "Watches"},
            {"name": "Lavie Women's Structured Handbag", "price_display": "₹1,499", "store": "Flipkart", "rating": 4.2, "tag": "Bags"},
            {"name": "Ray-Ban Classic Aviator Sunglasses", "price_display": "₹5,290", "store": "Tata CLiQ", "rating": 4.6, "tag": "Eyewear"},
            {"name": "Allen Solly Cotton Casual Shirt", "price_display": "₹1,199", "store": "Myntra", "rating": 4.3, "tag": "Shirts"},
        ],
    },
    {
        "slug": "mobiles",
        "label": "Mobiles",
        "query": "5G smartphone iphone samsung galaxy oneplus pixel",
        "subs": ["All Mobiles", "5G Smartphones", "iPhones", "Samsung Galaxy", "OnePlus & Pixel", "Under ₹20,000"],
        "samples": [
            {"name": "Apple iPhone 15 (128GB, Black)", "price_display": "₹59,999", "store": "Flipkart", "rating": 4.6, "tag": "Flagship"},
            {"name": "Samsung Galaxy S23 5G (128GB)", "price_display": "₹47,999", "store": "Amazon.in", "rating": 4.5, "tag": "Samsung"},
            {"name": "OnePlus 12R 5G (8GB RAM, 128GB)", "price_display": "₹37,999", "store": "Amazon.in", "rating": 4.5, "tag": "OnePlus"},
            {"name": "Google Pixel 8a 5G (128GB)", "price_display": "₹39,999", "store": "Flipkart", "rating": 4.4, "tag": "Pixel"},
            {"name": "Redmi Note 13 Pro 5G", "price_display": "₹21,999", "store": "Croma", "rating": 4.3, "tag": "Mid-Range"},
            {"name": "CMF Phone 1 5G (128GB)", "price_display": "₹14,999", "store": "Flipkart", "rating": 4.4, "tag": "Budget 5G"},
        ],
    },
    {
        "slug": "electronics",
        "label": "Electronics",
        "query": "laptop wireless earbuds smartwatch monitor bluetooth speaker",
        "subs": ["All Electronics", "Laptops", "Smartwatches", "Wireless Earbuds", "Gaming Monitors", "Bluetooth Speakers"],
        "samples": [
            {"name": "Apple MacBook Air M2 (13-inch)", "price_display": "₹85,990", "store": "Amazon.in", "rating": 4.8, "tag": "Laptops"},
            {"name": "Sony WH-1000XM5 Headphones", "price_display": "₹26,990", "store": "Croma", "rating": 4.7, "tag": "Audio"},
            {"name": "JBL Flip 6 Bluetooth Speaker", "price_display": "₹9,999", "store": "Reliance Digital", "rating": 4.6, "tag": "Speakers"},
            {"name": "LG Ultragear 24-inch Gaming Monitor", "price_display": "₹12,499", "store": "Amazon.in", "rating": 4.5, "tag": "Monitors"},
            {"name": "Samsung Galaxy Watch 6", "price_display": "₹19,999", "store": "Flipkart", "rating": 4.4, "tag": "Wearables"},
            {"name": "SanDisk 1TB Portable SSD", "price_display": "₹8,299", "store": "Amazon.in", "rating": 4.6, "tag": "Storage"},
        ],
    },
    {
        "slug": "beauty",
        "label": "Beauty",
        "query": "sunscreen face serum perfume lipstick hair dryer",
        "subs": ["All Beauty", "Skincare & Serums", "Perfumes", "Makeup & Lipsticks", "Hair Dryers & Stylers", "Men's Grooming"],
        "samples": [
            {"name": "Minimalist Vitamin C Face Serum", "price_display": "₹664", "store": "Nykaa", "rating": 4.5, "tag": "Skincare"},
            {"name": "La Roche-Posay Anthelios Sunscreen", "price_display": "₹1,650", "store": "Nykaa", "rating": 4.7, "tag": "Sun Care"},
            {"name": "Philips Kerashine Hair Dryer", "price_display": "₹1,899", "store": "Amazon.in", "rating": 4.4, "tag": "Hair Care"},
            {"name": "MAC Matte Lipstick Ruby Woo", "price_display": "₹2,300", "store": "Tata CLiQ", "rating": 4.8, "tag": "Makeup"},
            {"name": "Bella Vita Luxury CEO Perfume", "price_display": "₹499", "store": "Flipkart", "rating": 4.2, "tag": "Fragrance"},
            {"name": "Philips All-in-One Trimmer", "price_display": "₹1,795", "store": "Amazon.in", "rating": 4.4, "tag": "Grooming"},
        ],
    },
    {
        "slug": "home",
        "label": "Home",
        "query": "cotton bedsheet air purifier mixer grinder cookware table lamp",
        "subs": ["All Home", "Bedsheets & Curtains", "Mixer Grinders", "Non-Stick Cookware", "Table Lamps", "Air Purifiers"],
        "samples": [
            {"name": "Philips AC1215 Air Purifier", "price_display": "₹9,999", "store": "Amazon.in", "rating": 4.5, "tag": "Air Care"},
            {"name": "Prestige Iris 750W Mixer Grinder", "price_display": "₹3,199", "store": "Flipkart", "rating": 4.3, "tag": "Kitchen"},
            {"name": "Bombay Dyeing Cotton Double Bedsheet", "price_display": "₹1,099", "store": "Myntra", "rating": 4.2, "tag": "Bedding"},
            {"name": "Hawkins Futura Non-Stick Frying Pan", "price_display": "₹1,249", "store": "Amazon.in", "rating": 4.6, "tag": "Cookware"},
            {"name": "Wipro Garnet LED Desk Lamp", "price_display": "₹899", "store": "Amazon.in", "rating": 4.4, "tag": "Lighting"},
            {"name": "Milton Thermosteel Flask 1L", "price_display": "₹949", "store": "Flipkart", "rating": 4.5, "tag": "Storage"},
        ],
    },
    {
        "slug": "appliances",
        "label": "Appliances",
        "query": "washing machine refrigerator microwave oven split ac",
        "subs": ["All Appliances", "Washing Machines", "Refrigerators", "Microwave Ovens", "Split ACs", "Water Purifiers"],
        "samples": [
            {"name": "LG 7kg Front Load Washing Machine", "price_display": "₹28,990", "store": "Flipkart", "rating": 4.5, "tag": "Laundry"},
            {"name": "Samsung 236L Frost Free Refrigerator", "price_display": "₹24,490", "store": "Amazon.in", "rating": 4.4, "tag": "Fridge"},
            {"name": "IFB 20L Solo Microwave Oven", "price_display": "₹6,490", "store": "Croma", "rating": 4.3, "tag": "Microwave"},
            {"name": "Daikin 1.5 Ton 5 Star Split AC", "price_display": "₹45,490", "store": "Reliance Digital", "rating": 4.6, "tag": "Cooling"},
            {"name": "Aquaguard Marvel NXT RO Purifier", "price_display": "₹11,999", "store": "Amazon.in", "rating": 4.3, "tag": "Purifier"},
            {"name": "Dyson V8 Absolute Vacuum Cleaner", "price_display": "₹32,900", "store": "Croma", "rating": 4.7, "tag": "Cleaning"},
        ],
    },
    {
        "slug": "toys",
        "label": "Toys, Baby...",
        "query": "lego building blocks board game remote control car baby stroller",
        "subs": ["All Toys & Baby", "LEGO & Building", "Board Games", "RC Toys", "Baby Strollers", "Soft Toys"],
        "samples": [
            {"name": "LEGO Classic Creative Brick Box", "price_display": "₹2,499", "store": "Amazon.in", "rating": 4.8, "tag": "Building"},
            {"name": "Monopoly Classic Board Game", "price_display": "₹799", "store": "Flipkart", "rating": 4.6, "tag": "Board Games"},
            {"name": "R for Rabbit Chocolate Ride Stroller", "price_display": "₹4,990", "store": "FirstCry", "rating": 4.5, "tag": "Baby Gear"},
            {"name": "Hot Wheels 5-Car Gift Pack", "price_display": "₹749", "store": "Amazon.in", "rating": 4.7, "tag": "Vehicles"},
            {"name": "Remote Control Stunt Car 360", "price_display": "₹1,199", "store": "Flipkart", "rating": 4.2, "tag": "RC Toys"},
            {"name": "Pampers Active Baby Pants L", "price_display": "₹1,299", "store": "Amazon.in", "rating": 4.6, "tag": "Baby Care"},
        ],
    },
    {
        "slug": "food",
        "label": "Food & Health",
        "query": "whey protein olive oil almonds green tea multivitamin",
        "subs": ["All Food & Health", "Whey Protein", "Dry Fruits & Nuts", "Green Tea & Coffee", "Multivitamins", "Olive Oil"],
        "samples": [
            {"name": "Optimum Nutrition Gold Standard Whey", "price_display": "₹3,099", "store": "Amazon.in", "rating": 4.6, "tag": "Supplements"},
            {"name": "Happilo California Almonds 1kg", "price_display": "₹799", "store": "Flipkart", "rating": 4.4, "tag": "Dry Fruits"},
            {"name": "Borges Extra Virgin Olive Oil 1L", "price_display": "₹1,249", "store": "JioMart", "rating": 4.5, "tag": "Cooking"},
            {"name": "Lipton Honey Lemon Green Tea", "price_display": "₹349", "store": "Amazon.in", "rating": 4.4, "tag": "Beverages"},
            {"name": "HK Vitals Multivitamin 60 Tabs", "price_display": "₹499", "store": "Flipkart", "rating": 4.3, "tag": "Vitamins"},
            {"name": "Pintola High Protein Peanut Butter", "price_display": "₹449", "store": "Amazon.in", "rating": 4.5, "tag": "Nutrition"},
        ],
    },
    {
        "slug": "auto",
        "label": "Auto Acc...",
        "query": "car vacuum cleaner dashcam tyre inflator car cover",
        "subs": ["All Auto", "Car Dashcams", "Tyre Inflators", "Car Vacuum Cleaners", "Car Phone Mounts", "Car Care Kits"],
        "samples": [
            {"name": "70mai Pro Plus+ A500S Dashcam", "price_display": "₹9,499", "store": "Amazon.in", "rating": 4.5, "tag": "Dashcam"},
            {"name": "Bergmann Typhoon Digital Tyre Inflator", "price_display": "₹2,199", "store": "Amazon.in", "rating": 4.4, "tag": "Inflator"},
            {"name": "Eureka Forbes Car Vacuum Cleaner", "price_display": "₹1,799", "store": "Flipkart", "rating": 4.2, "tag": "Cleaning"},
            {"name": "Portronics Clamp Car Mobile Holder", "price_display": "₹499", "store": "Amazon.in", "rating": 4.3, "tag": "Mounts"},
            {"name": "3M Car Wash & Wax Care Kit", "price_display": "₹1,099", "store": "Flipkart", "rating": 4.5, "tag": "Car Care"},
            {"name": "Qubo Smart Car Air Purifier", "price_display": "₹2,990", "store": "Amazon.in", "rating": 4.1, "tag": "Interior"},
        ],
    },
    {
        "slug": "sports",
        "label": "Sports & Fit...",
        "query": "badminton racket cricket bat yoga mat dumbbell treadmill",
        "subs": ["All Sports", "Badminton Rackets", "Cricket Bats", "Yoga Mats", "Dumbbells & Weights", "Treadmills"],
        "samples": [
            {"name": "Yonex Astrox Attack 9 Badminton Racket", "price_display": "₹1,999", "store": "Amazon.in", "rating": 4.5, "tag": "Badminton"},
            {"name": "MRF Genius Kashmir Willow Cricket Bat", "price_display": "₹1,699", "store": "Flipkart", "rating": 4.3, "tag": "Cricket"},
            {"name": "Boldfit EVA Anti-Skid Yoga Mat 6mm", "price_display": "₹599", "store": "Amazon.in", "rating": 4.4, "tag": "Yoga"},
            {"name": "Kore 20kg Adjustable Dumbbell Set", "price_display": "₹1,499", "store": "Flipkart", "rating": 4.2, "tag": "Weights"},
            {"name": "Decathlon Domyos Skipping Rope", "price_display": "₹499", "store": "Decathlon", "rating": 4.6, "tag": "Cardio"},
            {"name": "Nivia Storm Football Size 5", "price_display": "₹449", "store": "Amazon.in", "rating": 4.3, "tag": "Football"},
        ],
    },
    {
        "slug": "furniture",
        "label": "Furniture",
        "query": "ergonomic office chair study table bookshelf sofa wardrobe",
        "subs": ["All Furniture", "Office Chairs", "Study Tables", "Bookshelves", "Sofas & Recliners", "Wardrobes"],
        "samples": [
            {"name": "Green Soul Monster Ergonomic Chair", "price_display": "₹14,990", "store": "Amazon.in", "rating": 4.5, "tag": "Chairs"},
            {"name": "Wakefit Study Table Engineered Wood", "price_display": "₹4,499", "store": "Flipkart", "rating": 4.3, "tag": "Tables"},
            {"name": "Solimo 5-Tier Engineered Wood Bookshelf", "price_display": "₹3,299", "store": "Amazon.in", "rating": 4.2, "tag": "Storage"},
            {"name": "Sleepyhead Kiki 3-Seater Fabric Sofa", "price_display": "₹21,999", "store": "Amazon.in", "rating": 4.4, "tag": "Sofas"},
            {"name": "Nilkamal Freedom Mini Cabinet", "price_display": "₹3,999", "store": "Flipkart", "rating": 4.3, "tag": "Cabinets"},
            {"name": "Wakefit Orthopedic Memory Foam Mattress", "price_display": "₹8,999", "store": "Amazon.in", "rating": 4.6, "tag": "Bedroom"},
        ],
    },
    {
        "slug": "books",
        "label": "Books",
        "query": "atomic habits psychology of money fiction book python programming",
        "subs": ["All Books", "Self-Help", "Finance & Investing", "Fiction Bestsellers", "Tech & Coding", "Exam Prep"],
        "samples": [
            {"name": "Atomic Habits by James Clear", "price_display": "₹449", "store": "Amazon.in", "rating": 4.8, "tag": "Self-Help"},
            {"name": "The Psychology of Money", "price_display": "₹299", "store": "Flipkart", "rating": 4.7, "tag": "Finance"},
            {"name": "Deep Work by Cal Newport", "price_display": "₹349", "store": "Amazon.in", "rating": 4.6, "tag": "Productivity"},
            {"name": "Python Crash Course 3rd Edition", "price_display": "₹1,450", "store": "Amazon.in", "rating": 4.7, "tag": "Tech"},
            {"name": "Ikigai: Japanese Secret to Long Life", "price_display": "₹280", "store": "Flipkart", "rating": 4.6, "tag": "Mindset"},
            {"name": "The Alchemist by Paulo Coelho", "price_display": "₹249", "store": "Amazon.in", "rating": 4.7, "tag": "Fiction"},
        ],
    },
    {
        "slug": "two-wheelers",
        "label": "2 Wheelers",
        "query": "full face bike helmet riding gloves bike jacket electric scooter",
        "subs": ["All 2 Wheelers", "Bike Helmets", "Riding Gloves", "Riding Jackets", "Bike Phone Holders", "Scooter Accessories"],
        "samples": [
            {"name": "Steelbird SBA-7 Full Face Helmet", "price_display": "₹1,499", "store": "Amazon.in", "rating": 4.4, "tag": "Helmets"},
            {"name": "Axor Apex Venomous ISI Helmet", "price_display": "₹4,499", "store": "Flipkart", "rating": 4.6, "tag": "Pro Helmets"},
            {"name": "Rynox Tornado Pro Riding Jacket", "price_display": "₹8,250", "store": "Amazon.in", "rating": 4.7, "tag": "Jackets"},
            {"name": "Probiker Knuckle Protection Gloves", "price_display": "₹499", "store": "Flipkart", "rating": 4.1, "tag": "Gloves"},
            {"name": "Bobogears Jaw-Grip Bike Phone Mount", "price_display": "₹999", "store": "Amazon.in", "rating": 4.5, "tag": "Mounts"},
            {"name": "Motul C2 Chain Lube & Cleaner Combo", "price_display": "₹489", "store": "Flipkart", "rating": 4.6, "tag": "Maintenance"},
        ],
    },
]

CATEGORY_MAP = {c["slug"]: c for c in CATEGORIES}

CATEGORY_TITLES = {
    "for-you":      "For You",
    "fashion":      "Fashion",
    "mobiles":      "Mobiles",
    "electronics":  "Electronics",
    "beauty":       "Beauty",
    "home":         "Home",
    "appliances":   "Appliances",
    "toys":         "Toys, Baby & Kids",
    "food":         "Food & Health",
    "auto":         "Auto Accessories",
    "sports":       "Sports & Fitness",
    "furniture":    "Furniture",
    "books":        "Books",
    "two-wheelers": "2 Wheelers",
}


def _diversify_products(items, limit=9):
    """Pick varied product types first for category views, putting the rest in related."""
    picked = []
    seen_prefixes = set()
    for item in items:
        prefix = " ".join(item.get("name", "").lower().split()[:2])
        if prefix not in seen_prefixes:
            picked.append(item)
            seen_prefixes.add(prefix)
        if len(picked) >= limit:
            break
    if len(picked) < limit:
        for item in items:
            if item not in picked:
                picked.append(item)
            if len(picked) >= limit:
                break
    picked_ids = {id(p) for p in picked}
    rest = [item for item in items if id(item) not in picked_ids]
    return picked, rest


# ─── ROUTE 1: HOME PAGE ──────────────────────────────────────────────────────
@app.route("/")
def home():
    api_key_active = False
    if current_user.is_authenticated:
        api_key_active = bool(current_user.serper_key or Config.DEFAULT_SERPER_KEY)
    return render_template("index.html", api_key_active=api_key_active, categories=CATEGORIES)


# ─── ROUTE 1B: CATEGORY PRODUCTS API (JSON for Home category strip) ──────────
@app.route("/api/category-products")
def category_products():
    slug = request.args.get("cat", "for-you").strip()
    sub  = request.args.get("sub", "").strip()
    cat  = CATEGORY_MAP.get(slug, CATEGORIES[0])

    # Build a search query based on sub-category or category multi-type query
    is_all_sub = not sub or sub.lower().startswith("all ") or sub == "Trending Deals"
    search_q = cat["query"] if is_all_sub else sub

    api_key = get_active_key()
    if current_user.is_authenticated and api_key:
        result = search_products(query=search_q, api_key=api_key)
        if isinstance(result, list) and result:
            # Pick diverse product types when viewing the broad category
            picked = []
            seen_prefixes = set()
            for item in result:
                prefix = " ".join(item.get("name", "").lower().split()[:2])
                if prefix not in seen_prefixes:
                    picked.append(item)
                    seen_prefixes.add(prefix)
                if len(picked) >= 9:
                    break
            if len(picked) < 9:
                for item in result:
                    if item not in picked:
                        picked.append(item)
                    if len(picked) >= 9:
                        break
            return jsonify({
                "status": "ok",
                "live": True,
                "category": cat["label"],
                "subs": cat["subs"],
                "query": search_q,
                "products": picked,
            })

    # Fallback sample items when not logged in or no API key saved yet
    samples = []
    for item in cat["samples"]:
        if not is_all_sub and sub.lower() not in item["name"].lower() and sub.lower() not in item["tag"].lower():
            continue
        samples.append(item)
    if not samples:
        samples = cat["samples"]

    return jsonify({
        "status": "ok",
        "live": False,
        "category": cat["label"],
        "subs": cat["subs"],
        "query": search_q,
        "products": samples,
    })


# ─── ROUTE 2: LOGIN PAGE (GET) ───────────────────────────────────────────────
@app.route("/login", methods=["GET"])
def login_page():
    if current_user.is_authenticated:
        return redirect(url_for("home"))
    tab = request.args.get("tab", "login")
    return render_template("login.html", active_tab=tab)


# ─── ROUTE 3: LOGIN ACTION (POST) ────────────────────────────────────────────
@app.route("/login", methods=["POST"])
def do_login():
    login_input = request.form.get("email", "").strip()
    password    = request.form.get("password", "")
    remember_me = request.form.get("remember_me") == "on"

    # Find user by email or username
    user = db.session.query(User).filter(
        (User.email == login_input.lower()) | (User.username == login_input)
    ).first()

    if not user:
        flash("No account found with this email or username.", "danger")
        return redirect(url_for("login_page"))

    # Check password
    if not bcrypt.check_password_hash(user.password_hash, password):
        flash("Incorrect password. Please try again.", "danger")
        return redirect(url_for("login_page"))

    # Success → create session
    login_user(user, remember=remember_me)
    flash(f"Welcome back, {user.username}! 👋", "success")

    # Redirect to the page they originally tried to visit
    next_page = request.args.get("next")
    return redirect(next_page or url_for("home"))


# ─── ROUTE 4: REGISTER ACTION (POST) ─────────────────────────────────────────
@app.route("/register", methods=["POST"])
def do_register():
    username = request.form.get("username", "").strip()
    email    = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")

    # Check if email already exists
    if db.session.query(User).filter_by(email=email).first():
        flash("This email is already registered. Please log in.", "danger")
        return redirect(url_for("login_page") + "?tab=register")

    # Check if username already exists
    if db.session.query(User).filter_by(username=username).first():
        flash("This username is already taken. Try another.", "danger")
        return redirect(url_for("login_page") + "?tab=register")

    # Hash password and create user
    hashed = bcrypt.generate_password_hash(password).decode("utf-8")
    new_user = User(username=username, email=email, password_hash=hashed)
    db.session.add(new_user)
    db.session.commit()

    # Auto-login after registration
    login_user(new_user)
    flash("Account created! Please add your Serper API key to start searching.", "info")
    return redirect(url_for("profile"))


# ─── ROUTE 5: LOGOUT ─────────────────────────────────────────────────────────
@app.route("/logout")
@login_required
def logout():
    logout_user()
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("home"))


# ─── ROUTE 6: SEARCH RESULTS PAGE ───────────────────────────────────────────
@app.route("/search")
@login_required
def search():
    query    = request.args.get("q", "").strip()
    cat_slug = request.args.get("cat", "").strip()
    cat_obj  = CATEGORY_MAP.get(cat_slug) if cat_slug else None

    if cat_obj:
        display_query = query or CATEGORY_TITLES.get(cat_slug, cat_obj["label"])
        api_query     = query or cat_obj["query"]
    else:
        if not query:
            return redirect(url_for("home"))
        display_query = query
        api_query     = query

    # ── Step 1: Always fetch live prices from Serper API (no cached prices) ──
    api_key = get_active_key()

    if not api_key:
        flash("⚠️ No API key found. Please add your Serper key in Profile.", "warning")
        return redirect(url_for("profile"))

    result = search_products(query=api_query, api_key=api_key)

    # ── Step 2: Handle API errors ─────────────────────────────────────────
    if isinstance(result, dict) and result.get("error") == "invalid_key":
        flash("❌ Your Serper API key is invalid. Please update it in Profile.", "danger")
        return redirect(url_for("profile"))

    if isinstance(result, dict) and result.get("error") == "credits_exhausted":
        flash("⚠️ Your Serper API credits are exhausted. Paste a new key in Profile.", "warning")
        return redirect(url_for("profile"))

    all_products = result if isinstance(result, list) else []
    if cat_obj and not query:
        main_products, related_products = _diversify_products(all_products, limit=9)
    else:
        main_products, related_products = split_exact_and_related(all_products, api_query)

    # Enrich the exact main cards with direct product URL + page description
    if main_products and api_key:
        def _enrich(prod):
            info = resolve_product_info(
                prod.get("store", ""),
                prod.get("name", ""),
                api_key,
                fallback_url=prod.get("url", "#"),
            )
            if info.get("url"):
                prod["direct_url"] = info["url"]
            if info.get("description"):
                prod["description"] = info["description"]
            if info.get("availability") and info["availability"] != "In Stock":
                prod["availability"] = info["availability"]

        with ThreadPoolExecutor(max_workers=5) as pool:
            list(pool.map(_enrich, main_products))

    total_found = len(main_products) + len(related_products)

    # ── Step 3: Save to search history ───────────────────────────────────
    history_entry = SearchHistory(
        user_id      = current_user.id,
        query        = display_query,
        result_count = total_found
    )
    db.session.add(history_entry)
    db.session.commit()

    # ── Step 4: Store current search's related items for /related pagination ─
    session["query"] = display_query
    related_payload = json.dumps(related_products)
    if len(related_payload) <= 2500:
        session["related"] = related_products
    else:
        session.pop("related", None)
        rel_key = f"last_related::{current_user.id}"
        rel_row = db.session.query(SearchCache).filter_by(query=rel_key).first()
        expires = utc_now() + timedelta(hours=1)
        if rel_row:
            rel_row.results_json = related_payload
            rel_row.cached_at    = utc_now()
            rel_row.expires_at   = expires
        else:
            db.session.add(SearchCache(
                query        = rel_key,
                results_json = related_payload,
                expires_at   = expires
            ))
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()

    return render_template("results.html",
        products      = main_products,
        query         = display_query,
        active_cat    = cat_obj,
        has_related   = len(related_products) > 0,
        related_count = len(related_products),
        total_found   = total_found
    )


# ─── ROUTE 6B: 2-STORE SIDE-BY-SIDE COMPARISON ──────────────────────────────
@app.route("/compare")
@login_required
def compare():
    query  = request.args.get("q", "").strip() or session.get("query", "")
    store1 = request.args.get("store1", "").strip() or "Amazon"
    store2 = request.args.get("store2", "").strip() or "Flipkart"
    run_compare = bool(request.args.get("q", "").strip())

    left_results  = []
    right_results = []
    left_exact    = False
    right_exact   = False

    if run_compare:
        api_key = get_active_key()
        if not api_key:
            flash("⚠️ No API key found. Please add your Serper key in Profile.", "warning")
            return redirect(url_for("profile"))

        with ThreadPoolExecutor(max_workers=2) as pool:
            fut1 = pool.submit(search_for_store, query, store1, api_key)
            fut2 = pool.submit(search_for_store, query, store2, api_key)
            res1 = fut1.result()
            res2 = fut2.result()

        for res in (res1, res2):
            if isinstance(res, dict) and res.get("error") == "invalid_key":
                flash("❌ Your Serper API key is invalid. Please update it in Profile.", "danger")
                return redirect(url_for("profile"))
            if isinstance(res, dict) and res.get("error") == "credits_exhausted":
                flash("⚠️ Your Serper API credits are exhausted. Paste a new key in Profile.", "warning")
                return redirect(url_for("profile"))

        if isinstance(res1, dict):
            left_results = res1.get("results", [])
            left_exact   = bool(res1.get("exact_found"))
        if isinstance(res2, dict):
            right_results = res2.get("results", [])
            right_exact   = bool(res2.get("exact_found"))

    left_top  = left_results[0] if left_results else None
    right_top = right_results[0] if right_results else None

    winner = None
    savings = 0.0
    if left_exact and right_exact and left_top and right_top and left_top["price"] > 0 and right_top["price"] > 0:
        if left_top["price"] < right_top["price"]:
            winner = "left"
            savings = right_top["price"] - left_top["price"]
        elif right_top["price"] < left_top["price"]:
            winner = "right"
            savings = left_top["price"] - right_top["price"]
        else:
            winner = "tie"

    return render_template("compare.html",
        query         = query,
        store1        = store1,
        store2        = store2,
        run_compare   = run_compare,
        left_results  = left_results,
        right_results = right_results,
        left_exact    = left_exact,
        right_exact   = right_exact,
        left_top      = left_top,
        right_top     = right_top,
        winner        = winner,
        savings       = savings,
    )


# ─── ROUTE 7: RELATED PRODUCTS PAGE ─────────────────────────────────────────
@app.route("/related")
@login_required
def related():
    page        = request.args.get("page", 1, type=int)
    query       = session.get("query", "")
    all_related = session.get("related")
    if all_related is None:
        rel_key = f"last_related::{current_user.id}"
        rel_row = db.session.query(SearchCache).filter_by(query=rel_key).first()
        all_related = json.loads(rel_row.results_json) if rel_row else []

    total       = len(all_related)
    per_page    = Config.RESULTS_PER_PAGE
    total_pages = math.ceil(total / per_page) if total > 0 else 1

    # Clamp page number
    page = max(1, min(page, total_pages))

    start    = (page - 1) * per_page
    products = all_related[start:start + per_page]

    return render_template("related.html",
        products    = products,
        query       = query,
        page        = page,
        total_pages = total_pages,
        total       = total,
        start_num   = 0 if total == 0 else start + 1,
        end_num     = min(start + per_page, total)
    )


# ─── ROUTE 8: PROFILE PAGE ───────────────────────────────────────────────────
@app.route("/profile")
@login_required
def profile():
    key    = current_user.serper_key
    masked = ("•" * 12 + key[-4:]) if key else None

    return render_template("profile.html",
        masked_key  = masked,
        key_active  = bool(key),
        active_menu = "api_key"
    )


# ─── ROUTE 9: SAVE API KEY ───────────────────────────────────────────────────
@app.route("/profile/update-key", methods=["POST"])
@login_required
def update_key():
    new_key = request.form.get("serper_key", "").strip()

    if not new_key:
        flash("⚠️ API key cannot be empty.", "warning")
        return redirect(url_for("profile"))

    current_user.serper_key = new_key
    db.session.commit()
    flash("✅ API key saved successfully! You can now search for products.", "success")
    return redirect(url_for("profile"))


# ─── ROUTE 10: TEST API KEY (returns JSON for JS fetch) ──────────────────────
@app.route("/profile/test-key", methods=["POST"])
@login_required
def test_key():
    key_to_test = request.form.get("serper_key", "").strip()

    if not key_to_test:
        return jsonify({"status": "error", "message": "⚠️ Please paste a key first."})

    result = test_api_key(key_to_test)

    messages = {
        "valid":             {"status": "valid",     "message": "✅ Key is valid and working!"},
        "invalid_key":       {"status": "invalid",   "message": "❌ Invalid API key. Check your Serper dashboard."},
        "credits_exhausted": {"status": "exhausted", "message": "⚠️ Key is valid but credits are exhausted."},
        "error":             {"status": "error",     "message": "⚠️ Could not connect. Check your internet."}
    }

    return jsonify(messages.get(result, messages["error"]))


# ─── ROUTE 11: SEARCH HISTORY ────────────────────────────────────────────────
@app.route("/history")
@login_required
def history():
    # Get last 50 searches by this user, newest first
    searches = (db.session.query(SearchHistory)
                .filter_by(user_id=current_user.id)
                .order_by(SearchHistory.searched_at.desc())
                .limit(50)
                .all())

    return render_template("history.html", searches=searches)


# ─── ROUTE 12: ABOUT PAGE ────────────────────────────────────────────────────
@app.route("/about")
def about():
    return render_template("about.html")


# ─── ROUTE 13: DIRECT PRODUCT REDIRECT ──────────────────────────────────────
@app.route("/go")
@login_required
def go_product():
    store    = request.args.get("store", "").strip()
    name     = request.args.get("name", "").strip()
    fallback = request.args.get("fallback", "#").strip()

    if not name:
        return redirect(fallback or url_for("home"))

    cache_key = f"url::{store.lower()}::{name.lower()}"[:255]
    cached = db.session.query(SearchCache).filter_by(query=cache_key).first()
    if cached and cached.expires_at > utc_now():
        return redirect(cached.results_json)

    api_key = get_active_key()
    direct_url = resolve_product_url(store, name, api_key, fallback_url=fallback)

    if direct_url and direct_url != fallback:
        expires = utc_now() + timedelta(minutes=Config.CACHE_MINUTES)
        if cached:
            cached.results_json = direct_url
            cached.cached_at    = utc_now()
            cached.expires_at   = expires
        else:
            db.session.add(SearchCache(
                query        = cache_key,
                results_json = direct_url,
                expires_at   = expires
            ))
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()

    return redirect(direct_url)


# ─── CART ROUTES ─────────────────────────────────────────────────────────────
@app.route("/cart")
@login_required
def cart():
    items = (db.session.query(CartItem)
             .filter_by(user_id=current_user.id)
             .order_by(CartItem.added_at.desc())
             .all())
    total_items = sum(i.quantity for i in items)
    total_price = sum((i.price or 0.0) * i.quantity for i in items)
    return render_template("cart.html",
        items=items,
        total_items=total_items,
        total_price=total_price,
    )


@app.route("/cart/add", methods=["POST"])
@login_required
def add_to_cart():
    data = request.get_json(silent=True) or request.form
    name          = (data.get("name") or "").strip()
    store         = (data.get("store") or "Store").strip()
    price_display = (data.get("price_display") or "₹0").strip()
    url           = (data.get("url") or "#").strip()
    image         = (data.get("image") or "").strip()
    try:
        price = float(data.get("price") or 0.0)
    except (ValueError, TypeError):
        price = 0.0
    try:
        rating = float(data.get("rating") or 0.0)
    except (ValueError, TypeError):
        rating = 0.0

    if not name:
        if request.is_json:
            return jsonify({"status": "error", "message": "Invalid product."}), 400
        return redirect(request.referrer or url_for("home"))

    existing = (db.session.query(CartItem)
                .filter_by(user_id=current_user.id, name=name, store=store)
                .first())
    if existing:
        existing.quantity += 1
        if url and url != "#":
            existing.url = url
        if image:
            existing.image = image
    else:
        db.session.add(CartItem(
            user_id       = current_user.id,
            name          = name[:255],
            price         = price,
            price_display = price_display[:64],
            store         = store[:100],
            url           = url[:1000],
            image         = image[:1000],
            rating        = rating,
            quantity      = 1,
        ))
    db.session.commit()

    cart_count = sum(i.quantity for i in db.session.query(CartItem).filter_by(user_id=current_user.id).all())
    if request.is_json:
        return jsonify({"status": "ok", "cart_count": cart_count, "message": "Added to Cart!"})

    flash(f"Added \"{name}\" to your Cart.", "success")
    return redirect(request.referrer or url_for("cart"))


@app.route("/cart/update/<int:item_id>", methods=["POST"])
@login_required
def update_cart_item(item_id):
    item = db.session.query(CartItem).filter_by(id=item_id, user_id=current_user.id).first()
    if item:
        action = request.form.get("action", "")
        if action == "inc":
            item.quantity += 1
        elif action == "dec":
            item.quantity -= 1
            if item.quantity <= 0:
                db.session.delete(item)
        db.session.commit()
    return redirect(url_for("cart"))


@app.route("/cart/remove/<int:item_id>", methods=["POST"])
@login_required
def remove_cart_item(item_id):
    item = db.session.query(CartItem).filter_by(id=item_id, user_id=current_user.id).first()
    if item:
        db.session.delete(item)
        db.session.commit()
        flash("Item removed from Cart.", "info")
    return redirect(url_for("cart"))


@app.route("/cart/clear", methods=["POST"])
@login_required
def clear_cart():
    db.session.query(CartItem).filter_by(user_id=current_user.id).delete()
    db.session.commit()
    flash("Cart cleared.", "info")
    return redirect(url_for("cart"))


# ─── Run App ──────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    app.run(debug=True)
