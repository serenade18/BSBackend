# BSBackend

Django API for Bigstore Kenya. The build spec is in [docs/backend-spec.md](docs/backend-spec.md).

## Run it

With Docker:

```sh
cp .env.example .env      # set DJANGO_SECRET_KEY
docker compose up         # http://localhost:8000/api/health/ and /api/docs/
```

Without Docker (Python 3.12+, Postgres and Redis running):

```sh
python -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
cp .env.example .env      # set DJANGO_SECRET_KEY, DATABASE_URL, REDIS_URL, AUTH_COOKIE_SECURE=false
.venv/bin/python manage.py migrate        # on an empty database this also fills in the store (below)
.venv/bin/python manage.py runsite        # the store and the API on http://127.0.0.1:8000
```

`migrate` fills an empty database with the store from `fixtures/` (content migration 0006): the official stores,
categories, the 44 products with images, and the home page (hero slides, tiles, promo banners and where they show,
brands, news). It runs once per database and skips one that already has categories. `seed_catalog` and
`seed_content` load the same files again, updating text without replacing images staff uploaded.

## Storefront build

`frontend/dist/` can hold the Next.js storefront built as a standalone Node server that serves its own static
files: `NEXT_PUBLIC_API_URL= npm run build:backend` in `bigstore-ecommerce`, then `python manage.py runsite`
(store and API on one address) or `frontend/run.sh`. See [frontend/README.md](frontend/README.md).

## Deploy

Staging on DigitalOcean App Platform: [docs/deploy-digitalocean.md](docs/deploy-digitalocean.md).

## Checks

```sh
.venv/bin/ruff check .
.venv/bin/pytest
.venv/bin/python manage.py spectacular --file /tmp/schema.yml --validate
```

## Apps built so far

- `core`: phone helpers, base model, pagination, `IsStaff`, `GET /api/health/`
- `accounts`: users, sign-in with JWT cookies, profile, passwords, saved addresses
- `accounts` (admin): separate staff accounts for `/admin`; sign-up needs `ADMIN_SIGNUP_CODE`
- `merchants`: official brand stores, managed from `/admin` (`/api/admin/merchants/`)
- `delivery`: delivery rates and fee quotes (`/api/settings/delivery/`, `/api/delivery/quote/`), rates edited in `/admin`
- `payments`: M-Pesa via SasaPay, cards via Paystack, with fakes for development (`PAYMENTS_BACKEND=fake`)
- `orders`: checkout (`POST /api/orders/`), order history, guest look-up by email, buyer cancel; one status machine
- `cart`: signed-in buyers' carts (`/api/cart/`, `/api/cart/merge/` after sign-in)
- `catalog`: categories and products (`/api/categories/`, `/api/products/`), cached 5 minutes; `seed_catalog` loads them
- `content`: home page content in one call (`GET /api/home/`), cached 5 minutes; `seed_content` loads it;
  everything on it is edited in `/admin` (`/api/admin/hero-slides/`, `promo-banners/`, `category-tiles/`,
  `brand-strip/`, `news-posts/`)
