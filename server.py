"""FastAPI + MCP server for Twiggy Genie."""
import os
import time
import uuid
from contextlib import asynccontextmanager
from typing import Literal

import jwt
from dotenv import load_dotenv
from fastapi import FastAPI
from pydantic import BaseModel, Field, field_validator
from mcp.server.fastmcp import FastMCP, Context
from sqlalchemy.orm import Session

import commerce as c

load_dotenv()

SECRET = os.getenv("JWT_SECRET", "")
if len(SECRET) < 32:
    raise RuntimeError("Set JWT_SECRET to a random value of at least 32 characters in .env")

TOKEN_TTL_SECONDS = max(300, min(86400, int(os.getenv("TOKEN_TTL_SECONDS", "3600"))))
mcp = FastMCP("twiggy-genie", stateless_http=True, host="0.0.0.0")

class MenuItem(BaseModel):
    id: str
    name: str
    price: float
    spice: int
    rating: float
    eta_min: int
    allergens: list[str]

class Found(BaseModel):
    id: str
    name: str
    cuisine: str
    rating: float
    eta_min: int
    dishes: list[MenuItem]

class Line(BaseModel):
    dish_id: str
    name: str
    quantity: int
    unit_price: float

class Cart(BaseModel):
    restaurant: str | None
    items: list[Line]
    subtotal: float
    delivery_fee: float
    tax: float
    total: float
    eta_min: int | None
    over_budget: bool
    high_value: bool

class Preview(Cart):
    confirmation_id: str

class OrderResult(BaseModel):
    order_id: str
    status: str
    total: float

def run(ctx: Context, function, *args):
    request = getattr(getattr(ctx, "request_context", None), "request", None)
    headers = getattr(request, "headers", {}) or {}
    authorization = headers.get("authorization", "")
    scheme, _, token = authorization.partition(" ")
    if scheme.casefold() != "bearer" or not token:
        raise ValueError("Unauthorized")
    try:
        claims = jwt.decode(
            token,
            SECRET,
            algorithms=["HS256"],
            options={"require": ["exp", "sub"]},
        )
        user_id = claims["sub"]
    except (jwt.PyJWTError, KeyError, TypeError):
        raise ValueError("Unauthorized") from None

    with Session(c.engine) as session:
        user = session.get(c.User, user_id)
        if user is None:
            raise ValueError("Unauthorized")
        return function(session, user, *args)

@mcp.tool()
def search_restaurants(
    ctx: Context,
    cuisine: str | None = None,
    max_price: float | None = None,
    min_rating: float = 0,
    max_eta: int | None = None,
    query: str | None = None,
    min_spice: int = 0,
) -> list[Found]:
    """Search open restaurants in the user's city; max_price is a per-dish limit."""
    return run(ctx, c.search, cuisine, max_price, min_rating, max_eta, query, min_spice)

@mcp.tool()
def get_menu(ctx: Context, restaurant_id: str) -> list[MenuItem]:
    """Return menu dishes compatible with the user's diet and allergens."""
    return run(ctx, c.menu, restaurant_id)

@mcp.tool()
def add_to_cart(ctx: Context, dish_id: str, quantity: int = 1) -> Cart:
    """Set an item's absolute quantity from 0 to 20; zero removes it."""
    return run(ctx, c.set_item, dish_id, quantity)

@mcp.tool()
def view_cart(ctx: Context) -> Cart:
    """Return the current cart and calculated total."""
    return run(ctx, c.view)

@mcp.tool()
def preview_order(ctx: Context) -> Preview:
    """Create a short-lived order preview; user confirmation is still required."""
    return run(ctx, c.preview)

@mcp.tool()
def place_order(ctx: Context, confirmation_id: str, accept_over_limit: bool = False) -> OrderResult:
    """Place only the exact unexpired preview after explicit user confirmation."""
    return run(ctx, c.place, confirmation_id, accept_over_limit)

@mcp.tool()
def track_order(ctx: Context, order_id: str) -> OrderResult:
    """Track an order belonging to the authenticated user."""
    return run(ctx, lambda session, user: c.status(c.own_order(session, user, order_id)))

@mcp.tool()
def cancel_order(ctx: Context, order_id: str) -> OrderResult:
    """Cancel the authenticated user's order before preparation begins."""
    return run(ctx, c.cancel, order_id)

class Profile(BaseModel):
    diet: Literal["veg", "jain", "eggetarian", "nonveg"]
    allergens: list[str] = Field(default_factory=list, max_length=30)
    city: str = Field(min_length=2, max_length=80)
    budget: float = Field(gt=0, le=100000)

    @field_validator("city")
    @classmethod
    def clean_city(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("city cannot be blank")
        return value

    @field_validator("allergens")
    @classmethod
    def clean_allergens(cls, values):
        cleaned = [value.strip().casefold() for value in values if value and value.strip()]
        return list(dict.fromkeys(cleaned))

mcp_app = mcp.streamable_http_app()

@asynccontextmanager
async def lifespan(_):
    async with mcp.session_manager.run():
        yield

app = FastAPI(title="Twiggy Genie API", lifespan=lifespan)

@app.post("/api/eval/token")
def eval_token(profile: Profile):
    """Create a short-lived evaluation/session identity.

    For production deployment, protect this endpoint with real user authentication
    or disable it; it is intentionally a local evaluation bootstrap endpoint.
    """
    user_id = uuid.uuid4().hex
    with Session(c.engine) as session:
        session.add(c.User(id=user_id, **profile.model_dump(), cart={}))
        session.commit()
    token = jwt.encode(
        {"sub": user_id, "iat": int(time.time()), "exp": int(time.time()) + TOKEN_TTL_SECONDS},
        SECRET,
        algorithm="HS256",
    )
    return {"token": token, "expires_in": TOKEN_TTL_SECONDS}

app.mount("/", mcp_app)
