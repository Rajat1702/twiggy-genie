# Twiggy Genie

**An AI-powered food-ordering agent that lets users discover
restaurants, explore menus, manage carts, and place orders through
natural language using the Model Context Protocol (MCP).**

Twiggy Genie combines a Gemini-powered conversational agent with a
FastAPI commerce backend and an MCP server. The agent interprets a
user's request and invokes structured commerce tools. The backend owns
the authoritative business rules, including restaurant availability,
city restrictions, dietary compatibility, allergen checks, cart
validation, and order confirmation.

## Project highlights

-   Natural-language food discovery and ordering.
-   Gemini model integration through Google's OpenAI-compatible API.
-   MCP tools for restaurant search, menu retrieval, cart management,
    checkout, order tracking, and cancellation.
-   FastAPI backend with authenticated MCP requests.
-   SQLAlchemy data layer backed by SQLite by default.
-   Profile-based diet and allergen enforcement in the commerce layer.
-   Explicit order preview and confirmation before an order is placed.
-   Automated intent-based evaluation suite.

## Architecture at a glance

``` text
User
 |
 v
Genie conversational agent (Gemini)
 |
 | MCP tool calls
 v
FastMCP server + authenticated request context
 |
 v
Commerce functions
 |-- Restaurant and dish search
 |-- Menu filtering
 |-- Cart operations
 |-- Order preview and confirmation
 |-- Order tracking and cancellation
 |
 v
SQLAlchemy
 |
 v
SQLite database (default)
```

See [ARCHITECTURE.md](ARCHITECTURE.md) for component responsibilities,
request flows, data model, and security boundaries.

## Technology stack

  Layer              Technology
  ------------------ ------------------------------------------------------
  Language           Python
  API                FastAPI
  Tool protocol      Model Context Protocol (MCP), FastMCP
  LLM                Google Gemini through its OpenAI-compatible endpoint
  Database access    SQLAlchemy
  Default database   SQLite
  Authentication     JWT using HS256
  Validation         Pydantic
  Evaluation         Python intent-based evaluation script

## Repository structure

``` text
twiggy/
├── data/
│   ├── restaurants.json
│   └── dishes.json
├── agent.py
├── commerce.py
├── server.py
├── seed.py
├── evals.py
├── test_commerce.py
├── test_agent.py
├── requirements.txt
├── .env.example
├── README.md
└── ARCHITECTURE.md
```

The exact set of test and data files may vary by project version.

## Requirements

-   Python 3.10 or later.
-   A Gemini API key from [Google AI
    Studio](https://aistudio.google.com/app/apikey).
-   The project dataset files in the `data/` directory.

## Local setup (Windows PowerShell)

From the project root:

``` powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
```

Open `.env` and set your own credentials and configuration:

``` env
GEMINI_API_KEY=your_gemini_api_key
JWT_SECRET=replace_with_a_random_secret_of_at_least_32_characters
LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai
LLM_MODEL=gemini-2.5-flash
APP_URL=http://127.0.0.1:8000
```

Use a model name that is currently enabled for your Gemini API key. The
model shown above is the configuration used in the project guidance; if
your working environment uses a different model, document that actual
value instead.

**Security:** Never commit `.env`, paste credentials into chat, or
include secrets in screenshots. If an API key or JWT secret has been
exposed, revoke or rotate it before deployment. Keep `.env.example`
limited to placeholders.

## Initialize the database

Ensure both dataset files exist:

``` text
data/restaurants.json
data/dishes.json
```

Then run:

``` powershell
python seed.py
```

The seed script validates the input data and imports restaurant and dish
records into the configured database. The default database URL is:

``` text
sqlite:///twiggy.db
```

Back up any existing database before reseeding if you need to preserve
local orders or user records. Check the seed script's output to confirm
the number of records imported.

## Run the backend and agent

Start the backend in the first terminal:

``` powershell
uvicorn server:app --host 127.0.0.1 --port 8000
```

The MCP endpoint is:

``` text
http://127.0.0.1:8000/mcp
```

Start the agent in a second terminal, with the same virtual environment
activated:

``` powershell
python agent.py
```

The sample CLI profile in `agent.py` is intended for local testing.
Update that sample profile in code for a different test city, diet,
allergen list, or budget. Do not treat the sample profile as a
production user-management interface.

## Commerce and MCP tools

The server exposes these commerce operations as MCP tools:

  -----------------------------------------------------------------------
  Tool                                Purpose
  ----------------------------------- -----------------------------------
  `search_restaurants`                Search open restaurants in the
                                      authenticated user's city, with
                                      supported cuisine, price, rating,
                                      ETA, dish-query, and spice filters.

  `get_menu`                          Retrieve a restaurant's menu after
                                      backend diet and allergen
                                      filtering.

  `add_to_cart`                       Set a dish's absolute quantity;
                                      quantity `0` removes it.

  `view_cart`                         View cart items and calculated
                                      totals.

  `preview_order`                     Create a short-lived preview with
                                      the exact cart and total.

  `place_order`                       Place the order using a valid
                                      preview confirmation.

  `track_order`                       Retrieve the authenticated user's
                                      order status.

  `cancel_order`                      Cancel an eligible order belonging
                                      to the authenticated user.
  -----------------------------------------------------------------------

The `search_restaurants` `max_price` filter is a **per-dish** limit. The
complete cart total is calculated separately during cart review and
checkout.

## Order and safety flow

1.  The agent searches restaurants and compatible dishes using MCP
    tools.
2.  The user selects an item, and the agent adds it to the cart.
3.  The backend calculates the cart contents, fees, tax, and total.
4.  The agent requests an order preview and presents the exact items and
    total.
5.  The user must provide a fresh explicit confirmation in a separate
    turn.
6.  For an over-budget or high-value order, the agent requires an
    additional confirmation.
7.  The backend validates the preview, its expiry, the cart digest, and
    the confirmation state before placing the order.

Diet and allergen restrictions are checked in the commerce layer for the
user's stored profile. Do not remove or weaken these backend checks to
improve an evaluation score.

## Tests and evaluation

Run the commerce unit tests:

``` powershell
python -m unittest -v test_commerce.py
```

Run the agent tests, if included in the project:

``` powershell
python -m unittest -v test_agent.py
```

Run the intent evaluation with the backend running and the Gemini
configuration available:

``` powershell
$env:EVAL_IDS=""
python evals.py
```

The evaluation script writes its summary to `eval_results.json` and
detailed failures to `eval_errors.log` (if configured by the script).
Keep the generated result files with the submission if the evaluation
evidence is requested.

### Latest local evaluation reported during development

  Metric                         Result
  ---------------------------- --------
  Intents evaluated                  40
  Passed                             35
  Success rate                    87.5%
  Runtime errors                      0
  Recorded safety violations          0

These are the latest results reported from the local 40-intent
evaluation run during development. They are not an independent
certification, do not represent the competition's hidden-test score, and
may change with code, data, model, or environment changes. Re-run the
evaluation on the exact version submitted and retain the resulting
output.

## Configuration notes

Common environment variables include:

  -----------------------------------------------------------------------
  Variable                            Purpose
  ----------------------------------- -----------------------------------
  `GEMINI_API_KEY`                    Gemini API credential

  `LLM_BASE_URL`                      OpenAI-compatible Gemini API base
                                      URL

  `LLM_MODEL`                         Gemini model name

  `APP_URL`                           Base URL used by the agent to reach
                                      the backend

  `JWT_SECRET`                        Secret used to sign and validate
                                      JWTs

  `TOKEN_TTL_SECONDS`                 Token lifetime, bounded by the
                                      server configuration

  `DATABASE_URL`                      SQLAlchemy database connection URL
  -----------------------------------------------------------------------

Additional optional settings may be supported by the current source
files, including request pacing, tool-round limits, delivery fee, and
tax rate. Check the code and `.env.example` for the exact defaults in
your checkout.

## Limitations and production considerations

-   The project is a prototype and does not include a complete
    customer-facing web frontend.
-   `/api/eval/token` is an evaluation/session bootstrap endpoint. It
    creates a user and issues a token; it is not a production
    signup/login system. Do not expose it publicly without replacing it
    with real authentication, authorization, abuse protection, and rate
    limiting.
-   The default JWT secret must be changed to a strong random value and
    stored securely.
-   Order tracking is simulated; it is not connected to a real
    restaurant or delivery provider.
-   Delivery fee and tax default to zero unless configured.
-   Profile allergens are enforced by backend commerce logic. Allergens
    mentioned only in free-form chat are dependent on the agent
    correctly interpreting the message; production should persist
    profile changes and enforce them server-side.
-   The order confirmation and over-budget/high-value flows should
    receive further adversarial testing before production use.
-   Dataset records are development/test data and should not be
    presented as live restaurant availability.

## Deployment checklist

Before making the service public:

-   [ ] Replace the evaluation token endpoint with real authentication
    or disable it.
-   [ ] Set a strong, unique `JWT_SECRET` using a secret manager or
    deployment environment variable.
-   [ ] Rotate any previously exposed API keys or secrets.
-   [ ] Use HTTPS and restrict CORS/host access as appropriate.
-   [ ] Configure a persistent production database and backups.
-   [ ] Add request rate limits, monitoring, and structured logging.
-   [ ] Test MCP authentication and tool access from an independent MCP
    client.
-   [ ] Run the full evaluation against the exact deployed build.
-   [ ] Confirm that logs and screenshots do not expose tokens, API
    keys, or personal data.

## Demo walkthrough

A concise demonstration can show:

1.  Start the backend and connect an MCP client.
2.  Search for food in a selected city with a dietary profile.
3.  Open a restaurant menu and show compatible dishes.
4.  Add an item and adjust its quantity.
5.  View the cart and explain the calculated total.
6.  Preview the order and show that no order is placed yet.
7.  Confirm the order and show the returned order ID.
8.  Track or cancel an eligible order.
9.  Demonstrate a blocked allergen/diet choice and explain that
    enforcement occurs in backend code.

------------------------------------------------------------------------

**Twiggy Genie --- natural-language food ordering over MCP.**
