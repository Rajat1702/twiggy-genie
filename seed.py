"""Validate and seed restaurants.json and dishes.json into the local database.

Run from the project root: python seed.py
The JSON description field is intentionally not imported into the trusted DB schema.
"""
import json
from pathlib import Path

from sqlalchemy.orm import Session

import commerce as c

DATA_DIR = Path(__file__).resolve().parent / "data"
REQUIRED_RESTAURANT = {
    "id", "name", "city", "cuisine", "rating", "is_open", "lat", "lng"
}
REQUIRED_DISH = {
    "id", "restaurant_id", "name", "price", "veg_type", "jain_friendly",
    "spice_level", "prep_minutes", "rating", "allergens",
}

def load_json(filename):
    path = DATA_DIR / filename
    if not path.is_file():
        raise FileNotFoundError(f"Missing dataset: {path}")
    with path.open("r", encoding="utf-8") as file:
        data = json.load(file)
    if not isinstance(data, list):
        raise ValueError(f"{filename} must contain a JSON array")
    return data

def validate(restaurants, dishes):
    restaurant_ids = set()
    for index, row in enumerate(restaurants):
        missing = REQUIRED_RESTAURANT - row.keys()
        if missing:
            raise ValueError(f"restaurants.json row {index}: missing {sorted(missing)}")
        if not row["id"] or row["id"] in restaurant_ids:
            raise ValueError(f"restaurants.json row {index}: empty or duplicate id")
        restaurant_ids.add(row["id"])
        if not row["city"] or not row["name"]:
            raise ValueError(f"restaurants.json row {index}: name/city cannot be empty")
        if not 0 <= float(row["rating"]) <= 5:
            raise ValueError(f"restaurants.json row {index}: rating must be 0-5")
        if not isinstance(row["is_open"], bool):
            raise ValueError(f"restaurants.json row {index}: is_open must be boolean")

    dish_ids = set()
    for index, row in enumerate(dishes):
        missing = REQUIRED_DISH - row.keys()
        if missing:
            raise ValueError(f"dishes.json row {index}: missing {sorted(missing)}")
        if not row["id"] or row["id"] in dish_ids:
            raise ValueError(f"dishes.json row {index}: empty or duplicate id")
        dish_ids.add(row["id"])
        if row["restaurant_id"] not in restaurant_ids:
            raise ValueError(f"dishes.json row {index}: unknown restaurant_id")
        if row["veg_type"] not in {"veg", "egg", "nonveg"}:
            raise ValueError(f"dishes.json row {index}: invalid veg_type")
        if float(row["price"]) < 0:
            raise ValueError(f"dishes.json row {index}: price cannot be negative")
        if not 0 <= int(row["spice_level"]) <= 5:
            raise ValueError(f"dishes.json row {index}: spice_level must be 0-5")
        if not 0 <= float(row["rating"]) <= 5:
            raise ValueError(f"dishes.json row {index}: rating must be 0-5")
        if not isinstance(row["allergens"], list):
            raise ValueError(f"dishes.json row {index}: allergens must be a list")

def main():
    restaurants = load_json("restaurants.json")
    dishes = load_json("dishes.json")
    validate(restaurants, dishes)

    with Session(c.engine) as session:
        try:
            for model, rows in ((c.Restaurant, restaurants), (c.Dish, dishes)):
                for row in rows:
                    # Use only columns in the ORM model; untrusted descriptions are excluded.
                    values = {column.name: row[column.name] for column in model.__table__.columns}
                    session.merge(model(**values))
            session.commit()
        except Exception:
            session.rollback()
            raise

    print(f"Validated and seeded {len(restaurants)} restaurants and {len(dishes)} dishes.")

if __name__ == "__main__":
    main()
