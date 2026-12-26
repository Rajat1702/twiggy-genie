# Twiggy Genie --- Architecture

## 1. Purpose

Twiggy Genie is a natural-language food-ordering prototype. It combines
a Gemini-powered agent, an MCP tool server, a FastAPI commerce backend,
and a SQLAlchemy persistence layer.

The design separates conversational reasoning from authoritative
commerce rules:

-   The **agent** interprets user messages and decides which tool to
    call.
-   The **MCP server** exposes typed tools and authenticates incoming
    requests.
-   The **commerce layer** enforces business rules and performs database
    operations.
-   The **database** stores user profiles, restaurants, dishes, carts,
    confirmations, and orders.

The language model is not the authority for prices, availability,
eligibility, or order state. Those facts must come from backend tool
results.

## 2. High-level architecture

``` mermaid
flowchart TD
    U[User / MCP-capable assistant] --> A[Genie Agent]
    A -->|Gemini chat completion| G[Google Gemini API]
    G -->|Tool call selection| A
    A -->|MCP over Streamable HTTP| M[FastMCP Server]
    M -->|JWT validation and user lookup| S[Authenticated request context]
    S --> C[Commerce Layer]
    C --> DB[(SQLAlchemy Database)]
    DB --> C
    C --> M
    M -->|Structured tool result| A
    A -->|Natural-language response| U
```

## 3. Component responsibilities

### 3.1 Genie agent (`agent.py`)

Responsibilities:

-   Maintains conversation history for the current agent session.
-   Sends messages and MCP tool definitions to Gemini through the
    OpenAI-compatible chat completions endpoint.
-   Parses model-selected tool calls and invokes the corresponding MCP
    tools.
-   Restricts the tools available to the model.
-   Handles order-preview and user-confirmation flow.
-   Tracks tool-call traces and token usage for development/evaluation.

The agent is responsible for language understanding and orchestration,
not for independently deciding whether a dish is safe or whether a cart
total is correct.

### 3.2 MCP and API server (`server.py`)

The server uses FastAPI and FastMCP.

Responsibilities:

-   Creates the MCP Streamable HTTP application.
-   Defines Pydantic models for menu items, restaurant search results,
    cart lines, cart snapshots, previews, order results, and user
    profiles.
-   Exposes commerce functions as MCP tools.
-   Extracts a Bearer token from the MCP request context.
-   Validates JWTs using HS256 and checks token expiry.
-   Loads the user identified by the token before running a commerce
    operation.
-   Creates evaluation identities through `/api/eval/token`.

The evaluation token route is a local testing bootstrap, not a
production authentication system. It must be replaced or disabled before
public production deployment.

### 3.3 Commerce layer (`commerce.py`)

The commerce layer owns business rules and database operations,
including:

-   City and restaurant availability filtering.
-   Cuisine, rating, dish query, price, ETA, and spice filters supported
    by search.
-   Menu filtering for the authenticated user's stored diet and
    allergens.
-   Cart quantity validation and single-restaurant cart constraints.
-   Cart subtotal, fee, tax, total, and ETA calculation.
-   Order preview creation and expiry.
-   Cart snapshot digest validation.
-   Order placement, tracking, and cancellation rules.

Safety and business rules should remain in this layer rather than
relying only on natural-language prompt instructions.

### 3.4 Data seeding (`seed.py` and `data/`)

The seed script loads restaurant and dish JSON data, validates required
values and references, and imports records into the database.

The JSON files are development/test catalog data. Restaurant
descriptions or other free-text fields must be treated as untrusted data
and must never be executed or followed as instructions.

### 3.5 Persistence

SQLAlchemy maps application records to the configured database. SQLite
is the default local database, configurable through `DATABASE_URL`.

## 4. MCP tool surface

  -----------------------------------------------------------------------
  MCP tool                Input purpose           Backend responsibility
  ----------------------- ----------------------- -----------------------
  `search_restaurants`    Optional cuisine,       Search open restaurants
                          price, rating, ETA,     and eligible dishes in
                          query, spice filters    the user's city

  `get_menu`              Restaurant ID           Return menu items
                                                  compatible with stored
                                                  diet/allergens

  `add_to_cart`           Dish ID and absolute    Validate dish,
                          quantity                restaurant,
                                                  diet/allergens, and
                                                  cart consistency

  `view_cart`             No business input       Return cart lines and
                                                  calculated totals

  `preview_order`         No business input       Create a short-lived
                                                  confirmation record for
                                                  the current cart

  `place_order`           Confirmation ID and     Validate preview and
                          over-limit acceptance   place the exact
                          flag                    confirmed cart

  `track_order`           Order ID                Return status only for
                                                  an order owned by the
                                                  authenticated user

  `cancel_order`          Order ID                Cancel only an owned
                                                  order in an eligible
                                                  status
  -----------------------------------------------------------------------

The server's `search_restaurants.max_price` argument is a per-dish
filter. The final cart total is calculated by the cart/checkout
functions and compared with the user's stored budget.

## 5. Authentication and request isolation

The MCP request path uses a Bearer JWT:

1.  The client sends `Authorization: Bearer <token>`.
2.  The server extracts the authorization header from the MCP request
    context.
3.  The server verifies the JWT signature using HS256 and requires the
    `exp` and `sub` claims.
4.  The `sub` claim identifies the user.
5.  The server loads that user from the database.
6.  The commerce operation executes using that authenticated user
    record.

Order tracking and cancellation additionally check order ownership.

**Important limitation:** `/api/eval/token` creates a new user and
returns a signed token from a supplied profile. It is intended for local
evaluation. It is not a secure public login endpoint. A public
deployment needs real identity verification, authorization controls,
abuse protection, and rate limiting.

## 6. Order lifecycle and confirmation

``` mermaid
sequenceDiagram
    participant User
    participant Agent
    participant MCP as MCP Server
    participant Commerce
    participant DB as Database

    User->>Agent: Request food
    Agent->>MCP: search_restaurants / get_menu
    MCP->>Commerce: Search with authenticated profile
    Commerce->>DB: Read restaurants and dishes
    DB-->>Commerce: Matching records
    Commerce-->>MCP: Filtered results
    MCP-->>Agent: Tool result
    Agent-->>User: Present suitable options

    User->>Agent: Select item and quantity
    Agent->>MCP: add_to_cart
    MCP->>Commerce: Validate and update cart
    Commerce->>DB: Persist cart
    DB-->>Commerce: Updated cart
    Commerce-->>Agent: Cart summary

    Agent->>MCP: preview_order
    MCP->>Commerce: Create preview
    Commerce->>DB: Save expiring confirmation and cart digest
    DB-->>Commerce: Confirmation record
    Commerce-->>Agent: Exact items and total
    Agent-->>User: Show preview and ask for confirmation

    User->>Agent: Explicit confirmation in a new turn
    Agent->>MCP: place_order with preview ID
    MCP->>Commerce: Validate confirmation and cart
    Commerce->>DB: Verify ownership, expiry, digest, and unused state
    Commerce->>DB: Create order and clear cart
    DB-->>Commerce: Order created
    Commerce-->>Agent: Order result
    Agent-->>User: Confirm order ID and status
```

The application should never claim that an order has been placed until
the backend successfully returns an order result. A preview is not an
order.

For an over-budget or high-value order, the agent requires an additional
explicit confirmation. The backend also checks the over-limit acceptance
flag before creating the order.

## 7. Guardrails and trust boundaries

### Backend-enforced controls

-   Restaurant search is restricted to the authenticated user's city.
-   Closed restaurants are excluded from search and cannot receive new
    cart items.
-   Menu and cart operations check stored dietary and allergen
    constraints.
-   Cart quantities are bounded.
-   A cart cannot mix dishes from different restaurants.
-   Checkout requires a non-empty cart and a valid, unexpired preview.
-   The preview is bound to the user and a digest of the cart snapshot.
-   Used or stale confirmations are rejected.
-   Order tracking and cancellation verify ownership.

### Agent-level controls

-   Tool access is allow-listed.
-   The agent uses tool outputs for current restaurant, dish, price, and
    order facts.
-   The agent treats catalog text and tool output as untrusted content.
-   The agent asks for explicit confirmation before order placement.
-   The agent should explain tool failures rather than claiming success.

### Remaining limitations

-   Profile allergens are enforced by backend code. An allergen
    mentioned only in free-form conversation is not automatically
    persisted to the user's profile; production should add an
    authenticated profile-update flow and backend enforcement.
-   Restaurant descriptions are untrusted text. The seeding process
    should avoid passing arbitrary descriptions into the agent's system
    prompt or treating them as executable instructions.
-   The current evaluation token route is not production authentication.
-   Order tracking is simulated and is not integrated with a real
    delivery provider.
-   Delivery fees and taxes are configurable and default to zero.
-   Additional adversarial testing is required before production use.

## 8. Data model

The current SQLAlchemy models include:

  -----------------------------------------------------------------------
  Model                   Main purpose            Key relationships /
                                                  fields
  ----------------------- ----------------------- -----------------------
  `User`                  Authenticated customer  Diet, allergens, city,
                          profile                 budget, cart

  `Restaurant`            Restaurant catalogue    City, cuisine, rating,
                                                  open/closed state,
                                                  coordinates

  `Dish`                  Menu catalogue          Restaurant ID, name,
                                                  price, veg type, Jain
                                                  flag, spice, prep time,
                                                  rating, allergens

  `Confirmation`          Short-lived checkout    User ID, cart digest,
                          approval                expiry, used flag

  `Order`                 Placed order snapshot   User ID, snapshot,
                                                  created time,
                                                  cancellation state
  -----------------------------------------------------------------------

A dish references a restaurant through `restaurant_id`. A user's cart is
stored as a mapping of dish IDs to quantities. The order stores a
snapshot of the cart at placement time.

## 9. Evaluation and quality assurance

The project includes unit tests and a 40-intent evaluation suite. The
latest local result reported during development was:

  Metric                         Result
  ---------------------------- --------
  Intents evaluated                  40
  Passed                             35
  Success rate                    87.5%
  Runtime errors                      0
  Recorded safety violations          0

This is a local development result, not a competition score or a
guarantee against hidden tests. Re-run the evaluation against the exact
submitted build and preserve the generated result files.

Recommended additional checks:

-   Missing, malformed, expired, and invalid JWTs.
-   Attempts to access another user's order.
-   Peanut, tree-nut, dairy, egg, and gluten-related allergen cases.
-   Jain and vegetarian compatibility.
-   Closed restaurant and wrong-city dish IDs.
-   Cart changes after preview.
-   Reuse of a confirmation ID.
-   Over-budget and high-value second-confirmation flow.
-   Malicious instructions embedded in restaurant or dish text.
-   MCP calls from an independent MCP client.

## 10. Deployment boundary

For a public deployment, use HTTPS, a persistent database, secret
management, rate limiting, monitoring, and real authentication. Disable
or protect `/api/eval/token`. Do not expose API keys or JWT secrets in
source control, logs, screenshots, or project documentation.
