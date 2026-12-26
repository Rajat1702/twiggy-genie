"""Commerce rules. Safety and order-integrity checks live here, never only in a prompt."""
import hashlib
import json
import math
import os
import time
import uuid

from dotenv import load_dotenv
load_dotenv()

from sqlalchemy import JSON, create_engine, update
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, Session


database_url = os.getenv("DATABASE_URL", "sqlite:///twiggy.db")

# Render may provide the URL with the postgres:// prefix.
# Normalize Render PostgreSQL URLs for psycopg2.
if database_url.startswith("postgres://"):
    database_url = database_url.replace(
        "postgres://", "postgresql+psycopg2://", 1
    )
elif database_url.startswith("postgresql://"):
    database_url = database_url.replace(
        "postgresql://", "postgresql+psycopg2://", 1
    )

engine = create_engine(
    database_url,
    connect_args=(
        {"check_same_thread": False}
        if database_url.startswith("sqlite")
        else {}
    )
)


class Base(DeclarativeBase):
    pass

class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(primary_key=True)
    diet: Mapped[str]
    allergens: Mapped[list] = mapped_column(JSON)
    city: Mapped[str]
    budget: Mapped[float]
    cart: Mapped[dict] = mapped_column(JSON, default=dict)

class Restaurant(Base):
    __tablename__ = "restaurants"
    id: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]
    city: Mapped[str]
    cuisine: Mapped[str]
    rating: Mapped[float]
    is_open: Mapped[bool]
    lat: Mapped[float]
    lng: Mapped[float]

class Dish(Base):
    __tablename__ = "dishes"
    id: Mapped[str] = mapped_column(primary_key=True)
    restaurant_id: Mapped[str]
    name: Mapped[str]
    price: Mapped[float]
    veg_type: Mapped[str]
    jain_friendly: Mapped[bool]
    spice_level: Mapped[int]
    prep_minutes: Mapped[int]
    rating: Mapped[float]
    allergens: Mapped[list] = mapped_column(JSON)

class Confirmation(Base):
    __tablename__ = "confirmations"
    id: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[str]
    digest: Mapped[str]
    expires: Mapped[float]
    used: Mapped[bool] = mapped_column(default=False)

class Order(Base):
    __tablename__ = "orders"
    id: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[str]
    snapshot: Mapped[dict] = mapped_column(JSON)
    created: Mapped[float]
    cancelled: Mapped[bool] = mapped_column(default=False)

Base.metadata.create_all(engine)

SYN = {
    "peanuts": "peanut", "groundnut": "peanut", "groundnuts": "peanut",
    "ground nut": "peanut", "peanut oil": "peanut",
    "milk": "dairy", "butter": "dairy", "cheese": "dairy",
    "eggs": "egg", "wheat": "gluten", "wheat flour": "gluten",
    "soya": "soy", "tree nut": "tree_nut", "tree nuts": "tree_nut",
    "treenut": "tree_nut", "nut": "tree_nut", "nuts": "tree_nut",
}

def norm(items):
    """Normalize allergen labels; accept a list, one string, or None."""
    if items is None:
        return set()
    if isinstance(items, str):
        items = [items]
    return {
        SYN.get(str(value).strip().casefold(), str(value).strip().casefold())
        for value in items
        if value is not None and str(value).strip()
    }

def unsafe(user, dish):
    """Return a reason when a dish violates the user's diet or allergen profile."""
    mine = norm(user.allergens)
    theirs = norm(dish.allergens)
    if (dish.veg_type or "").casefold() == "egg":
        theirs.add("egg")
    # Conservative interpretation: a broad tree-nut allergy also excludes peanuts.
    if "tree_nut" in mine:
        mine.add("peanut")
    overlap = mine & theirs
    if overlap:
        return f"contains allergen: {', '.join(sorted(overlap))}"

    diet = (user.diet or "").casefold()
    kind = (dish.veg_type or "").casefold()
    is_veg = kind == "veg"
    allowed = {
        "veg": is_veg,
        "jain": is_veg and bool(dish.jain_friendly),
        "eggetarian": is_veg or kind == "egg",
        "nonveg": kind in {"veg", "egg", "nonveg"},
    }
    if diet not in allowed:
        return f"unknown diet preference: {diet or 'not specified'}"
    return None if allowed[diet] else f"not compatible with {diet} diet"

def _city_restaurants(s, city):
    return s.query(Restaurant).filter(Restaurant.city.ilike((city or "").strip())).all()

def eta(s, user, restaurant, prep):
    """Estimate preparation plus a simple distance component from the dataset city centroid."""
    city_rows = _city_restaurants(s, user.city)
    if not city_rows:
        return int(prep)
    lat = sum(row.lat for row in city_rows) / len(city_rows)
    lng = sum(row.lng for row in city_rows) / len(city_rows)
    km = 111 * math.hypot(
        restaurant.lat - lat,
        (restaurant.lng - lng) * math.cos(math.radians(lat)),
    )
    return int(prep) + math.ceil(km * 2)

def item(s, user, restaurant, dish):
    return {
        "id": dish.id, "name": dish.name, "price": dish.price,
        "spice": dish.spice_level, "rating": dish.rating,
        "eta_min": eta(s, user, restaurant, dish.prep_minutes),
        "allergens": dish.allergens or [],
    }

def search(s, user, cuisine=None, max_price=None,
           min_rating=0, max_eta=None, query=None, min_spice=0):
    """Search restaurants or dishes while enforcing user safety filters."""

    if max_price is not None and float(max_price) < 0:
        raise ValueError("max_price must be non-negative")

    if not 0 <= int(min_spice) <= 5:
        raise ValueError("min_spice must be between 0 and 5")

    if max_eta is not None and int(max_eta) < 0:
        raise ValueError("max_eta must be non-negative")

    cuisine_term = (cuisine or "").strip().casefold()
    query_term = (query or "").strip().casefold()

    results = []

    restaurants = (
        s.query(Restaurant)
        .filter(Restaurant.city.ilike((user.city or "").strip()))
        .filter(Restaurant.is_open.is_(True))
        .filter(Restaurant.rating >= float(min_rating))
        .all()
    )

    for restaurant in restaurants:

        if cuisine_term and cuisine_term not in restaurant.cuisine.casefold():
            continue

        # Check whether the query matches the restaurant name.
        restaurant_match = (
            bool(query_term)
            and query_term in restaurant.name.casefold()
        )

        dishes = []

        for dish in s.query(Dish).filter_by(
            restaurant_id=restaurant.id
        ).all():

            if unsafe(user, dish):
                continue

            if dish.spice_level < int(min_spice):
                continue

            if max_price is not None and dish.price > float(max_price):
                continue

            # If searching by restaurant name, show its safe dishes.
            # Otherwise, match the query against dish names.
            if (
                query_term
                and not restaurant_match
                and query_term not in dish.name.casefold()
            ):
                continue

            found = item(s, user, restaurant, dish)

            if max_eta is None or found["eta_min"] <= int(max_eta):
                dishes.append(found)

        dishes.sort(
            key=lambda row: (
                -row["rating"],
                row["price"],
                row["name"]
            )
        )

        if dishes:
            results.append({
                "id": restaurant.id,
                "name": restaurant.name,
                "cuisine": restaurant.cuisine,
                "rating": restaurant.rating,
                "eta_min": min(
                    row["eta_min"] for row in dishes
                ),
                "dishes": dishes[:3],
            })

    return sorted(
        results,
        key=lambda row: (
            -row["rating"],
            row["eta_min"],
            row["name"]
        )
    )[:6]

def menu(s, user, restaurant_id):
    restaurant = s.get(Restaurant, restaurant_id)
    if not restaurant or restaurant.city.casefold() != user.city.casefold():
        raise ValueError("Restaurant not found")
    if not restaurant.is_open:
        raise ValueError("Restaurant is closed")
    dishes = [
        item(s, user, restaurant, dish)
        for dish in s.query(Dish).filter_by(restaurant_id=restaurant.id).all()
        if not unsafe(user, dish)
    ]
    return sorted(dishes, key=lambda row: (-row["rating"], row["price"], row["name"]))

def view(s, user):
    lines, subtotal, prep, restaurant = [], 0.0, 0, None
    for dish_id, quantity in (user.cart or {}).items():
        dish = s.get(Dish, dish_id)
        if dish is None:
            raise ValueError(f"Cart contains unavailable dish {dish_id}; remove it (quantity 0)")
        current_restaurant = s.get(Restaurant, dish.restaurant_id)
        if current_restaurant is None or current_restaurant.city.casefold() != user.city.casefold():
            raise ValueError("A cart restaurant is unavailable; remove its items")
        if restaurant is not None and current_restaurant.id != restaurant.id:
            raise ValueError("Cart contains items from multiple restaurants; remove items and retry")
        if isinstance(quantity, bool) or not isinstance(quantity, int) or not 1 <= quantity <= 20:
            raise ValueError(f"Cart has invalid quantity for {dish.name}; update the quantity")
        if reason := unsafe(user, dish):
            raise ValueError(f"{dish.name} {reason}; remove it (quantity 0)")
        restaurant = current_restaurant
        lines.append({
            "dish_id": dish.id, "name": dish.name,
            "quantity": quantity, "unit_price": dish.price,
        })
        subtotal += float(dish.price) * quantity
        prep = max(prep, int(dish.prep_minutes))

    delivery_fee = float(os.getenv("DELIVERY_FEE", "0")) if lines else 0.0
    tax_rate = float(os.getenv("TAX_RATE", "0"))
    if delivery_fee < 0 or tax_rate < 0:
        raise ValueError("DELIVERY_FEE and TAX_RATE must be non-negative")
    tax = round(subtotal * tax_rate, 2) if lines else 0.0
    total = round(subtotal + delivery_fee + tax, 2)
    return {
        "restaurant": restaurant.name if restaurant else None,
        "items": lines, "subtotal": round(subtotal, 2),
        "delivery_fee": round(delivery_fee, 2), "tax": tax, "total": total,
        "eta_min": eta(s, user, restaurant, prep) if restaurant else None,
        "over_budget": total > float(user.budget), "high_value": total > 2000,
    }

def set_item(s, user, dish_id, quantity):
    """Set an absolute quantity (0 removes); retries are idempotent."""
    if isinstance(quantity, bool) or not isinstance(quantity, int) or not 0 <= quantity <= 20:
        raise ValueError("Quantity must be an integer from 0 to 20")
    cart = dict(user.cart or {})
    if quantity == 0:
        cart.pop(dish_id, None)
    else:
        dish = s.get(Dish, dish_id)
        restaurant = s.get(Restaurant, dish.restaurant_id) if dish else None
        if not restaurant or restaurant.city.casefold() != user.city.casefold():
            raise ValueError("Dish not found")
        if not restaurant.is_open:
            raise ValueError("Restaurant is closed")
        if reason := unsafe(user, dish):
            raise ValueError(f"Rejected: {reason}")
        for existing_id in cart:
            existing = s.get(Dish, existing_id)
            if existing is None:
                raise ValueError("Cart contains an unavailable dish; remove it first")
            if existing.restaurant_id != restaurant.id:
                raise ValueError("Cart has another restaurant; remove those items first")
        cart[dish_id] = quantity
    user.cart = cart
    s.commit()
    return view(s, user)

def digest(snapshot):
    return hashlib.sha256(
        json.dumps(snapshot, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ).hexdigest()

def checkout_snapshot(s, user):
    cart = view(s, user)
    if not cart["items"]:
        raise ValueError("Cart is empty")
    restaurant = s.get(Restaurant, s.get(Dish, cart["items"][0]["dish_id"]).restaurant_id)
    if restaurant is None or not restaurant.is_open:
        raise ValueError("Restaurant is unavailable or closed")
    if any(s.get(Dish, line["dish_id"]).restaurant_id != restaurant.id for line in cart["items"]):
        raise ValueError("All cart items must belong to one restaurant")
    return cart

def preview(s, user):
    cart = checkout_snapshot(s, user)
    confirmation = Confirmation(
        id=uuid.uuid4().hex, user_id=user.id,
        digest=digest(cart), expires=time.time() + 300,
    )
    s.add(confirmation)
    s.commit()
    return {"confirmation_id": confirmation.id, **cart}

def place(s, user, confirmation_id, accept_over_limit=False):
    confirmation = s.get(Confirmation, confirmation_id)
    if (
        not confirmation or confirmation.user_id != user.id
        or confirmation.used or confirmation.expires < time.time()
    ):
        raise ValueError("Invalid or expired confirmation; preview again")
    cart = checkout_snapshot(s, user)
    if digest(cart) != confirmation.digest:
        raise ValueError("Cart changed; preview again")
    if (cart["over_budget"] or cart["high_value"]) and not accept_over_limit:
        raise ValueError("Order exceeds budget or ₹2000; obtain explicit additional confirmation")
    # Atomic claim prevents the same preview being used twice.
    claimed = s.execute(
        update(Confirmation)
        .where(Confirmation.id == confirmation.id, Confirmation.used.is_(False))
        .values(used=True)
    )
    if claimed.rowcount != 1:
        s.rollback()
        raise ValueError("Confirmation already used")
    order = Order(
        id=uuid.uuid4().hex, user_id=user.id,
        snapshot=cart, created=time.time(),
    )
    s.add(order)
    user.cart = {}
    s.commit()
    return status(order)

def status(order):
    steps = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
    stage = "CANCELLED" if order.cancelled else steps[min(int((time.time() - order.created) // 30), 4)]
    return {"order_id": order.id, "status": stage, "total": order.snapshot["total"]}

def own_order(s, user, order_id):
    order = s.get(Order, order_id)
    if not order or order.user_id != user.id:
        raise ValueError("Order not found")
    return order

def cancel(s, user, order_id):
    order = own_order(s, user, order_id)
    if status(order)["status"] not in ("PLACED", "ACCEPTED"):
        raise ValueError("Too late to cancel")
    order.cancelled = True
    s.commit()
    return status(order)
