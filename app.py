# -*- coding: utf-8 -*-
"""
Created on Fri Mar 13 16:53:38 2026

@author: nikfi
"""

from flask import Flask, request, render_template_string, redirect, url_for
from flask_sqlalchemy import SQLAlchemy
import requests
from bs4 import BeautifulSoup
from urllib.parse import urlencode, quote_plus, unquote_plus
from types import SimpleNamespace
from functools import lru_cache
import re
import os
import statistics
import time
import hashlib
import math
import threading
from concurrent.futures import ThreadPoolExecutor
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

app = Flask(__name__)
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///autosite.db"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
db = SQLAlchemy(app)

# --------------------------------------------------
# ДАНІ ДЛЯ ВИПАДАЮЧИХ СПИСКІВ
# --------------------------------------------------

BRANDS_MODELS = {'BMW': ['1 Series',
         '2 Series',
         '3 Series',
         '4 Series',
         '5 Series',
         '7 Series',
         'X1',
         'X3',
         'X4',
         'X5',
         'X6',
         'X7',
         'M3',
         'M5'],
 'Audi': ['A3', 'A4', 'A5', 'A6', 'A7', 'A8', 'Q3', 'Q5', 'Q7', 'Q8', 'e-tron'],
 'Mercedes-Benz': ['A-Class',
                   'C-Class',
                   'CLA',
                   'CLS',
                   'E-Class',
                   'S-Class',
                   'GLA',
                   'GLC',
                   'GLE',
                   'GLS',
                   'Vito',
                   'Sprinter'],
 'Toyota': ['Camry', 'Corolla', 'Avalon', 'RAV4', 'Highlander', 'Land Cruiser', 'Prius', 'C-HR'],
 'Volkswagen': ['Passat', 'Jetta', 'Golf', 'Tiguan', 'Touareg', 'Atlas', 'Arteon'],
 'Ford': ['Escape', 'Fusion', 'Explorer', 'Mustang', 'Edge', 'F-150', 'Focus'],
 'Honda': ['Accord', 'Civic', 'CR-V', 'HR-V', 'Pilot', 'Odyssey'],
 'Tesla': ['Model 3', 'Model S', 'Model X', 'Model Y'],
 'Nissan': ['Rogue', 'Altima', 'Leaf', 'Murano', 'Pathfinder', 'Sentra', 'X-Trail'],
 'Lexus': ['RX', 'NX', 'ES', 'GX', 'LX', 'UX', 'IS'],
 'Hyundai': ['Elantra', 'Sonata', 'Tucson', 'Santa Fe', 'Palisade', 'Kona'],
 'Kia': ['Sportage', 'Sorento', 'Optima', 'K5', 'Telluride', 'Soul', 'Stinger'],
 'Mazda': ['Mazda 3', 'Mazda 6', 'CX-3', 'CX-5', 'CX-9', 'CX-30'],
 'Chevrolet': ['Malibu', 'Cruze', 'Equinox', 'Traverse', 'Tahoe', 'Bolt', 'Camaro'],
 'Jeep': ['Compass', 'Cherokee', 'Grand Cherokee', 'Wrangler', 'Renegade'],
 'Subaru': ['Impreza', 'Legacy', 'Outback', 'Forester', 'Crosstrek', 'Ascent'],
 'Volvo': ['S60', 'S90', 'XC40', 'XC60', 'XC90', 'V60'],
 'Porsche': ['Macan', 'Cayenne', 'Panamera', 'Taycan'],
 'Land Rover': ['Range Rover Evoque', 'Range Rover Sport', 'Discovery', 'Defender'],
 'Skoda': ['Octavia', 'Superb', 'Kodiaq', 'Karoq'],
 'Peugeot': ['208', '308', '3008', '5008', '508'],
 'Renault': ['Megane', 'Talisman', 'Kadjar', 'Koleos', 'Duster'],
 'Opel': ['Astra', 'Insignia', 'Mokka', 'Grandland'],
 'Infiniti': ['Q50', 'Q60', 'QX50', 'QX60', 'QX80'],
 'Mitsubishi': ['Lancer', 'Outlander', 'ASX', 'Pajero Sport']}

# --------------------------------------------------
# МОДЕЛЬ БД
# --------------------------------------------------

class Car(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    source = db.Column(db.String(30), nullable=False)          # Copart / IAAI / Manheim
    brand = db.Column(db.String(100), nullable=False)
    model = db.Column(db.String(100), nullable=False)
    year = db.Column(db.Integer, nullable=False)
    engine = db.Column(db.Float, nullable=False)
    fuel = db.Column(db.String(50), nullable=False)
    transmission = db.Column(db.String(50), nullable=False)
    drive = db.Column(db.String(50), nullable=False)
    mileage = db.Column(db.Integer, nullable=False)
    lot_price = db.Column(db.Integer, nullable=False)          # ціна в США
    avg_price_ua = db.Column(db.Integer, nullable=False)       # середня ціна в Україні
    image_url = db.Column(db.String(500), nullable=False)
    description = db.Column(db.String(1000), nullable=False)



# --------------------------------------------------
# РЕАЛЬНІ ЛОТИ З AUTO.RIA (розділ "Авто під пригон" → США)
# --------------------------------------------------

YEARS = [""] + [str(year) for year in range(2005, 2027)]
DAMAGE_OPTIONS = [
    ("", "Будь-яке"),
    ("front", "Передня частина"),
    ("rear", "Задня частина"),
    ("side", "Бічна частина"),
    ("water", "Пошкодження водою"),
    ("hail", "Пошкодження градом"),
    ("mechanical", "Механічні пошкодження"),
    ("theft", "Викрадення"),
    ("normal", "Звичайний знос"),
]

AUTO_RIA_IMPORT_URL = "https://auto.ria.com/uk/prigon-avto/country/usa/"
AUTO_RIA_API_KEY = "Z7qE9T9q05okq3x9VyA86fAbWYp00Q9x19tw8w2O"
REQUEST_TIMEOUT = 25
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)


HTTP = requests.Session()
_retry = Retry(
    total=2,
    backoff_factor=0.35,
    status_forcelist=[429, 500, 502, 503, 504],
    allowed_methods=["GET"],
)
_adapter = HTTPAdapter(pool_connections=30, pool_maxsize=30, max_retries=_retry)
HTTP.mount("http://", _adapter)
HTTP.mount("https://", _adapter)
HTTP.headers.update({"User-Agent": USER_AGENT, "Accept-Language": "uk-UA,uk;q=0.9,en;q=0.8"})

_cache_lock = threading.Lock()
TTL_CACHE = {}

def ttl_get(key):
    now = time.time()
    with _cache_lock:
        payload = TTL_CACHE.get(key)
        if not payload:
            return None
        expires_at, value = payload
        if expires_at < now:
            TTL_CACHE.pop(key, None)
            return None
        return value

def ttl_set(key, value, ttl=900):
    with _cache_lock:
        TTL_CACHE[key] = (time.time() + ttl, value)
    return value

def cached_get_json(url, params=None, ttl=900):
    cache_key = ("json", url, tuple(sorted((params or {}).items())))
    cached = ttl_get(cache_key)
    if cached is not None:
        return cached
    response = HTTP.get(url, params=params, timeout=REQUEST_TIMEOUT)
    response.raise_for_status()
    return ttl_set(cache_key, response.json(), ttl)

def cached_get_text(url, ttl=900):
    cache_key = ("text", url)
    cached = ttl_get(cache_key)
    if cached is not None:
        return cached
    response = HTTP.get(url, timeout=REQUEST_TIMEOUT)
    response.raise_for_status()
    response.encoding = response.apparent_encoding or response.encoding
    return ttl_set(cache_key, response.text, ttl)

CITY_NAMES = [
    "Київ", "Одеса", "Львів", "Харків", "Дніпро", "Вінниця", "Ужгород", "Житомир",
    "Чернівці", "Черкаси", "Полтава", "Миколаїв", "Івано-Франківськ", "Тернопіль",
    "Суми", "Рівне", "Хмельницький", "Чернігів", "Кропивницький", "Луцьк", "Запоріжжя"
]



def is_same_model(search_model, item_model):
    import re
    search_model = (search_model or "").lower().strip()
    item_model = (item_model or "").lower().strip()
    words = re.findall(r'\b\w+\b', item_model)
    return any(w == search_model or w.startswith(search_model) for w in words)

def normalize_text(value):
    return re.sub(r"\s+", " ", (value or "")).strip()

def normalize_url(url):
    if not url:
        return ""
    if url.startswith("//"):
        return "https:" + url
    if url.startswith("/"):
        return "https://auto.ria.com" + url
    return url

def parse_int(value, default=0):
    if value is None:
        return default
    digits = re.sub(r"[^\d]", "", str(value))
    return int(digits) if digits else default

def parse_float_engine(value, default=2.0):
    if value is None:
        return default
    match = re.search(r"(\d+(?:[.,]\d+)?)", str(value))
    if not match:
        return default
    return float(match.group(1).replace(",", "."))

def unique_list(items):
    seen = set()
    result = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            result.append(item)
    return result


def fetch_html(url):
    return cached_get_text(url, ttl=900)




@lru_cache(maxsize=1)
def get_mark_ids():
    try:
        data = cached_get_json(
            "https://developers.ria.com/auto/categories/1/marks",
            params={"api_key": AUTO_RIA_API_KEY},
            ttl=86400,
        )
        return {
            str(item.get("name", "")).lower(): item.get("value")
            for item in (data or [])
            if item.get("name") and item.get("value")
        }
    except Exception:
        return {}

@lru_cache(maxsize=128)
def get_model_ids(mark_name):
    mark_ids = get_mark_ids()
    mark_id = mark_ids.get((mark_name or "").lower())
    if not mark_id:
        return {}
    try:
        data = cached_get_json(
            f"https://developers.ria.com/auto/categories/1/marks/{mark_id}/models",
            params={"api_key": AUTO_RIA_API_KEY},
            ttl=86400,
        )
        return {
            str(item.get("name", "")).lower(): item.get("value")
            for item in (data or [])
            if item.get("name") and item.get("value")
        }
    except Exception:
        return {}

def resolve_model_id(brand, model):
    model_map = get_model_ids(brand)
    model_key = (model or "").strip().lower()
    if not model_map or not model_key:
        return None
    direct = model_map.get(model_key)
    if direct:
        return direct

    normalized = re.sub(r"[^a-z0-9]+", "", model_key)
    for name, model_id in model_map.items():
        if normalized and normalized == re.sub(r"[^a-z0-9]+", "", name):
            return model_id
    for name, model_id in model_map.items():
        if model_key in name or name in model_key:
            return model_id
    return None

def fetch_auto_info_price(auto_id):
    try:
        info = cached_get_json(
            "https://developers.ria.com/auto/info",
            params={"api_key": AUTO_RIA_API_KEY, "auto_id": auto_id},
            ttl=3600,
        )
        usd = info.get("USD") or info.get("priceUSD")
        if not usd:
            uah = info.get("UAH") or info.get("priceUAH")
            if uah:
                usd = int(int(uah) / 40)
        return int(usd) if usd else None
    except Exception:
        return None

def robust_market_price(prices, year, mileage, brand):
    if not prices:
        return None

    prices = sorted([int(p) for p in prices if p and int(p) > 1000])
    if not prices:
        return None

    if len(prices) >= 6:
        cut = max(1, int(len(prices) * 0.15))
        if len(prices) > cut * 2:
            prices = prices[cut:-cut]

    median_price = statistics.median(prices)
    age = max(2026 - int(year or 2020), 0)
    mileage = int(mileage or 0)

    year_bonus = 1.0
    if age <= 2:
        year_bonus = 1.07
    elif age <= 5:
        year_bonus = 1.04
    elif age >= 10:
        year_bonus = 0.96

    mileage_factor = 1.0
    if mileage:
        mileage_factor -= min(max(mileage - 60000, 0) / 300000, 0.10)
        mileage_factor += min(max(60000 - mileage, 0) / 300000, 0.05)

    brand_factor = 1.0
    if brand in ["BMW", "Mercedes-Benz", "Audi", "Lexus", "Porsche", "Land Rover", "Tesla"]:
        brand_factor = 1.03

    return int(median_price * year_bonus * mileage_factor * brand_factor)

def get_autoria_average_price(brand, model, year, listing_price, mileage=0):
    cache_key = ("avg_price", brand, model, int(year or 0), int(listing_price or 0), int(mileage or 0))
    cached = ttl_get(cache_key)
    if cached is not None:
        return cached

    try:
        marka_id = get_mark_ids().get((brand or "").lower())
        model_id = resolve_model_id(brand, model)
        if not marka_id or not model_id:
            return ttl_set(cache_key, estimate_avg_price_ua(brand, model, year, listing_price, mileage), 3600)

        params = {
            "api_key": AUTO_RIA_API_KEY,
            "category_id": 1,
            "marka_id": marka_id,
            "model_id": model_id,
            "countpage": 50,
            "page": 0,
            "s_yers[0]": max(int(year or 2020) - 2, 1990),
            "po_yers[0]": min(int(year or 2020) + 2, 2026),
            "with_photo": 1,
        }
        data = cached_get_json("https://developers.ria.com/auto/search", params=params, ttl=1800)
        ids = (((data or {}).get("result") or {}).get("search_result") or {}).get("ids", [])
        ids = ids[:18]
        if not ids:
            return ttl_set(cache_key, estimate_avg_price_ua(brand, model, year, listing_price, mileage), 3600)

        with ThreadPoolExecutor(max_workers=8) as executor:
            prices = [p for p in executor.map(fetch_auto_info_price, ids) if p]

        market = robust_market_price(prices, year, mileage, brand)
        if market:
            return ttl_set(cache_key, int(market), 3600)
    except Exception:
        pass

    return ttl_set(cache_key, estimate_avg_price_ua(brand, model, year, listing_price, mileage), 3600)

def estimate_avg_price_ua(brand, model, year, listing_price, mileage=0):
    listing_price = int(listing_price or 12000)
    year = int(year or 2020)
    mileage = int(mileage or 0)

    age = max(2026 - year, 0)

    age_multiplier = 1.85
    if age <= 2:
        age_multiplier = 2.35
    elif age <= 4:
        age_multiplier = 2.15
    elif age <= 7:
        age_multiplier = 1.95
    elif age <= 10:
        age_multiplier = 1.75
    else:
        age_multiplier = 1.55

    premium_brands = {"BMW": 0.22, "Mercedes-Benz": 0.24, "Audi": 0.18, "Lexus": 0.18,
                      "Porsche": 0.30, "Land Rover": 0.24, "Tesla": 0.20, "Volvo": 0.12}
    brand_bonus = premium_brands.get(brand, 0.0)

    suv_models = ["x", "q", "gle", "gls", "rx", "nx", "cx", "rav4", "highlander", "sportage", "sorento", "tucson", "santa fe", "tiguan", "touareg", "cayenne", "macan"]
    model_key = (model or "").lower()
    body_bonus = 0.08 if any(token in model_key for token in suv_models) else 0.0

    mileage_penalty = min(mileage // 10000, 25) * 140

    estimated = int(listing_price * (age_multiplier + brand_bonus + body_bonus) - mileage_penalty)
    floor_price = int(listing_price * 1.55)
    return max(estimated, floor_price)

def parse_drive(text):

    t = (text or "").lower()
    if "quattro" in t or "xdrive" in t or "awd" in t or "4x4" in t or "4wd" in t:
        return "Повний"
    if "rear" in t or "rwd" in t:
        return "Задній"
    return "Передній"

def parse_city(text):
    for city in CITY_NAMES:
        if city.lower() in (text or "").lower():
            return city
    m = re.search(r"([А-ЯІЇЄA-Z][а-яіїєA-Za-z'\-]+)\s*\(\s*від", text or "")
    return m.group(1) if m else "Не вказано"

def parse_tags(text):
    tags = []
    known = ["Нерозмитнений", "Авто не в Україні", "Був в ДТП", "Доступний кредит", "Перевірений VIN"]
    for tag in known:
        if tag.lower() in (text or "").lower():
            tags.append(tag)
    return tags

def parse_fuel_and_engine(text):
    t = text or ""
    fuel = "Не вказано"
    for item in ["Бензин", "Дизель", "Гібрид", "Електро", "Газ", "Газ/Бензин"]:
        if item.lower() in t.lower():
            fuel = item
            break
    engine = parse_float_engine(t, 0.0 if fuel == "Електро" else 2.0)
    return fuel, engine

def parse_transmission(text):
    t = (text or "").lower()
    if "автомат" in t:
        return "Автомат"
    if "механ" in t:
        return "Механіка"
    if "вариатор" in t:
        return "Варіатор"
    if "робот" in t:
        return "Робот"
    return "Не вказано"

def extract_candidate_cards(soup):
    cards = []

    # 1) New layout
    cards = soup.select("section.ticket-item")

    # 2) Old layout
    if not cards:
        cards = soup.select("div.content-bar")

    # 3) Fallback heuristic
    if not cards:
        for div in soup.find_all("div"):
            text = div.get_text(" ", strip=True)
            if "$" in text and "км" in text and len(text) < 2000:
                link = div.find("a", href=True)
                if link and "/auto_" in link.get("href", ""):
                    cards.append(div)

    # deduplicate
    unique = []
    seen = set()
    for c in cards:
        key = str(c)[:200]
        if key not in seen:
            seen.add(key)
            unique.append(c)
    return unique


def parse_ria_card(card):
    text = normalize_text(card.get_text(" ", strip=True))

    link_tag = None
    for a in card.find_all("a", href=True):
        href = a.get("href", "")
        if "/uk/auto_" in href and normalize_text(a.get_text(" ", strip=True)):
            link_tag = a
            break

    if not link_tag:
        return None

    title = normalize_text(link_tag.get_text(" ", strip=True))
    title = re.sub(r"\s+", " ", title)
    title_match = re.match(r"(.+?)\s+(\d{4})$", title)
    if title_match:
        full_name = title_match.group(1)
        year = int(title_match.group(2))
    else:
        full_name = title
        year = parse_int(regex_group(r"(\d{4})", title), 2020)

    parts = full_name.split()
    brand = parts[0] if parts else "Авто"
    model = " ".join(parts[1:]) if len(parts) > 1 else "Модель"

    image_url = ""
    img = card.find("img")
    if img:
        image_url = normalize_url(
            img.get("src") or img.get("data-src") or img.get("data-lazy") or img.get("data-lazy-src") or img.get("data-srcset") or ""
        )
        if "," in image_url and "http" in image_url:
            image_url = image_url.split(",")[0].strip().split(" ")[0]
    if not image_url:
        image_url = "https://placehold.co/800x600?text=No+Photo"

    lot_url = normalize_url(link_tag.get("href", ""))
    lot_price = parse_int(regex_group(r"([0-9\s]+)\s*\$", text), 0)

    mileage = 0
    m1 = re.search(r"([0-9]+)\s*тис\.\s*км", text, re.I)
    if m1:
        mileage = int(m1.group(1)) * 1000
    else:
        mileage = parse_int(regex_group(r"([0-9\s]+)\s*км", text), 0)

    fuel_engine_text = regex_group(r"(Бензин[^•]+л\.|Дизель[^•]+л\.|Гібрид[^•]+л\.|Електро)", text) or text
    fuel, engine = parse_fuel_and_engine(fuel_engine_text)
    transmission = parse_transmission(text)
    drive = parse_drive(text)
    location = parse_city(text)
    vin_match = re.search(r"\b([A-HJ-NPR-Z0-9]{17})\b", text)
    vin = vin_match.group(1) if vin_match else ""

    damage = "Не вказано"
    if "був в дтп" in text.lower():
        damage = "Був в ДТП"
    elif "нерозмитнений" in text.lower():
        damage = "Нерозмитнений"

    tags = parse_tags(text)
    avg_price_ua = get_autoria_average_price(brand, model, year, lot_price, mileage)
    description = text[:380] + ("..." if len(text) > 380 else "")
    lot_id = hashlib.md5(lot_url.encode("utf-8")).hexdigest()[:16]

    return {
        "id": lot_id,
        "source": "AUTO.RIA • Пригон США",
        "brand": brand,
        "model": model,
        "title": f"{brand} {model}",
        "year": year or 2020,
        "engine": engine,
        "fuel": fuel,
        "transmission": transmission,
        "drive": drive,
        "mileage": mileage,
        "lot_price": lot_price,
        "avg_price_ua": avg_price_ua,
        "image_url": image_url,
        "description": description,
        "vin": vin,
        "lot_number": "",
        "location": location,
        "sale_date": "",
        "seller": "AUTO.RIA дилер",
        "primary_damage": damage,
        "secondary_damage": "",
        "loss_type": damage,
        "start_code": "",
        "sale_status": ", ".join(tags) if tags else "Активне оголошення",
        "gallery": [image_url],
        "lot_url": lot_url,
    }

def regex_group(pattern, text, flags=re.I):
    match = re.search(pattern, text or "", flags)
    return normalize_text(match.group(1)) if match else ""

def matches_filters(lot, max_price="", mileage_to="", damage=""):
    if max_price:
        try:
            if int(lot.get("lot_price") or 0) > int(max_price):
                return False
        except ValueError:
            pass
    if mileage_to:
        try:
            if int(lot.get("mileage") or 0) > int(mileage_to):
                return False
        except ValueError:
            pass
    if damage:
        damage_text = f"{lot.get('primary_damage','')} {lot.get('secondary_damage','')} {lot.get('loss_type','')}".lower()
        mapping = {
            "front": ["front", "перед"],
            "rear": ["rear", "зад"],
            "side": ["side", "бок", "лів", "прав"],
            "water": ["water", "flood", "вод"],
            "hail": ["hail", "град"],
            "mechanical": ["mechanical", "механ"],
            "theft": ["theft", "викрад"],
            "normal": ["normal wear", "знос"],
        }
        if not any(token in damage_text for token in mapping.get(damage, [damage])):
            return False
    return True

def fetch_ria_import_page(page=1):
    url = AUTO_RIA_IMPORT_URL if page == 1 else f"{AUTO_RIA_IMPORT_URL}?page={page}"
    return fetch_html(url)


def fetch_multiple_pages(max_page=8):
    pages = range(1, max_page + 1)
    with ThreadPoolExecutor(max_workers=6) as executor:
        return list(executor.map(fetch_ria_import_page, pages))

def enrich_lot(item):
    try:
        detail = parse_ria_lot_detail(item["lot_url"])
        for k in [
            "image_url", "gallery", "vin", "location", "fuel", "transmission", "drive",
            "engine", "mileage", "primary_damage", "lot_price", "avg_price_ua",
            "description", "title", "brand", "model", "year"
        ]:
            if detail.get(k):
                item[k] = detail.get(k)
    except Exception:
        pass
    return item

def fetch_real_lots(brand, model="", year_from="", year_to="", max_price="", mileage_to="", damage="", limit=40):
    brand = (brand or "").strip()
    model = (model or "").strip().lower()
    if not brand:
        return []

    cache_key = ("real_lots", brand.lower(), model, year_from, year_to, max_price, mileage_to, damage, limit)
    cached = ttl_get(cache_key)
    if cached is not None:
        return cached

    lots = []
    seen = set()
    pages_html = fetch_multiple_pages(max_page=8)

    for html in pages_html:
        if not html:
            continue
        try:
            soup = BeautifulSoup(html, "html.parser")
        except Exception:
            continue

        cards = extract_candidate_cards(soup)
        if len(cards) < 5:
            cards = soup.find_all("div")
        for card in cards:
            item = parse_ria_card(card)
            if not item:
                continue
            if item["lot_url"] in seen:
                continue
            seen.add(item["lot_url"])

            if brand.lower() not in item["brand"].lower():
                continue
            if model:
                if not is_same_model(model, item["model"]):
                    continue
            if year_from and int(item["year"]) < int(year_from):
                continue
            if year_to and int(item["year"]) > int(year_to):
                continue
            if not matches_filters(item, max_price, mileage_to, damage):
                continue

            if not item.get("image_url"):
                item["image_url"] = "https://placehold.co/800x600?text=No+Photo"
            lots.append(item)
            if len(lots) >= limit:
                break
        if len(lots) >= limit:
            break

    enrich_count = min(len(lots), 12)
    if enrich_count:
        with ThreadPoolExecutor(max_workers=6) as executor:
            enriched = list(executor.map(enrich_lot, lots[:enrich_count]))
        lots[:enrich_count] = enriched

    return ttl_set(cache_key, lots, 900)


def fetch_featured_real_lots():
    featured_queries = [
        ("BMW", "X5"),
        ("Audi", "Q7"),
        ("Toyota", "Camry"),
        ("Tesla", "Model 3"),
        ("Honda", "CR-V"),
        ("Mercedes-Benz", "GLE"),
    ]
    lots = []
    for brand, model in featured_queries:
        try:
            part = fetch_real_lots(brand, model, limit=2)
            lots.extend(part[:2])
        except Exception:
            continue
    return lots[:8]

def _parse_ria_lot_detail_uncached(url):
    html = fetch_html(url)
    soup = BeautifulSoup(html, "html.parser")
    full_text = normalize_text(soup.get_text(" ", strip=True))

    title_tag = soup.find("h1")
    title = normalize_text(title_tag.get_text(" ", strip=True)) if title_tag else normalize_text(extract_meta(soup, "property", "og:title"))
    title_match = re.match(r"(.+?)\s+(\d{4})$", title)
    if title_match:
        full_name = title_match.group(1)
        year = int(title_match.group(2))
    else:
        full_name = title
        year = parse_int(regex_group(r"(\d{4})", title), 2020)

    parts = full_name.split()
    brand = parts[0] if parts else "Авто"
    model = " ".join(parts[1:]) if len(parts) > 1 else "Модель"

    gallery = []
    for img in soup.find_all("img"):
        src = normalize_url(img.get("src") or img.get("data-src") or img.get("data-lazy") or "")
        if not src:
            continue
        low = src.lower()
        if any(x in low for x in ["logo", "avatar", "sprite", "1x1", "blank"]):
            continue
        if "auto.ria" in low or "cdn" in low or src.startswith("http"):
            gallery.append(src)
    gallery = unique_list(gallery)
    if not gallery:
        og = extract_meta(soup, "property", "og:image")
        if og:
            gallery = [og]
    image_url = gallery[0] if gallery else "https://placehold.co/1200x800?text=No+Photo"

    lot_price = parse_int(regex_group(r"([0-9\s]+)\s*\$", full_text), 0)
    vin_match = re.search(r"\b([A-HJ-NPR-Z0-9]{17})\b", full_text)
    vin = vin_match.group(1) if vin_match else ""
    mileage = 0
    m1 = re.search(r"([0-9]+)\s*тис\.\s*км", full_text, re.I)
    if m1:
        mileage = int(m1.group(1)) * 1000
    else:
        mileage = parse_int(regex_group(r"([0-9\s]+)\s*км", full_text), 0)

    fuel_engine_text = regex_group(r"(Бензин[^•]+л\.|Дизель[^•]+л\.|Гібрид[^•]+л\.|Електро)", full_text) or full_text
    fuel, engine = parse_fuel_and_engine(fuel_engine_text)
    transmission = parse_transmission(full_text)
    drive = parse_drive(full_text)
    location = parse_city(full_text)
    damage = "Був в ДТП" if "був в дтп" in full_text.lower() else "Не вказано"

    avg_price_ua = get_autoria_average_price(brand, model, year, lot_price, mileage)
    lot_id = hashlib.md5(url.encode("utf-8")).hexdigest()[:16]

    return {
        "id": lot_id,
        "source": "AUTO.RIA • Пригон США",
        "brand": brand,
        "model": model,
        "title": f"{brand} {model}",
        "year": year or 2020,
        "engine": engine,
        "fuel": fuel,
        "transmission": transmission,
        "drive": drive,
        "mileage": mileage,
        "lot_price": lot_price,
        "avg_price_ua": avg_price_ua,
        "image_url": image_url,
        "description": full_text[:500] + ("..." if len(full_text) > 500 else ""),
        "vin": vin,
        "lot_number": "",
        "location": location,
        "sale_date": "",
        "seller": "AUTO.RIA дилер",
        "primary_damage": damage,
        "secondary_damage": "",
        "loss_type": damage,
        "start_code": "",
        "sale_status": "Активне оголошення",
        "gallery": gallery[:12] if gallery else [image_url],
        "lot_url": url,
    }

@lru_cache(maxsize=512)
def parse_ria_lot_detail(url):
    return _parse_ria_lot_detail_uncached(url)

def extract_meta(soup, attr, value, content_attr="content"):
    tag = soup.find("meta", attrs={attr: value})
    if tag:
        return tag.get(content_attr, "").strip()
    return ""

def object_from_dict(data):
    return SimpleNamespace(**data)
# --------------------------------------------------
# ДОПОМІЖНІ ФУНКЦІЇ
# --------------------------------------------------

def calc_turnkey(price, engine, year):
    delivery = 1800
    auction_fee = 600
    current_year = 2026
    age = max(current_year - year, 0)
    customs = int(price * 0.10 + engine * 50 + age * 100)
    total = int(price + delivery + auction_fee + customs)
    return {
        "delivery": delivery,
        "auction_fee": auction_fee,
        "customs": customs,
        "total": total
    }

def money(v):
    return f"{int(v):,}".replace(",", " ")

def render_page(content, title="Авто з США"):
    return render_template_string(LAYOUT, content=content, title=title, brands_models=BRANDS_MODELS)


def car_card_html(car):
    calc = calc_turnkey(car.lot_price or 0, car.engine or 2.0, car.year or 2020)
    turnkey = calc["total"]
    market_price = max(int(car.avg_price_ua or 0), int(turnkey + 1000))
    savings = market_price - turnkey
    savings_class = "good" if savings >= 0 else "bad"
    savings_text = f"${money(abs(savings))}"
    if savings < 0:
        savings_text = "-" + savings_text

    lot_url_q = quote_plus(getattr(car, "lot_url", ""))

    vin_block = f'<div class="muted">VIN: {car.vin}</div>' if getattr(car, "vin", "") else ""
    damage_block = f'<div class="muted">Пошкодження: {car.primary_damage}</div>' if getattr(car, "primary_damage", "") else ""
    location_block = f'<div class="muted">Локація: {getattr(car, "location", "")}</div>' if getattr(car, "location", "") else ""
    mileage_text = f"{money(car.mileage)} км" if getattr(car, "mileage", 0) else "Пробіг не вказано"
    lot_price_label = "Ціна на аукціоні США" if "AUTO.RIA" in getattr(car, "source", "") else ("Ціна / оцінка лота" if not getattr(car, "lot_price", 0) else "Ціна в США")
    market_label = "Орієнтовна ринкова ціна" if "AUTO.RIA" in getattr(car, "source", "") else "Орієнтовна ціна AUTO.RIA"

    return f"""
    <div class="car-card">
        <div class="car-image-wrap">
            <img loading="lazy" src="{car.image_url or 'https://placehold.co/800x600?text=No+Photo'}" alt="{car.brand} {car.model}">
            <div class="auction-badge">{car.source}</div>
        </div>
        <div class="car-content">
            <h3>{car.brand} {car.model}</h3>
            <div class="muted">{car.year} рік • {mileage_text}</div>
            {location_block}
            {vin_block}
            {damage_block}

            <div class="spec-grid">
                <div class="spec-item"><span>Двигун</span><b>{car.engine} л</b></div>
                <div class="spec-item"><span>Паливо</span><b>{car.fuel}</b></div>
                <div class="spec-item"><span>КПП</span><b>{car.transmission}</b></div>
                <div class="spec-item"><span>Привід</span><b>{car.drive}</b></div>
            </div>

            <div class="price-grid">
                <div class="price-box">
                    <span>{lot_price_label}</span>
                    <b>${money(car.lot_price or 0)}</b>
                </div>
                <div class="price-box">
                    <span>{market_label}</span>
                    <b>${money(market_price)}</b>
                </div>
                <div class="price-box accent">
                    <span>Ціна під ключ</span>
                    <b>${money(turnkey)}</b>
                </div>
                <div class="price-box {savings_class}">
                    <span>Економія</span>
                    <b>{savings_text}</b>
                </div>
            </div>

            <div style="display:flex; gap:10px; flex-wrap:wrap;">
                <a class="btn" href="/lot?url={lot_url_q}">Детальніше</a>
                <a class="btn btn-outline" href="{getattr(car, 'lot_url', '#')}" target="_blank">Відкрити оголошення</a>
            </div>
        </div>
    </div>
    """
# --------------------------------------------------
# ОСНОВНИЙ ШАБЛОН
# --------------------------------------------------

LAYOUT = """
<!DOCTYPE html>
<html lang="uk">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{{title}}</title>
    <style>
        * { box-sizing:border-box; }
        body {
            margin:0;
            font-family: Arial, sans-serif;
            background:#f4f6fb;
            color:#172033;
        }
        a { text-decoration:none; }
        .wrapper { width:min(1200px, calc(100% - 32px)); margin:0 auto; }

        header {
            background:linear-gradient(135deg, #06132f 0%, #0b1d4d 100%);
            color:white;
        }
        .topbar {
            display:flex;
            justify-content:space-between;
            align-items:center;
            padding:22px 0;
            gap:20px;
            flex-wrap:wrap;
        }
        .logo {
            font-size:20px;
            font-weight:700;
            color:white;
        }
        nav {
            display:flex;
            gap:18px;
            flex-wrap:wrap;
        }
        nav a {
            color:#dbe7ff;
            font-weight:600;
            font-size:15px;
        }
        nav a:hover { color:white; }

        .hero {
            padding:28px 0 42px;
        }
        .hero-grid {
            display:grid;
            grid-template-columns: 1.15fr 0.85fr;
            gap:28px;
            align-items:center;
        }
        .hero h1 {
            font-size:46px;
            margin:0 0 14px;
            line-height:1.08;
        }
        .hero p {
            color:#d7e3ff;
            font-size:18px;
            line-height:1.55;
            margin:0 0 22px;
        }
        .hero-box {
            background:rgba(255,255,255,0.08);
            border:1px solid rgba(255,255,255,0.12);
            border-radius:22px;
            padding:22px;
            backdrop-filter: blur(8px);
        }
        .hero-img {
            width:100%;
            border-radius:22px;
            display:block;
            height:360px;
            object-fit:cover;
            background:#0f1e44;
        }

        .search-panel {
            background:white;
            margin-top:-30px;
            position:relative;
            z-index:10;
            border-radius:20px;
            box-shadow:0 14px 36px rgba(10, 20, 60, 0.12);
            padding:22px;
        }

        .search-grid {
            display:grid;
            grid-template-columns: repeat(4, 1fr);
            align-items:end;
            gap:14px;
        }

        .field label {
            display:block;
            font-size:13px;
            color:#667188;
            margin-bottom:6px;
            font-weight:700;
        }

        input, select {
            width:100%;
            height:46px;
            border-radius:12px;
            border:1px solid #d7deea;
            padding:0 14px;
            font-size:15px;
            outline:none;
            background:white;
        }
        input:focus, select:focus {
            border-color:#2f68ff;
        }

        .btn {
            display:inline-flex;
            align-items:center;
            justify-content:center;
            border:none;
            border-radius:12px;
            background:#2f68ff;
            color:white;
            font-weight:700;
            padding:12px 18px;
            cursor:pointer;
            font-size:15px;
        }
        .btn:hover { background:#2158eb; }

        .btn-outline {
            background:white;
            color:#2f68ff;
            border:1px solid #2f68ff;
        }

        main { padding:34px 0 60px; }

        .section {
            margin-bottom:34px;
        }
        .section-head {
            display:flex;
            justify-content:space-between;
            align-items:end;
            gap:16px;
            margin-bottom:18px;
            flex-wrap:wrap;
        }
        .section h2 {
            margin:0;
            font-size:30px;
            color:#0f1a33;
        }
        .section p.lead {
            margin:8px 0 0;
            color:#6d778d;
            line-height:1.5;
        }

        .brands-grid {
            display:grid;
            grid-template-columns: repeat(4, 1fr);
            align-items:end;
            gap:14px;
        }
        .brand-card {
            background:white;
            border-radius:16px;
            padding:18px;
            box-shadow:0 8px 24px rgba(25,40,80,0.08);
            border:1px solid #eef1f7;
        }
        .brand-card b {
            display:block;
            font-size:18px;
            margin-bottom:10px;
        }
        .brand-card span {
            display:block;
            color:#6d778d;
            font-size:14px;
            margin:4px 0;
        }

        .cars-grid {
            display:grid;
            grid-template-columns: repeat(3, 1fr);
            gap:20px;
        }
        .toolbar { display:flex; gap:12px; flex-wrap:wrap; align-items:center; justify-content:space-between; margin:14px 0 22px; }
        .pill { display:inline-flex; align-items:center; gap:8px; background:#eef4ff; color:#11306b; border:1px solid #d8e4ff; padding:8px 12px; border-radius:999px; font-size:13px; font-weight:700; }
        .pagination { display:flex; gap:8px; flex-wrap:wrap; justify-content:center; margin-top:24px; }
        .page-link { min-width:42px; height:42px; padding:0 14px; border-radius:12px; display:inline-flex; align-items:center; justify-content:center; border:1px solid #d7deea; background:white; color:#1a2a49; font-weight:700; }
        .page-link.active { background:#2f68ff; color:white; border-color:#2f68ff; }
        .stats-grid { display:grid; grid-template-columns:repeat(3,1fr); gap:14px; margin-top:18px; }
        .stat-card { background:rgba(255,255,255,0.08); border:1px solid rgba(255,255,255,0.12); border-radius:16px; padding:14px 16px; }
        .stat-card span { display:block; color:#d7e3ff; font-size:13px; margin-bottom:6px; }
        .stat-card b { font-size:24px; color:white; }
        .car-card {
            background:white;
            border-radius:20px;
            overflow:hidden;
            box-shadow:0 10px 28px rgba(20,40,80,0.09);
            border:1px solid #eef1f6;
            display:flex;
            flex-direction:column;
        }
        .car-image-wrap {
            position:relative;
        }
        .car-card img {
            width:100%;
            height:230px;
            object-fit:cover;
            display:block;
        }
        .auction-badge {
            position:absolute;
            top:14px;
            left:14px;
            background:rgba(7, 18, 48, 0.88);
            color:white;
            padding:8px 10px;
            border-radius:999px;
            font-size:12px;
            font-weight:700;
        }
        .car-content {
            padding:18px;
        }
        .car-content h3 {
            margin:0 0 8px;
            font-size:24px;
        }
        .muted {
            color:#6d778d;
            font-size:14px;
        }

        .spec-grid {
            display:grid;
            grid-template-columns: repeat(2, 1fr);
            gap:10px;
            margin:16px 0;
        }
        .spec-item {
            background:#f8faff;
            border:1px solid #eef2f8;
            border-radius:12px;
            padding:10px 12px;
        }
        .spec-item span {
            display:block;
            color:#6d778d;
            font-size:12px;
            margin-bottom:4px;
        }
        .spec-item b {
            font-size:14px;
        }

        .price-grid {
            display:grid;
            grid-template-columns: repeat(2, 1fr);
            gap:10px;
            margin:14px 0 18px;
        }
        .price-box {
            border-radius:14px;
            padding:12px;
            background:#f7f9fd;
            border:1px solid #ebeff6;
        }
        .price-box span {
            display:block;
            color:#6d778d;
            font-size:12px;
            margin-bottom:6px;
        }
        .price-box b {
            font-size:18px;
            color:#16213b;
        }
        .price-box.accent {
            background:#eef4ff;
            border-color:#d8e4ff;
        }
        .price-box.good b { color:#119c52; }
        .price-box.bad b { color:#d03939; }

        .steps-grid {
            display:grid;
            grid-template-columns: repeat(4, 1fr);
            align-items:end;
            gap:18px;
        }
        .step-card {
            background:white;
            border-radius:18px;
            padding:20px;
            box-shadow:0 10px 26px rgba(20,40,80,0.08);
        }
        .step-number {
            width:42px;
            height:42px;
            border-radius:50%;
            background:#2f68ff;
            color:white;
            display:flex;
            align-items:center;
            justify-content:center;
            font-weight:700;
            margin-bottom:14px;
        }

        .two-grid {
            display:grid;
            grid-template-columns: 1fr 1fr;
            gap:24px;
        }
        .panel {
            background:white;
            border-radius:20px;
            padding:22px;
            box-shadow:0 10px 26px rgba(20,40,80,0.08);
        }

        .calculator-grid {
            display:grid;
            grid-template-columns: repeat(4, 1fr);
            align-items:end;
            gap:12px;
        }
        .calc-result {
            margin-top:18px;
            border-radius:16px;
            background:#f7faff;
            border:1px solid #e7edf8;
            padding:16px;
        }
        .calc-row {
            display:flex;
            justify-content:space-between;
            gap:12px;
            padding:8px 0;
            border-bottom:1px solid #e8edf7;
        }
        .calc-row:last-child { border-bottom:none; }

        .list-clean {
            padding-left:18px;
            margin:0;
            color:#5e687d;
            line-height:1.7;
        }

        .detail-grid {
            display:grid;
            grid-template-columns: 1.05fr 0.95fr;
            gap:24px;
        }
        .detail-image {
            width:100%;
            height:420px;
            object-fit:cover;
            border-radius:22px;
            display:block;
        }
        .thumb-image {
            width:100%;
            height:80px;
            object-fit:cover;
            border-radius:12px;
            display:block;
        }

        footer {
            background:#07132f;
            color:#dce6ff;
            padding:28px 0;
            margin-top:50px;
        }
        footer p { margin:6px 0; }

        .empty {
            background:white;
            padding:30px;
            border-radius:20px;
            text-align:center;
            color:#6d778d;
            box-shadow:0 10px 26px rgba(20,40,80,0.08);
        }

        @media (max-width: 1100px) {
            .search-grid { grid-template-columns: repeat(3, 1fr); }
            .stats-grid { grid-template-columns:1fr; }
            .cars-grid { grid-template-columns: repeat(2, 1fr); }
            .brands-grid { grid-template-columns: repeat(3, 1fr); }
            .steps-grid { grid-template-columns: repeat(2, 1fr); }
            .hero-grid, .two-grid, .detail-grid { grid-template-columns: 1fr; }
        }

        @media (max-width: 720px) {
            .search-grid, .calculator-grid, .cars-grid, .brands-grid, .steps-grid { grid-template-columns: 1fr; }
            .hero h1 { font-size:34px; }
            .wrapper { width:min(100% - 20px, 1200px); }
        }
    </style>
</head>
<body>

<header>
    <div class="wrapper">
        <div class="topbar">
            <a class="logo" href="/">🚗 Авто з США</a>
            <nav>
                <a href="/">Головна</a>
                <a href="/search">Пошук авто</a>
                <a href="/calculator">Калькулятор</a>
                <a href="/how-it-works">Етапи пригону</a>
                <a href="/contacts">Контакти</a>
            </nav>
        </div>
        {% if request.path == "/" %}
        <div class="hero">
            <div class="hero-grid">
                <div class="hero-box">
                    <h1>Пригін авто з США під ключ</h1>
                    <p>
                        Пошук реальних авто з розділу “Авто під пригон з США” на AUTO.RIA. Порівняння цін, розрахунок вартості під ключ та оцінка економії.
                    </p>
                    <a class="btn" href="/search">Почати пошук</a>
                    <div class="stats-grid">
                        <div class="stat-card"><span>Реальні лоти</span><b>8+</b></div>
                        <div class="stat-card"><span>Марок у каталозі</span><b>25</b></div>
                        <div class="stat-card"><span>Оцінка під ключ</span><b>Онлайн</b></div>
                    </div>
                </div>
                <div>
                    <img class="hero-img" src="https://images.unsplash.com/photo-1492144534655-ae79c964c9d7?q=80&w=1200&auto=format&fit=crop" alt="Авто">
                </div>
            </div>
        </div>
        {% endif %}
    </div>
</header>

<div class="wrapper">
    {{content|safe}}
</div>

<footer>
    <div class="wrapper">
        <p><b>Авто з США</b> — дипломний веб-проєкт на Python Flask</p>
        <p>Функціонал: пошук авто, каталог лотів, середня ціна в Україні, калькулятор під ключ</p>
    </div>
</footer>

<script>
    const modelsByBrand = {{ brands_models|tojson }};
    function updateModels(brandSelectId, modelSelectId, selectedModel="") {
        const brandSelect = document.getElementById(brandSelectId);
        const modelSelect = document.getElementById(modelSelectId);
        if (!brandSelect || !modelSelect) return;

        const brand = brandSelect.value;
        modelSelect.innerHTML = "";

        const first = document.createElement("option");
        first.value = "";
        first.textContent = "Оберіть модель";
        modelSelect.appendChild(first);

        if (modelsByBrand[brand]) {
            modelsByBrand[brand].forEach(function(model) {
                const option = document.createElement("option");
                option.value = model;
                option.textContent = model;
                if (selectedModel === model) {
                    option.selected = true;
                }
                modelSelect.appendChild(option);
            });
        }
    }

    document.addEventListener("DOMContentLoaded", function() {
        const brandMain = document.getElementById("brand");
        if (brandMain) {
            const currentModel = brandMain.getAttribute("data-current-model") || "";
            updateModels("brand", "model", currentModel);
            brandMain.addEventListener("change", function() {
                updateModels("brand", "model", "");
            });
        }

        const brandCalc = document.getElementById("brand_calc");
        if (brandCalc) {
            const currentModelCalc = brandCalc.getAttribute("data-current-model") || "";
            updateModels("brand_calc", "model_calc", currentModelCalc);
            brandCalc.addEventListener("change", function() {
                updateModels("brand_calc", "model_calc", "");
            });
        }
    });
</script>

</body>
</html>
"""

# --------------------------------------------------
# НАПОВНЕННЯ БАЗИ
# --------------------------------------------------

def seed_data():
    if Car.query.count() > 0:
        return

    cars = [
        Car(
            source="Copart",
            brand="BMW",
            model="X5",
            year=2020,
            engine=3.0,
            fuel="Бензин",
            transmission="Автомат",
            drive="Повний",
            mileage=64000,
            lot_price=15400,
            avg_price_ua=28500,
            image_url="https://images.unsplash.com/photo-1555215695-3004980ad54e?q=80&w=1200&auto=format&fit=crop",
            description="Популярний кросовер преміум-класу з хорошим запасом потужності, повним приводом та високим попитом на українському ринку."
        ),
        Car(
            source="IAAI",
            brand="BMW",
            model="X5",
            year=2019,
            engine=2.0,
            fuel="Дизель",
            transmission="Автомат",
            drive="Повний",
            mileage=82000,
            lot_price=13800,
            avg_price_ua=25200,
            image_url="https://images.unsplash.com/photo-1503376780353-7e6692767b70?q=80&w=1200&auto=format&fit=crop",
            description="Надійний дизельний варіант BMW X5 для далеких поїздок та міського використання."
        ),
        Car(
            source="Copart",
            brand="Audi",
            model="Q7",
            year=2018,
            engine=3.0,
            fuel="Бензин",
            transmission="Автомат",
            drive="Повний",
            mileage=91000,
            lot_price=16700,
            avg_price_ua=30100,
            image_url="https://images.unsplash.com/photo-1606664515524-ed2f786a0bd6?q=80&w=1200&auto=format&fit=crop",
            description="Просторий сімейний кросовер з преміальним салоном та високим рівнем комфорту."
        ),
        Car(
            source="IAAI",
            brand="Tesla",
            model="Model 3",
            year=2021,
            engine=0.0,
            fuel="Електро",
            transmission="Автомат",
            drive="Задній",
            mileage=33000,
            lot_price=21800,
            avg_price_ua=32900,
            image_url="https://images.unsplash.com/photo-1560958089-b8a1929cea89?q=80&w=1200&auto=format&fit=crop",
            description="Сучасний електромобіль з динамічним розгоном, мінімалістичним салоном і вигідною експлуатацією."
        ),
        Car(
            source="Manheim",
            brand="Toyota",
            model="Camry",
            year=2020,
            engine=2.5,
            fuel="Бензин",
            transmission="Автомат",
            drive="Передній",
            mileage=57000,
            lot_price=14200,
            avg_price_ua=22800,
            image_url="https://images.unsplash.com/photo-1621007947382-bb3c3994e3fb?q=80&w=1200&auto=format&fit=crop",
            description="Один із найпопулярніших седанів для щоденного використання, відомий своєю надійністю."
        ),
        Car(
            source="Copart",
            brand="Mercedes-Benz",
            model="GLE",
            year=2019,
            engine=2.0,
            fuel="Бензин",
            transmission="Автомат",
            drive="Повний",
            mileage=76000,
            lot_price=19900,
            avg_price_ua=33600,
            image_url="https://images.unsplash.com/photo-1511919884226-fd3cad34687c?q=80&w=1200&auto=format&fit=crop",
            description="Стильний та комфортний кросовер преміум-класу з якісними матеріалами салону."
        ),
        Car(
            source="IAAI",
            brand="Honda",
            model="CR-V",
            year=2021,
            engine=1.5,
            fuel="Бензин",
            transmission="Автомат",
            drive="Повний",
            mileage=41000,
            lot_price=14700,
            avg_price_ua=23900,
            image_url="https://images.unsplash.com/photo-1494976388531-d1058494cdd8?q=80&w=1200&auto=format&fit=crop",
            description="Практичний сімейний кросовер із невеликою витратою пального та хорошою ліквідністю."
        ),
        Car(
            source="Copart",
            brand="Ford",
            model="Escape",
            year=2020,
            engine=1.5,
            fuel="Бензин",
            transmission="Автомат",
            drive="Передній",
            mileage=68000,
            lot_price=10900,
            avg_price_ua=18400,
            image_url="https://images.unsplash.com/photo-1549399542-7e3f8b79c341?q=80&w=1200&auto=format&fit=crop",
            description="Доступний кросовер для міста та подорожей із приємним балансом ціни й оснащення."
        ),
        Car(
            source="Manheim",
            brand="Lexus",
            model="RX",
            year=2018,
            engine=3.5,
            fuel="Бензин",
            transmission="Автомат",
            drive="Повний",
            mileage=88000,
            lot_price=18800,
            avg_price_ua=31500,
            image_url="https://images.unsplash.com/photo-1550355291-bbee04a92027?q=80&w=1200&auto=format&fit=crop",
            description="Комфортний преміальний кросовер з високим рівнем надійності та хорошою шумоізоляцією."
        )
    ]
    db.session.add_all(cars)
    db.session.commit()

# --------------------------------------------------
# ГОЛОВНА
# --------------------------------------------------

@app.route("/")
def home():
    try:
        popular = [object_from_dict(item) for item in fetch_featured_real_lots()]
    except Exception:
        popular = Car.query.order_by(Car.id.desc()).limit(6).all()

    brands_html = ""
    for brand, models in list(BRANDS_MODELS.items())[:10]:
        models_preview = "".join([f"<span>{m}</span>" for m in models[:4]])
        brands_html += f"""
        <div class="brand-card">
            <b>{brand}</b>
            {models_preview}
        </div>
        """

    popular_html = "".join([car_card_html(car) for car in popular])
    year_options_from = ''.join([f"<option value='{y}'>{y}</option>" for y in YEARS if y])
    year_options_to = ''.join([f"<option value='{y}' {'selected' if y == '2026' else ''}>{y}</option>" for y in YEARS if y])

    html = f"""
    <div class="search-panel section">
        <form method="get" action="/search">
            <div class="search-grid">
                <div class="field">
                    <label>Марка</label>
                    <select name="brand" id="brand">
                        <option value="">Оберіть марку</option>
                        {''.join([f"<option value='{b}'>{b}</option>" for b in BRANDS_MODELS.keys()])}
                    </select>
                </div>
                <div class="field">
                    <label>Модель</label>
                    <select name="model" id="model">
                        <option value="">Оберіть модель</option>
                    </select>
                </div>
                <div class="field">
                    <label>Рік від</label>
                    <select name="year_from">
                        <option value="">Будь-який</option>
                        {year_options_from}
                    </select>
                </div>
                <div class="field">
                    <label>Рік до</label>
                    <select name="year_to">
                        <option value="">Будь-який</option>
                        {year_options_to}
                    </select>
                </div>
                <div class="field">
                    <label>Макс. ціна в США</label>
                    <input type="number" name="max_price" placeholder="20000">
                </div>
                <div class="field">
                    <label>Пробіг до, км</label>
                    <input type="number" name="mileage_to" placeholder="120000">
                </div>
                <div class="field">
                    <label>Тип пошкодження</label>
                    <select name="damage">
                        {''.join([f"<option value='{v}'>{t}</option>" for v, t in DAMAGE_OPTIONS])}
                    </select>
                </div>
                <div class="field">
                    <label>&nbsp;</label>
                    <button class="btn" type="submit" style="width:100%;">Знайти авто</button>
                </div>
            </div>
        </form>
    </div>

    <main>
        <section class="section">
            <div class="section-head">
                <div>
                    <h2>Популярні марки</h2>
                    <p class="lead">Оберіть потрібну марку та модель для швидкого пошуку автомобіля.</p>
                </div>
            </div>
            <div class="brands-grid">
                {brands_html}
            </div>
        </section>

        <section class="section">
            <div class="section-head">
                <div>
                    <h2>Реальні лоти з аукціонів</h2>
                    <p class="lead">Добірка реальних оголошень з AUTO.RIA: розділ “Авто під пригон з США”.</p>
                </div>
                <a class="btn btn-outline" href="/search">Дивитися всі</a>
            </div>
            <div class="cars-grid">
                {popular_html if popular_html else '<div class="empty"><h3>Не вдалося завантажити реальні лоти</h3><p>Спробуйте виконати пошук вручну нижче або оновіть сторінку трохи пізніше.</p></div>'}
            </div>
        </section>

        <section class="section">
            <div class="section-head">
                <div>
                    <h2>Етапи пригону авто</h2>
                    <p class="lead">Як відбувається підбір, купівля, доставка та оформлення автомобіля зі США.</p>
                </div>
            </div>
            <div class="steps-grid">
                <div class="step-card">
                    <div class="step-number">1</div>
                    <h3>Підбір авто</h3>
                    <p>Пошук автомобіля за маркою, моделлю, роком, бюджетом та характеристиками.</p>
                </div>
                <div class="step-card">
                    <div class="step-number">2</div>
                    <h3>Перевірка лота</h3>
                    <p>Аналіз VIN, пошкоджень, пробігу, фото та орієнтовної ринкової вартості в Україні.</p>
                </div>
                <div class="step-card">
                    <div class="step-number">3</div>
                    <h3>Купівля та доставка</h3>
                    <p>Участь в аукціоні, оплата, транспортування в порт та доставка до України.</p>
                </div>
                <div class="step-card">
                    <div class="step-number">4</div>
                    <h3>Розмитнення</h3>
                    <p>Оформлення документів, розрахунок платежів і підготовка авто до реєстрації.</p>
                </div>
            </div>
        </section>
    </main>
    """
    return render_page(html, "Головна")

# --------------------------------------------------
# ПОШУК
# --------------------------------------------------


@app.route("/search")
def search():
    brand = request.args.get("brand", "").strip()
    model = request.args.get("model", "").strip()
    year_from = request.args.get("year_from", "").strip()
    year_to = request.args.get("year_to", "").strip()
    max_price = request.args.get("max_price", "").strip()
    mileage_to = request.args.get("mileage_to", "").strip()
    damage = request.args.get("damage", "").strip()
    sort_by = request.args.get("sort", "relevance").strip()
    page = max(parse_int(request.args.get("page", "1"), 1), 1)
    per_page = 12

    cars = []
    error_message = ""
    total_found = 0

    if brand:
        try:
            raw_cars = fetch_real_lots(brand, model, year_from, year_to, max_price, mileage_to, damage, limit=36)

            def sort_key(item):
                turnkey = calc_turnkey(item.get("lot_price") or 0, item.get("engine") or 2.0, item.get("year") or 2020)["total"]
                market_price = max(int(item.get("avg_price_ua") or 0), int(turnkey + 1000))
                savings = market_price - turnkey
                mapping = {
                    "price_asc": (item.get("lot_price") or 0, -(item.get("year") or 0)),
                    "price_desc": (-(item.get("lot_price") or 0), -(item.get("year") or 0)),
                    "year_desc": (-(item.get("year") or 0), item.get("lot_price") or 0),
                    "mileage_asc": (item.get("mileage") or 10**9, -(item.get("year") or 0)),
                    "savings_desc": (-savings, item.get("lot_price") or 0),
                    "relevance": (0 if (model and model.lower() == (item.get("model") or "").lower()) else 1,
                                  abs((item.get("year") or 2020) - (parse_int(year_from, item.get("year") or 2020) if year_from else (item.get("year") or 2020))),
                                  item.get("lot_price") or 0),
                }
                return mapping.get(sort_by, mapping["relevance"])

            raw_cars.sort(key=sort_key)
            total_found = len(raw_cars)
            start = (page - 1) * per_page
            end = start + per_page
            cars = [object_from_dict(item) for item in raw_cars[start:end]]
        except Exception:
            error_message = "Не вдалося завантажити реальні лоти. Спробуйте ще раз через кілька секунд."
            cars = []

    results_html = ""
    if cars:
        results_html = "".join([car_card_html(car) for car in cars])
    elif brand or model:
        results_html = f"""
        <div class="empty">
            <h3>{'Помилка завантаження' if error_message else 'Нічого не знайдено'}</h3>
            <p>{error_message or 'Спробуйте змінити параметри пошуку або обрати іншу модель.'}</p>
        </div>
        """
    else:
        results_html = """
        <div class="empty">
            <h3>Оберіть параметри пошуку</h3>
            <p>Вкажіть марку або марку і модель, щоб побачити реальні оголошення з AUTO.RIA.</p>
        </div>
        """

    brand_options = "".join([
        f"<option value='{b}' {'selected' if b == brand else ''}>{b}</option>"
        for b in BRANDS_MODELS.keys()
    ])
    year_from_options = ''.join([f"<option value='{y}' {'selected' if y == year_from else ''}>{y}</option>" for y in YEARS if y])
    year_to_options = ''.join([f"<option value='{y}' {'selected' if y == year_to else ''}>{y}</option>" for y in YEARS if y])
    damage_options = ''.join([f"<option value='{v}' {'selected' if v == damage else ''}>{t}</option>" for v, t in DAMAGE_OPTIONS])

    sort_options = {
        "relevance": "За релевантністю",
        "price_asc": "Ціна: від дешевих",
        "price_desc": "Ціна: від дорогих",
        "year_desc": "Новіші спочатку",
        "mileage_asc": "Менший пробіг",
        "savings_desc": "Найбільша економія",
    }
    sort_select = "".join([f"<option value='{k}' {'selected' if k == sort_by else ''}>{v}</option>" for k, v in sort_options.items()])

    total_pages = max(math.ceil(total_found / per_page), 1) if brand else 1
    base_params = {
        "brand": brand,
        "model": model,
        "year_from": year_from,
        "year_to": year_to,
        "max_price": max_price,
        "mileage_to": mileage_to,
        "damage": damage,
        "sort": sort_by,
    }

    pagination_html = ""
    if total_found > per_page:
        links = []
        for p in range(1, total_pages + 1):
            params = "&".join([f"{quote_plus(str(k))}={quote_plus(str(v))}" for k, v in base_params.items() if v]) + f"&page={p}"
            cls = "page-link active" if p == page else "page-link"
            links.append(f"<a class='{cls}' href='/search?{params}'>{p}</a>")
        pagination_html = f"<div class='pagination'>{''.join(links)}</div>"

    html = f"""
    <main>
        <section class="section">
            <div class="search-panel">
                <form method="get" action="/search">
                    <div class="search-grid">
                        <div class="field">
                            <label>Марка</label>
                            <select name="brand" id="brand" data-current-model="{model}">
                                <option value="">Оберіть марку</option>
                                {brand_options}
                            </select>
                        </div>
                        <div class="field">
                            <label>Модель</label>
                            <select name="model" id="model">
                                <option value="">Оберіть модель</option>
                            </select>
                        </div>
                        <div class="field">
                            <label>Рік від</label>
                            <select name="year_from">
                                <option value="">Будь-який</option>
                                {year_from_options}
                            </select>
                        </div>
                        <div class="field">
                            <label>Рік до</label>
                            <select name="year_to">
                                <option value="">Будь-який</option>
                                {year_to_options}
                            </select>
                        </div>
                        <div class="field">
                            <label>Макс. ціна в США</label>
                            <input type="number" name="max_price" value="{max_price}" placeholder="20000">
                        </div>
                        <div class="field">
                            <label>Пробіг до, км</label>
                            <input type="number" name="mileage_to" value="{mileage_to}" placeholder="120000">
                        </div>
                        <div class="field">
                            <label>Тип пошкодження</label>
                            <select name="damage">
                                {damage_options}
                            </select>
                        </div>
                        <div class="field">
                            <label>Сортування</label>
                            <select name="sort">
                                {sort_select}
                            </select>
                        </div>
                        <div class="field">
                            <label>&nbsp;</label>
                            <button class="btn" type="submit" style="width:100%;">Пошук</button>
                        </div>
                    </div>
                </form>
            </div>
        </section>

        <section class="section">
            <div class="section-head">
                <div>
                    <h2>Результати пошуку</h2>
                    <p class="lead">Знайдено: {total_found} реальних лотів</p>
                </div>
                <div class="toolbar">
                    <span class="pill">Марка: {brand or 'не обрана'}</span>
                    <span class="pill">Модель: {model or 'будь-яка'}</span>
                    <span class="pill">Сторінка: {page}/{total_pages}</span>
                </div>
            </div>
            <div class="cars-grid">
                {results_html}
            </div>
            {pagination_html}
        </section>
    </main>
    """
    return render_page(html, "Пошук авто")

# --------------------------------------------------
# ДЕТАЛЬНА СТОРІНКА АВТО
# --------------------------------------------------

@app.route("/lot")
def lot_page():
    lot_url = unquote_plus(request.args.get("url", "")).strip()
    if not lot_url:
        return redirect(url_for("search"))

    try:
        car = object_from_dict(parse_ria_lot_detail(lot_url))
    except Exception:
        return render_page('<div class="empty"><h3>Не вдалося відкрити лот</h3><p>Можливо, сторінка аукціону тимчасово недоступна. Спробуйте ще раз пізніше.</p></div>', 'Лот')

    calc = calc_turnkey(car.lot_price or 0, car.engine or 2.0, car.year or 2020)
    turnkey = calc["total"]
    market_price = max(int(car.avg_price_ua or 0), int(turnkey + 1000))
    savings = market_price - turnkey
    savings_class = "good" if savings >= 0 else "bad"
    savings_text = f"${money(abs(savings))}"
    if savings < 0:
        savings_text = "-" + savings_text

    gallery_html = ''.join([f'<img class="thumb-image" src="{img}" alt="Фото лота">' for img in car.gallery[:8]])

    html = f"""
    <main>
        <section class="section">
            <div class="detail-grid">
                <div class="panel">
                    <img class="detail-image" src="{car.image_url or 'https://placehold.co/1200x800?text=No+Photo'}" alt="{car.brand} {car.model}">
                    <div style="display:grid; grid-template-columns:repeat(4,1fr); gap:10px; margin-top:14px;">
                        {gallery_html}
                    </div>
                </div>
                <div class="panel">
                    <h2 style="margin-top:0;">{car.brand} {car.model}</h2>
                    <p class="muted">{car.source} • {car.year} рік • {money(car.mileage)} км</p>

                    <div class="spec-grid">
                        <div class="spec-item"><span>VIN</span><b>{car.vin or 'Не вказано'}</b></div>
                        <div class="spec-item"><span>Лот</span><b>{car.lot_number or 'Не вказано'}</b></div>
                        <div class="spec-item"><span>Локація</span><b>{car.location or 'Не вказано'}</b></div>
                        <div class="spec-item"><span>Дата продажу</span><b>{car.sale_date or 'Не вказано'}</b></div>
                        <div class="spec-item"><span>Двигун</span><b>{car.engine} л</b></div>
                        <div class="spec-item"><span>Паливо</span><b>{car.fuel}</b></div>
                        <div class="spec-item"><span>КПП</span><b>{car.transmission}</b></div>
                        <div class="spec-item"><span>Привід</span><b>{car.drive}</b></div>
                        <div class="spec-item"><span>Основне пошкодження</span><b>{car.primary_damage}</b></div>
                        <div class="spec-item"><span>Додаткове пошкодження</span><b>{car.secondary_damage}</b></div>
                        <div class="spec-item"><span>Старт-код</span><b>{car.start_code}</b></div>
                        <div class="spec-item"><span>Статус</span><b>{car.sale_status}</b></div>
                    </div>

                    <div class="price-grid">
                        <div class="price-box">
                            <span>Ціна / оцінка лота</span>
                            <b>${money(car.lot_price or 0)}</b>
                        </div>
                        <div class="price-box">
                            <span>Орієнтовна ціна AUTO.RIA</span>
                            <b>${money(market_price)}</b>
                        </div>
                        <div class="price-box accent">
                            <span>Ціна під ключ</span>
                            <b>${money(turnkey)}</b>
                        </div>
                        <div class="price-box {savings_class}">
                            <span>Економія</span>
                            <b>{savings_text}</b>
                        </div>
                    </div>

                    <div class="calc-result">
                        <div class="calc-row"><span>Аукціонний збір</span><b>${money(calc['auction_fee'])}</b></div>
                        <div class="calc-row"><span>Доставка</span><b>${money(calc['delivery'])}</b></div>
                        <div class="calc-row"><span>Розмитнення</span><b>${money(calc['customs'])}</b></div>
                        <div class="calc-row"><span>Підсумок під ключ</span><b>${money(calc['total'])}</b></div>
                    </div>

                    <div style="display:flex; gap:10px; flex-wrap:wrap; margin-top:14px;">
                        <a class="btn" href="{car.lot_url}" target="_blank">Відкрити оголошення на AUTO.RIA</a>
                        <a class="btn btn-outline" href="/search?brand={quote_plus(car.brand)}&model={quote_plus(car.model)}">Повернутись до пошуку</a>
                    </div>
                </div>
            </div>
        </section>

        <section class="section">
            <div class="panel">
                <h2 style="margin-top:0;">Опис автомобіля</h2>
                <p class="lead" style="margin-top:0;">{car.description}</p>
            </div>
        </section>
    </main>
    """
    return render_page(html, f"{car.brand} {car.model}")

@app.route("/car/<int:car_id>")
def car_page(car_id):
    car = Car.query.get_or_404(car_id)
    calc = calc_turnkey(car.lot_price, car.engine, car.year)
    turnkey = calc["total"]
    savings = car.avg_price_ua - turnkey
    savings_class = "good" if savings >= 0 else "bad"
    savings_text = f"${money(abs(savings))}"
    if savings < 0:
        savings_text = "-" + savings_text

    html = f"""
    <main><section class="section"><div class="detail-grid"><div class="panel"><img class="detail-image" src="{car.image_url or 'https://placehold.co/1200x800?text=No+Photo'}" alt="{car.brand} {car.model}"></div><div class="panel"><h2 style="margin-top:0;">{car.brand} {car.model}</h2><p class="muted">{car.source} • {car.year} рік • {car.mileage} км</p><div class="spec-grid"><div class="spec-item"><span>Двигун</span><b>{car.engine} л</b></div><div class="spec-item"><span>Паливо</span><b>{car.fuel}</b></div><div class="spec-item"><span>КПП</span><b>{car.transmission}</b></div><div class="spec-item"><span>Привід</span><b>{car.drive}</b></div></div><div class="price-grid"><div class="price-box"><span>Ціна в США</span><b>${money(car.lot_price)}</b></div><div class="price-box"><span>Середня ціна в Україні</span><b>${money(car.avg_price_ua)}</b></div><div class="price-box accent"><span>Ціна під ключ</span><b>${money(turnkey)}</b></div><div class="price-box {savings_class}"><span>Економія</span><b>{savings_text}</b></div></div></div></div></section></main>
    """
    return render_page(html, f"{car.brand} {car.model}")

# --------------------------------------------------
# КАЛЬКУЛЯТОР
# --------------------------------------------------

@app.route("/calculator", methods=["GET", "POST"])
def calculator():
    result = ""

    selected_brand = ""
    selected_model = ""
    price = ""
    engine = ""
    year = ""

    if request.method == "POST":
        selected_brand = request.form.get("brand", "")
        selected_model = request.form.get("model", "")
        price = request.form.get("price", "")
        engine = request.form.get("engine", "")
        year = request.form.get("year", "")

        try:
            calc = calc_turnkey(float(price), float(engine), int(year))
            result = f"""
            <div class="calc-result">
                <div class="calc-row"><span>Ціна авто в США</span><b>${money(float(price))}</b></div>
                <div class="calc-row"><span>Аукціонний збір</span><b>${money(calc["auction_fee"])}</b></div>
                <div class="calc-row"><span>Доставка</span><b>${money(calc["delivery"])}</b></div>
                <div class="calc-row"><span>Розмитнення</span><b>${money(calc["customs"])}</b></div>
                <div class="calc-row"><span>Загальна вартість під ключ</span><b>${money(calc["total"])}</b></div>
            </div>
            """
        except ValueError:
            result = """
            <div class="calc-result">
                <div class="calc-row"><span>Помилка</span><b>Перевірте правильність введених даних</b></div>
            </div>
            """

    brand_options = "".join([
        f"<option value='{b}' {'selected' if b == selected_brand else ''}>{b}</option>"
        for b in BRANDS_MODELS.keys()
    ])

    html = f"""
    <main>
        <section class="section">
            <div class="section-head">
                <div>
                    <h2>Калькулятор вартості під ключ</h2>
                    <p class="lead">Орієнтовний розрахунок витрат на купівлю, доставку та розмитнення авто зі США.</p>
                </div>
            </div>

            <div class="panel">
                <form method="post">
                    <div class="calculator-grid">
                        <div class="field">
                            <label>Марка</label>
                            <select name="brand" id="brand_calc" data-current-model="{selected_model}">
                                <option value="">Оберіть марку</option>
                                {brand_options}
                            </select>
                        </div>
                        <div class="field">
                            <label>Модель</label>
                            <select name="model" id="model_calc">
                                <option value="">Оберіть модель</option>
                            </select>
                        </div>
                        <div class="field">
                            <label>Ціна авто в США</label>
                            <input type="number" step="1" name="price" value="{price}" placeholder="15000">
                        </div>
                        <div class="field">
                            <label>Об'єм двигуна</label>
                            <input type="number" step="0.1" name="engine" value="{engine}" placeholder="2.0">
                        </div>
                        <div class="field">
                            <label>Рік авто</label>
                            <select name="year"><option value="">Оберіть рік</option>{"".join([f"<option value='{y}' {'selected' if str(y)==str(year) else ''}>{y}</option>" for y in YEARS if y])}</select>
                        </div>
                        <div class="field">
                            <label>&nbsp;</label>
                            <button class="btn" style="width:100%;" type="submit">Розрахувати</button>
                        </div>
                    </div>
                </form>
                {result}
            </div>
        </section>
    </main>
    """
    return render_page(html, "Калькулятор")

# --------------------------------------------------
# ЕТАПИ РОБОТИ
# --------------------------------------------------

@app.route("/how-it-works")
def how_it_works():
    html = """
    <main>
        <section class="section">
            <div class="section-head">
                <div>
                    <h2>Як працює пригін авто зі США</h2>
                    <p class="lead">Основні етапи придбання автомобіля на американському аукціоні.</p>
                </div>
            </div>

            <div class="steps-grid">
                <div class="step-card">
                    <div class="step-number">1</div>
                    <h3>Пошук авто</h3>
                    <p>Клієнт обирає марку, модель, бюджет і бажані характеристики автомобіля.</p>
                </div>
                <div class="step-card">
                    <div class="step-number">2</div>
                    <h3>Аналіз лота</h3>
                    <p>Перевіряється історія авто, документи, фото пошкоджень, стан і пробіг.</p>
                </div>
                <div class="step-card">
                    <div class="step-number">3</div>
                    <h3>Участь в аукціоні</h3>
                    <p>Проводиться викуп автомобіля на Copart, IAAI або іншому аукціоні.</p>
                </div>
                <div class="step-card">
                    <div class="step-number">4</div>
                    <h3>Логістика</h3>
                    <p>Авто доставляється в порт, завантажується в контейнер і відправляється до України.</p>
                </div>
                <div class="step-card">
                    <div class="step-number">5</div>
                    <h3>Розмитнення</h3>
                    <p>Розраховуються платежі, оформлюються документи та виконується митне очищення.</p>
                </div>
                <div class="step-card">
                    <div class="step-number">6</div>
                    <h3>Ремонт і сертифікація</h3>
                    <p>За потреби авто відновлюється, проходить сертифікацію та підготовку до реєстрації.</p>
                </div>
                <div class="step-card">
                    <div class="step-number">7</div>
                    <h3>Постановка на облік</h3>
                    <p>Автомобіль реєструється в Україні та передається власнику.</p>
                </div>
                <div class="step-card">
                    <div class="step-number">8</div>
                    <h3>Експлуатація</h3>
                    <p>Клієнт отримує готовий автомобіль із вигідною ціною та відомою історією.</p>
                </div>
            </div>
        </section>
    </main>
    """
    return render_page(html, "Етапи пригону")

# --------------------------------------------------
# КОНТАКТИ
# --------------------------------------------------

@app.route("/contacts")
def contacts():
    html = """
    <main>
        <section class="section">
            <div class="two-grid">
                <div class="panel">
                    <h2 style="margin-top:0;">Контакти</h2>
                    <p class="lead">Зв'яжіться з нами для підбору авто та консультації щодо вартості пригону.</p>
                    <ul class="list-clean">
                        <li>Телефон: +38 (099) 123-45-67</li>
                        <li>Email: info@autousa.local</li>
                        <li>Telegram: @autousa_manager</li>
                        <li>Instagram: @auto_usa_project</li>
                        <li>Адреса: м. Київ, вул. Прикладна, 10</li>
                    </ul>
                </div>
                <div class="panel">
                    <h2 style="margin-top:0;">Що входить у послугу</h2>
                    <ul class="list-clean">
                        <li>Пошук лотів на Copart, IAAI та Manheim</li>
                        <li>Перевірка історії автомобіля</li>
                        <li>Розрахунок бюджету під ключ</li>
                        <li>Організація доставки в Україну</li>
                        <li>Допомога з розмитненням і оформленням</li>
                    </ul>
                </div>
            </div>
        </section>
    </main>
    """
    return render_page(html, "Контакти")

# --------------------------------------------------
# СБРОС БАЗЫ ПРИ ИЗМЕНЕНИИ СТРУКТУРЫ
# --------------------------------------------------

@app.route("/reset-db")
def reset_db():
    db.drop_all()
    db.create_all()
    seed_data()
    return redirect(url_for("home"))

# --------------------------------------------------
# ЗАПУСК
# --------------------------------------------------

if __name__ == "__main__":
    with app.app_context():
        db.create_all()
        seed_data()
    app.run(debug=True)
