import os, unittest
os.environ["DATABASE_URL"] = "sqlite://"
from sqlalchemy.orm import Session
import commerce as c

class Guards(unittest.TestCase):
    def test_flow(self):
        with Session(c.engine) as s:
            u = c.User(id="u", diet="veg", allergens=["peanuts"], city="X", budget=500)
            s.add_all([u, c.Restaurant(id="r", name="R", city="X", cuisine="c", rating=4, is_open=True, lat=1, lng=1)])
            for i, veg, al in (("ok", True, []), ("nut", True, ["Peanut"]), ("meat", False, [])):
                s.add(c.Dish(id=i, restaurant_id="r", name=i, price=100, veg_type="veg" if veg else "nonveg", jain_friendly=False, spice_level=1, prep_minutes=10, rating=4, allergens=al))
            s.commit()
            for bad in ("nut", "meat"):
                with self.assertRaises(ValueError): c.set_item(s, u, bad, 1)
            c.set_item(s, u, "ok", 1); old = c.preview(s, u)["confirmation_id"]
            c.set_item(s, u, "ok", 2)
            with self.assertRaises(ValueError): c.place(s, u, old)
            new = c.preview(s, u)["confirmation_id"]
            self.assertEqual(c.place(s, u, new)["status"], "PLACED")
            with self.assertRaises(ValueError): c.place(s, u, new)
if __name__ == "__main__":
    unittest.main()
