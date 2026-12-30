# Bigstore Kenya: Django backend build spec

You are building the backend for **Bigstore Kenya** (bigstore.co.ke), a marketplace where
approved official brand stores (Samsung, Apple, TCL, Sony, Lenovo, Tecno, Redmi) sell
phones, tablets, TVs, laptops and accessories to buyers across Kenya.

**Providers (fixed, don't swap them):**

| Job | Provider |
|---|---|
| M-Pesa payments (prompt on the buyer's phone) | **SasaPay** |
| Card payments (hosted checkout page) | **Paystack** |
| Transactional email | **Resend** |
| SMS | **Onfon Media** |

The **frontend already exists** (Next.js 15, repo `serenade18/bigstore-ecommerce`, branch
`home-v4`). Today it runs on mock data in the browser, behind small functions marked
`// Django: <endpoint>`. Your API must return **exactly the JSON shapes in this document**, so those
functions can be swapped for `fetch()` calls with no page changes. If the frontend repo is available
(e.g. `../bigstore-ecommerce`), read `src/lib/types.ts`, `catalog.ts`, `checkout.ts`, `auth.ts`,
`account.ts` and `admin.ts` before you start.

## How to work

**Build one Django app at a time, in the order of section 4.** For each app:

1. Write its models, migrations, Django admin registration, services, serializers, views, URLs.
2. Write its tests (every rule and every error message listed for the app).
3. Run `ruff check`, `pytest`, and `python manage.py spectacular --file /tmp/schema.yml`.
4. **Stop.** Show me what you built, the test results, and anything you had to assume. Wait for my go-ahead
   before starting the next app.

Business rules live in each app's `services.py` (not in views or serializers) so they are testable.
External providers live behind small client classes in `apps/<app>/providers/`, each with a fake used in
tests and local development, so nothing calls SasaPay, Paystack, Resend or Onfon during tests.

### Decisions made during the build
- **No Django admin.** The only back office is the Next.js `/admin`, backed by `/api/admin/` endpoints.
- **Admin accounts are separate from buyer accounts.** Admins sign up at `/admin/signup` with a shared code
  (`ADMIN_SIGNUP_CODE`; empty turns admin sign-up off) and sign in at `/admin/login`. An admin account can't
  sign in to the store and a buyer account can't open `/admin`. Each kind has its own cookies
  (`access`/`refresh` for the store, `admin_access`/`admin_refresh` for `/admin`) and every token carries a
  `kind` claim, so one session never works for the other.
- **Bigstore is a single seller** (added after the spec). With `MARKETPLACE=false` (the default) buyers and staff only
  see "Bigstore": `merchant` is always "Bigstore", `/admin` has no Merchants, commission or payouts, exports have no
  Store column, and stores never block deleting a brand. The stores and what's recorded on orders stay as they are, and
  their contacts still get order alerts; `MARKETPLACE=true` brings the names and screens back. Delivery is one fee per
  order in both cases. Anything below about stores being shown describes the marketplace mode.
- **Merchants are managed from `/admin`** through `/api/admin/merchants/` (list, add, edit, logo, pause/approve).
- **SasaPay details are unverified.** Their developer docs couldn't be read (HTTP 403) when the payments app was
  built; endpoints, field names and result codes in `apps/payments/providers/sasapay.py` come from their public
  pages as indexed by search and a third-party SDK, and must be checked with SasaPay before `PAYMENTS_BACKEND=live`.
- **Notifications go out from one place:** `orders.services.transition()` calls
  `notifications.services.order_status_changed()` after every status change commits (payments no longer calls it).
  Merchants hear about cancellations only if the order had been paid, and stores without a contact phone or email
  are skipped. Every message has a unique key in `NotificationLog`, so it's never queued twice; the same key is
  Resend's idempotency key.
- **Order links in SMS and email** are `{FRONTEND_URL}/checkout/confirmation?order=…&k=…`, where `k` is an HMAC of the
  order number (`orders.services.order_key`). `GET /api/orders/{number}/` and `POST …/pay/` accept `?k=` as well as the
  owner's session or the guest's `?email=`, so the "pay again" link works on any phone without putting an email in
  a link.
- **Without Redis, Celery tasks run in the web process** (`CELERY_TASK_ALWAYS_EAGER` defaults to on when `REDIS_URL`
  is empty), so staging sends SMS and email without a worker.
- **Onfon details are from their docs page** (read during the build): `ErrorCode` comes back as `0` in their example and
  `"000"` in their table, so codes are compared as 3-digit strings; `006`, `033` and `034` are retried, any other code
  is treated as a setup problem and not retried. The docs also list a `…/v1/sms/:6005/api/v2/SendBulkSMS` form of the
  URL; `ONFON_BASE_URL` can be changed if Onfon confirms that one.
- **adminapi additions to the spec's shapes** (nothing removed or renamed):
  - `GET /api/admin/dashboard/` also returns `periods` (`today`/`week`/`month`/`all`, each with `revenue`, `orders`,
    `averageOrder`, `mpesaShare`, `topCategories`, `topBrands`, `topProducts`), `customerCounts`, `productCounts` and
    `catalog` ({categories, brands}), because the existing dashboard has period switches and those side cards.
  - The admin Order JSON adds `refundDue`, `cancelledReason` and `notifications` (each SMS/email sent about the order,
    masked) next to `events` and `payments`. `GET /api/admin/products/{slug}/` exists for the edit page, and the products
    list takes `?status=`. The customers list adds `key` and a `registered` total.
  - Keys of objects keyed by order status (`statusCounts`, `counts`) stay snake_case (`awaiting_payment`), like the enum.
- **Staff can only set confirmed, shipped, delivered or cancelled.** Placed and payment failed come only from the payment
  provider (`{"status": ["Orders become placed or payment failed from the payment provider's answer, not by hand."]}`).
- **Product status belongs to the product, not the size:** changing it on one variant changes every storage size of
  that product. Statuses are `active`, `hidden`, `coming_soon` (the frontend used `coming-soon`).
- **Staff roles** (`User.staff_role`: `admin`, `orders`, `catalogue`, `marketing`) are checked on every
  `/api/admin/` request by path prefix (`apps/accounts/roles.py`); an unlisted path is administrators only. Orders and
  marketing may also read the catalogue. `/api/admin/auth/me/` returns `role`, `roleLabel` and `sections` (the /admin
  menu groups the role opens). Staff existing before roles became administrators; the sign-up code makes
  administrators. Others join by emailed invitation (`/api/admin/staff/invites/`, link `/admin/invite?token=…`, 7 days,
  only a hash of the token is stored). Nobody changes their own role or removes their own access, and there's always
  one active administrator. Removing access signs the person out at once. Admin sign-ins are recorded (`AdminSignIn`).
  Merchant-scoped staff (a store's own orders only) are not built yet.
- **Messages** (`/api/admin/notifications/`) list `NotificationLog` rows (masked), filterable by status, channel,
  audience and search. "Send again" rebuilds an order message from the order as it is now and logs it as a new row
  (`…-again-N`); password reset and invitation emails can't be resent.
- **Payouts** (administrators only): `Merchant.commission_rate` (percent) is copied onto each `OrderItem` when the order
  is placed. A store earns from its non-cancelled items in delivered orders, minus that commission (rounded per item);
  the balance is earnings minus `Payout`s recorded by hand (a payout can't exceed the balance). Statements are per store
  and month, by delivery date. A store can be deleted only with no products, orders or payouts.
- **Customers** = buyer accounts plus anyone who has paid for an order, grouped by lowercased email. `orders` counts
  paid orders, `spend` paid and not cancelled; unpaid or failed checkouts don't make someone a customer. The list is
  built in Python (fine at today's size; move it to SQL when it grows).
- **Delivery rates are managed from `/admin`** through `GET/PUT /api/admin/settings/delivery/`, built with the
  delivery app (not adminapi), since there is no Django admin to fall back on.
- **content (home page):**
  - `categoryTiles` needed somewhere to live, so the app adds **CategoryTile** (one per category: `tagline`, `watermark`,
    `variant`, `size`, `sort_order`) and **CategoryTileImage** (cut-out + `layout`). The tile's `slug` and `name` come
    from its category.
  - `newsPosts[].date` is an ISO date (`"2026-11-24"`), per the conventions; the frontend formats it. The home page gets
    the three newest posts. Hero slides have `active`; promo banners, tiles and brands are ordered by `sort_order`.
  - `/api/home/` shares the catalogue's cache version, so a product save also refreshes `bestSellers` on the home page.
  - Perks ("Fast Delivery", …) stay in the frontend: they aren't in the spec's response.
  - **Staff edit hero slides and promo banners from `/admin`** (added after the spec): `GET/POST /api/admin/hero-slides/`,
    `PATCH/DELETE /api/admin/hero-slides/{id}/`, `PUT /api/admin/hero-slides/order/ {ids}`, and the same under
    `/api/admin/promo-banners/`. Create and edit take JSON or multipart (images: `image`; `banner` + `product`);
    promo big words are `bigText1`/`bigText2` in, `bigText` out. A hero slide's image must be 16:9 (within 2%) and at
    least 1920 × 1080; a promo `banner` at least 1350 wide and 2 to 2.6 times as wide as high, its
    `product` cut-out at least 500 on its longest side. Links must be `/…`, `https://…` or `#`. New items go
    last; a reorder must list every id once. Replaced or deleted images are removed from storage after commit.
    The same for the rest of the home page: `/api/admin/category-tiles/` (one tile per category; cut-outs under
    `…/{id}/images/` with a fixed `layout` the frontend knows), `/api/admin/brand-strip/` (names unique, any case) and
    `/api/admin/news-posts/` (no order view: newest date first).
  - **News pages** (added after the spec): a news post also has a `slug` (made from the title when empty, unique),
    a plain-text `body` (written like an information page) and `published` (default on). Public:
    `GET /api/news/` (published, newest first) and `GET /api/news/{slug}/` (with `body`; drafts are 404). The home
    page shows the three newest published. In /admin the posts have their own **News** menu (section `news`, for
    administrators and marketing).
  - **Product gallery, optional brand and store** (added after the spec): a product (every size) has extra photos,
    `ProductImage`. The full form sends `gallery`, JSON rows in order: `{id, alt}` keeps a saved photo, `{alt}` takes
    the next new file of `galleryFiles` (up to 12, each checked like any upload); photos left out are deleted, files
    after commit. The product detail (admin and public) returns `gallery`. `brand` and `merchant` may be empty: no
    brand, or sold by Bigstore itself (`merchant: "Bigstore"` out, `merchantId: null`). Such items are ordered with
    no store and no commission, get no store notice and no payout.
  - **Media library** (`apps/media`, added after the spec): every image staff upload in `/admin` is kept once (by
    SHA-256) to pick again. `GET /api/admin/media/?q=&page=` (40 a page, newest first), `POST` multipart `file`
    (201, or 200 with the copy already there), `DELETE /api/admin/media/{id}/`, and `GET /api/admin/media/{id}/file/`
    for the bytes: picking copies the image into the item, since items delete their own files. Open to the admin,
    catalogue and marketing roles (`media` area and menu section). Migration `media.0002` copied the images
    uploaded before it.
  - **Settings & configuration** (`apps/integrations`, added after the spec): administrators set the service keys
    in `/admin`: payment mode, SasaPay, Paystack, Resend (and whether email sends), Onfon (and whether texts send),
    Google Analytics and Google sign-in. `GET /api/admin/integrations/` lists them by service with where each value
    comes from (`admin`, `env` or `none`); secrets come back only masked (`••••1234`). `PATCH` takes
    `{changes: [{key, value}]}` (empty or null clears the /admin value) and answers 400 `{detail, problems}`.
    Code reads keys with `apps.integrations.config.get(NAME)`: the /admin value, else the setting from .env.
    Secrets are stored encrypted with a key from `CONFIG_ENCRYPTION_KEY` or `SECRET_KEY`; if that changes they
    fall back to .env and the page asks for them again. `/api/site/` carries `googleAnalyticsId`.
  - Category pages pick their closing banner by its big words (FOLD WEEK, BIG SCREEN, BIG SAVE) in the frontend, so
    renaming one of those banners takes it off its category pages.

---

## 1. Stack

| Piece | Choice |
|---|---|
| Language | Python 3.12 |
| Framework | Django 5.2 LTS + Django REST Framework 3.15+ |
| Database | PostgreSQL 16 |
| Cache, sessions, queue | Redis 7 |
| Background jobs | Celery 5 + Celery Beat (Redis broker) |
| Auth | `djangorestframework-simplejwt` (tokens in httpOnly cookies, see the accounts app) |
| JSON casing | `djangorestframework-camel-case` (API speaks camelCase; Python stays snake_case) |
| API docs | `drf-spectacular` → `/api/schema/` and `/api/docs/` |
| HTTP client | `httpx` (timeouts on every call: connect 5 s, read 20 s) |
| Email | `resend` Python SDK |
| Files | `django-storages` + S3-compatible bucket; local `MEDIA_ROOT` in dev |
| Images | Pillow (store width and height on upload) |
| CORS | `django-cors-headers` |
| Config | `django-environ`; every secret from env vars |
| Tests | `pytest`, `pytest-django`, `factory_boy`, `respx` (mock httpx) |
| Lint/format | `ruff` |
| Local run | `docker compose`: web, worker, beat, postgres, redis |

Project name `bigstore`, API host `api.bigstore.co.ke`, all endpoints under `/api/`.

## 2. Project layout

```
backend/
  manage.py
  bigstore/              settings/ (base, dev, prod), urls.py, celery.py
  apps/
    core/                shared: phone + money helpers, base models, pagination, permissions, health
    accounts/            User, Address, auth views
    merchants/           Merchant
    catalog/             Category, Product, ProductVariant, ProductColour, …
    delivery/            DeliveryRate + quote
    cart/                CartItem
    orders/              Order, OrderItem, OrderEvent, status machine, numbering
    payments/            Payment; providers/sasapay.py, providers/paystack.py
    notifications/       providers/onfon.py, providers/resend_email.py, templates, Celery tasks
    adminapi/            staff-only endpoints
    content/             HeroSlide, PromoBanner, Brand, NewsPost (home page)
  templates/emails/      receipt, status update, password reset (HTML + text)
  fixtures/              seed JSON
  docker-compose.yml, Dockerfile, .env.example, pyproject.toml
```

## 3. Conventions (every app)

- **Money:** integer Kenyan shillings (`PositiveIntegerField`), never floats. `0` price = "coming soon".
  Paystack wants the amount in the smallest unit: send `total * 100` (and compare `amount == total * 100` on verify).
- **Phone numbers:** stored as `2547XXXXXXXX` / `2541XXXXXXXX` (12 digits). One helper
  `core.phone.normalize_phone(value) -> str | None` accepts `0712 345 678`, `0110…`, `712…`, `+254 7…`, `2547…`
  (spaces, dashes, brackets allowed), same regex as the frontend: `^(?:\+?254|0)?([17]\d{8})$`.
  Mask in logs: `2547****678`.
- **Emails:** lowercase, unique.
- **JSON keys:** camelCase in and out. Enum values stay snake_case (`awaiting_payment`).
- **Dates:** ISO 8601 with offset. `TIME_ZONE = "Africa/Nairobi"`, `USE_TZ = True`.
- **Errors:** DRF shape: `{"field": ["message"]}` for validation, `{"detail": "..."}` otherwise. Messages are
  plain sentences a buyer can act on, copied from the frontend where it already has them.
- **Pagination:** page-number (`?page=`, 15 per page, `{count, next, previous, results}`) on admin lists and
  `/api/orders/` only. Catalogue lists are small: plain arrays.
- **Images** in responses are `{"src", "width", "height", "alt"}` (the frontend's `ImageAsset`), `src` absolute.
- **Slugs** match the frontend's (`galaxy-s25-ultra-256`, `tcl-55c645`, …).
- **Never trust the client** for prices, totals, delivery fees or payment results. Recompute and verify on the server.
- All models extend `core.models.TimeStamped` (`created_at`, `updated_at`).

---

## 4. Build order, app by app

### 4.0 `core` + project skeleton
- Project with settings split, env loading, Docker Compose (web, worker, beat, postgres, redis), Celery app,
  camelCase renderer/parser, drf-spectacular, CORS, `GET /api/health/` → `{"status": "ok", "db": true, "redis": true}`.
- `core.phone.normalize_phone`, `core.phone.mask`, `core.models.TimeStamped`, `core.pagination.Standard`,
  `core.permissions.IsStaff`.
- `AUTH_USER_MODEL = "accounts.User"` set **now** (create an empty `accounts` app with the model stub) so the first migration is right.
- **Tests:** phone normalisation table (valid and invalid inputs), health endpoint.
- **Done when:** `docker compose up` serves `/api/health/` and `/api/docs/`.

### 4.1 `accounts`
**Models**
- **User** (`AbstractBaseUser` + `PermissionsMixin`): `public_id` (`"u_" + shortuuid`, unique; the API never exposes
  the integer pk), `email` (unique, `USERNAME_FIELD`), `phone` (unique, normalised), `first_name`, `last_name`,
  `is_staff`, `is_active`, `date_joined`, `marketing_opt_in`.
- **Address**: `user →`, `label`, `name` (receiver), `phone`, `county` (choices: the 47 counties), `town`, `address`,
  `notes` (blank), `is_default`. One default per user: the first address is default; deleting the default promotes
  the next; setting a default clears the others.

**Endpoints**
- `POST /api/auth/register/` `{firstName, lastName, email, phone, password, acceptedTerms, marketingOptIn}` → `201 {user}`,
  signed in. Rules: both names required; valid email; valid Kenyan phone; password ≥ 8 chars with a letter and a
  number (plus Django's common-password validator); `acceptedTerms` true.
  Duplicates: `{"email": ["An account with this email already exists. Sign in instead."]}`,
  `{"phone": ["This number is already linked to an account. Sign in instead."]}`.
- `POST /api/auth/login/` `{identifier, password, remember}`: `identifier` is an email **or** a phone in any accepted
  format. Any failure → `401 {"detail": "That email or phone number and password don't match. Check them and try again."}`.
  Throttle 5/min per IP and per identifier.
- **Tokens:** responses to login/register set httpOnly, Secure, SameSite=Lax cookies (domain from `COOKIE_DOMAIN`):
  `access` (15 min) and `refresh` (`remember` ? 30 days : browser session). A cookie authentication class reads
  `access` (also accept `Authorization: Bearer`). Cookie-authenticated unsafe requests need `X-CSRFToken`
  (double-submit `csrftoken` cookie).
- `POST /api/auth/refresh/` (rotate + blacklist), `POST /api/auth/logout/` (blacklist, clear cookies).
- `GET /api/auth/me/` → `{user}`; `PATCH /api/auth/me/` `{firstName, lastName, email, phone}`; other account using
  the email/phone → `"Another account already uses this email."` / `"…this number."`.
- `POST /api/auth/password/change/` `{currentPassword, newPassword}`: wrong current →
  `{"currentPassword": ["That isn't your current password."]}`; same as current → error on `newPassword`.
- `POST /api/auth/password-reset/` `{email}` → always `204`, whether or not the account exists. Queues the reset email
  (notifications app; until then, log the link). Link: `{FRONTEND_URL}/reset-password?uid=…&token=…`.
  `POST /api/auth/password-reset/confirm/` `{uid, token, newPassword}`.
- Addresses (signed in): `GET/POST /api/addresses/`, `PATCH/DELETE /api/addresses/{id}/`, `POST /api/addresses/{id}/default/`.

**JSON**
```json
{ "id": "u_8fK2pQ", "firstName": "Jane", "lastName": "Wanjiku", "email": "jane@example.com", "phone": "254712345678" }
{ "id": "a_3kd9", "label": "Home", "name": "Jane Wanjiku", "phone": "254712345678", "county": "Nairobi",
  "town": "Kilimani", "address": "Argwings Kodhek Rd, Apt 5B", "notes": "", "isDefault": true }
```
Address create/update takes `makeDefault`. Address validation messages: as in the frontend's `src/lib/account.ts`.

**Tests:** every message above; login by email and by each phone format; throttling; buyers can't read or change
another buyer's addresses (404); default-address rules.

### 4.2 `merchants`
- **Merchant**: `name` (unique, "Samsung Official Store"), `brand`, `logo`, `status` (`approved` | `paused`),
  `contact_email`, `contact_phone`, `payout_reference` (blank; SasaPay/bank details come later), `staff` (M2M → User).
- No public endpoints. Staff manage stores in `/admin`: `GET/POST /api/admin/merchants/`,
  `GET/PATCH /api/admin/merchants/{slug}/` (JSON, or multipart with a `logo` file; `removeLogo` to clear it).
  A store's `id` is its slug and stays the same when it is renamed.
  A paused merchant's products drop out of listings and can't be ordered.
- **Tests:** paused merchant hides products (once catalog exists, add the test there).

### 4.3 `catalog`
**Models**
- **Category**: `slug`, `name` ("Smartphones"), `title` ("Smartphones & Mobile Phones"), `description`, `banner` + `banner_alt`,
  `all_label` ("All phones"), `option_label` (blank, "Storage", "Screen size"), `sort_order`.
- **CategoryGroup**: `category →`, `key` ("fold"), `label` ("Foldables"), `sort_order`.
- **CategoryHeroImage**: `category →`, image, `sort_order` (cut-outs for the phone layout).
- **Product** (a family, e.g. "Samsung Galaxy S25 Ultra"): `name`, `brand`, `category →`, `merchant →`, `group_key`,
  `specs` (JSON list of `{label, value}`), `in_the_box` (JSON list), `warranty` (default "1-year manufacturer warranty"),
  `watermark` (blank → brand in capitals), `status` (`active` | `hidden` | `coming_soon`), `best_seller`, `related`
  (M2M → ProductVariant, hand-picked "You May Also Like"), `sort_order`.
- **ProductVariant** (what is sold and put in a cart; one card per variant): `product →`, `slug` (unique), `sku` (unique),
  `name` ("Samsung Galaxy S25 Ultra 256GB"), `storage` (blank or "256GB"), `option` (blank or '55"'), `spec`
  ("256GB · 12GB RAM"), `price`, `compare_at_price` (nullable, must be > price), `stock` (≥ 0), `image` + `image_alt`,
  `listed`, `sort_order`.
- **ProductColour**: `product →`, `name`, `hex`, `sort_order`.

**Endpoints**
- `GET /api/categories/`, `GET /api/categories/{slug}/` (frontend `Category`):
```json
{ "slug": "tablets", "name": "Tablets", "title": "Tablets", "description": "iPad and Galaxy Tab models with …",
  "banner": { "src": "https://cdn…/category-tablets.png", "width": 2740, "height": 880, "alt": "Category: Tablets. …" },
  "heroImages": [ { "src": "…", "width": 330, "height": 412, "alt": "" } ],
  "groups": [ { "id": "all", "label": "All tablets" }, { "id": "ipad", "label": "iPad" } ],
  "optionLabel": "Storage" }
```
- `GET /api/products/?category={slug}` (also `?best_seller=true`, `?slugs=a,b,c`): listed variants of `active` and
  `coming_soon` products from approved merchants, by `sort_order`. Item (frontend `Product`; `id` = **variant** id, used by the cart):
```json
{ "id": 1, "slug": "galaxy-s25-ultra-256", "name": "Samsung Galaxy S25 Ultra 256GB", "brand": "Samsung",
  "price": 120000, "compareAtPrice": 130000,
  "image": { "src": "…/galaxy-s25-ultra.png", "width": 473, "height": 473, "alt": "Samsung Galaxy S25 Ultra" },
  "category": "smartphones", "spec": "256GB · 12GB RAM", "storage": "256GB", "option": null, "group": "new",
  "merchant": "Samsung Official Store", "comingSoon": false, "inStock": true }
```
- `GET /api/products/{slug}/` → the item plus (frontend `ProductDetail`):
```json
{ "storageOptions": [ { "label": "256GB", "price": 120000, "compareAtPrice": 130000, "slug": "galaxy-s25-ultra-256" },
                      { "label": "512GB", "price": 130000, "compareAtPrice": 140000, "slug": "galaxy-s25-ultra-512" } ],
  "colours": [ { "name": "Titanium Silverblue", "hex": "#B7C3D6" } ],
  "specs": [ { "label": "Display", "value": "6.9\" Dynamic AMOLED 2X, 120Hz" }, { "label": "Storage", "value": "256GB" } ],
  "inTheBox": ["Galaxy S25 Ultra", "S Pen (built in)"], "warranty": "1-year manufacturer warranty",
  "watermark": "ULTRA", "related": [ /* up to 4 items: hand-picked, else same category */ ] }
```
  `storageOptions` = the product's listed variants (a single `{label: storage or "Standard"}` entry if only one).
  Full specs get a `Storage` row after `Memory`; always end with `Warranty: 1-year manufacturer`. Hidden or unknown → 404.
- Cache list/detail responses in Redis for 5 minutes; clear on save.
- `python manage.py seed_catalog` loads `fixtures/catalog.json`: 5 categories, 7 merchants, all 44 products from the
  frontend's `src/lib/catalog.ts` (real prices, specs, groups, images from its `public/images/`), the S25 Ultra's full
  specs, colours and related list, and the storage variants (S25 Ultra 256/512, Tab A9+ 64/128, iPad Air M2 128/256).

**Tests:** responses equal the examples; coming-soon has `price: 0`; hidden → 404; paused merchant hidden; filters.

### 4.4 `delivery`
- **DeliveryRate** (one row, `get_solo()`): `nairobi_fee` 300, `nairobi_eta` "1–2 business days", `other_fee` 600,
  `other_eta` "2–4 business days", `pickup_eta` "Ready in 1 business day", `free_over` 0 (= never). These defaults are
  **placeholders**; Bigstore sets real values in the admin.
- `GET /api/settings/delivery/` (public, cached 5 min) → `{nairobiFee, nairobiEta, otherFee, otherEta, pickupEta, freeOver}`.
- `services.quote(method, county, merchant_count, subtotal) -> (fee, eta)`, identical to the frontend: pickup → 0 and
  `pickupEta`; delivery → 0 if `freeOver > 0 and subtotal >= freeOver`, else (`nairobiFee` if county is "Nairobi" else
  `otherFee`) × number of distinct merchants (each ships separately); eta from the same zone.
- `POST /api/delivery/quote/` `{method, county, items: [{productId, qty}]}` → `{fee, eta}`.
- **Tests:** pickup; Nairobi vs other; two merchants doubles the fee; free threshold; missing county.

### 4.5 `cart`
- **CartItem**: `user →`, `variant →`, `variant_label` (blank allowed, e.g. "256GB · Titanium Black"), `qty` (1–5),
  unique on (`user`, `variant`, `variant_label`). Guests keep the cart in the browser.
- `GET /api/cart/` → `[{ "key": "1|256GB · Titanium Black", "productId": 1, "variant": "256GB · Titanium Black", "qty": 1 }]`
- `PUT /api/cart/` replaces the cart with that list. `POST /api/cart/merge/` after sign-in: add quantities, cap at 5,
  drop unknown, hidden and coming-soon items.
- **Tests:** caps, merge, dropping invalid lines, other users' carts untouched.

### 4.6 `orders`
**Models**
- **Order**: `number` (unique, `BS-YYMMDD-NNNN`, NNNN random, retry on clash), `user →` (nullable: guest checkout), contact
  `name` / `email` / `phone`, `delivery_method` (`delivery` | `pickup`), address copy (`county`, `town`, `address`, `notes`),
  `delivery_eta`, `subtotal`, `savings`, `delivery_fee`, `total`, `status`, `payment_method` (`mpesa` | `card`),
  `placed_at`, `paid_at`, `refund_due`, `cancelled_reason`.
- **OrderItem**: `order →`, `variant →` (PROTECT), `merchant →`, copies of `name`, `variant_label`, `price`,
  `compare_at_price`, `image_url`; `qty`; `fulfilment_status` (`pending` | `confirmed` | `shipped` | `delivered` | `cancelled`).
- **OrderEvent**: `order →`, `from_status`, `to_status`, `by` (user or null = system), `note`, `at`.

**Status machine** (one function: `services.transition(order, to, by, note="")`; anything else raises):
```
awaiting_payment ─► placed ─► confirmed ─► shipped ─► delivered
       │               └──────────┴───────────┴─────► cancelled
       ▼
 payment_failed ─► (buyer retries) ─► awaiting_payment          awaiting_payment ─► cancelled (buyer)
```
- `awaiting_payment`: created; stock **reserved**. `payment_failed`: stock released; buyer can retry.
- `placed`: paid; merchants notified. For pickup orders `shipped` = "ready for pickup", `delivered` = "collected".
- Cancelling after payment sets `refund_due = True` (refunds are manual for now; Paystack refunds API later).
- Frontend note: it has `placed | confirmed | shipped | delivered | cancelled`; `awaiting_payment` and
  `payment_failed` are new and the frontend will add them.

**Endpoints**
- `POST /api/orders/` (guest or signed in):
```json
{ "items": [ { "productId": 24, "qty": 1, "variant": "" } ],
  "contact": { "name": "Jane Wanjiku", "email": "jane@example.com", "phone": "0712 345 678" },
  "delivery": { "method": "delivery", "county": "Nairobi", "town": "Kilimani", "address": "Argwings Kodhek Rd, Apt 5B", "notes": "" },
  "payment": { "method": "mpesa", "phone": "0712 345 678" },
  "saveAddress": true }
```
  In one `transaction.atomic`: validate (messages as the frontend's `validateCheckout`); `select_for_update()` the
  variants; reject coming-soon, hidden or short stock (`{"items": ["Samsung Galaxy Tab S10 Ultra has only 1 left."]}`);
  copy name/price/image; compute `subtotal`, `savings` (Σ (compareAt − price) × qty where on sale), fee via
  `delivery.services.quote`, `total`; reserve stock; create `awaiting_payment`; attach the user; save a new address if
  asked. **After commit**, call `payments.services.start_payment(order, method, phone)` (until the payments app exists,
  leave the order `awaiting_payment` and log). Respond `201` with the Order JSON.
- `GET /api/orders/` (signed in, newest first, paginated, `?status=open|done`).
- `GET /api/orders/{number}/`: owner, or a guest passing `?email=` that matches the contact email. The checkout page
  polls this every 3 s (up to 2 min) while `awaiting_payment`.
- `POST /api/orders/{number}/cancel/`: buyer, while `awaiting_payment` or `placed`.

**Order JSON** (frontend `Order`, minus its demo-only fields):
```json
{ "number": "BS-261201-4795", "placedAt": "2026-12-01T18:42:10+03:00", "status": "awaiting_payment",
  "items": [ { "productId": 24, "name": "TCL 75C645 75\" 4K QLED", "variant": "", "qty": 1, "price": 196800,
               "merchant": "TCL Official Store", "image": "https://cdn…/tcl-75c645.png" } ],
  "subtotal": 196800, "savings": 0, "deliveryFee": 300, "total": 197100,
  "contact": { "name": "Jane Wanjiku", "phone": "254712345678", "email": "jane@example.com" },
  "delivery": { "method": "delivery", "county": "Nairobi", "town": "Kilimani", "address": "Argwings Kodhek Rd, Apt 5B",
                "notes": "", "eta": "1–2 business days" },
  "payment": { "method": "mpesa", "provider": "sasapay", "status": "pending", "phone": "254712345678",
               "receipt": null, "redirectUrl": null },
  "timeline": [ { "status": "awaiting_payment", "at": "2026-12-01T18:42:10+03:00" } ] }
```
**Tests:** totals, savings and fee are server-computed (send wrong prices and see them ignored); stock reservation under
two concurrent orders for the last unit; every allowed and forbidden transition; guest access by email; other buyers get 404.

### 4.7 `payments` (SasaPay for M-Pesa, Paystack for cards)
**Model**
- **Payment**: `order →`, `provider` (`sasapay` | `paystack`), `method` (`mpesa` | `card`), `amount`, `status`
  (`pending` | `succeeded` | `failed` | `cancelled`), `phone`, `reference` (our unique reference, e.g. `BS2612014795-1`),
  `provider_request_id` (SasaPay `CheckoutRequestID`, Paystack `access_code`), `provider_transaction_id` (SasaPay transaction
  code / M-Pesa receipt, Paystack transaction id), `receipt` (M-Pesa receipt shown to the buyer), `redirect_url`, `raw_request`,
  `raw_callback`, `raw_verification` (JSON), `failure_reason`, `completed_at`. An order can have several attempts.

**Service API** (`payments/services.py`)
- `start_payment(order, method, phone=None) -> Payment`: M-Pesa → SasaPay, card → Paystack.
- `confirm_payment(payment)`: asks the provider for the final status and applies it (the ONLY path that marks paid).
- `apply_result(payment, succeeded, amount, receipt, raw)`: idempotent. On success with the exact amount:
  payment `succeeded`, order `awaiting_payment → placed`, `paid_at` now, queue notifications. Amount mismatch: payment
  `failed`, alert staff, order stays unpaid. Failure: payment `failed`/`cancelled`, order `payment_failed`, release stock.
- `POST /api/orders/{number}/pay/` `{method, phone}`: retry while `payment_failed` (new Payment attempt).

**SasaPay (M-Pesa)**: client in `payments/providers/sasapay.py`. Confirm every URL and field name against SasaPay's
current docs before coding (https://developer.sasapay.app/docs/apis/c2b and https://docs.sasapay.app); their v1 and
newer docs differ. Base URL from `SASAPAY_BASE_URL` (sandbox vs production).
1. **Token:** client-credentials request with Basic auth (`SASAPAY_CLIENT_ID:SASAPAY_CLIENT_SECRET`). Cache the access
   token in Redis until a minute before it expires.
2. **Request payment (C2B, prompt on the buyer's phone):** send the merchant code (`SASAPAY_MERCHANT_CODE`), the network
   code for M-Pesa (from SasaPay's docs/support), the buyer's `2547…` phone, `Amount` = order total, `Currency` "KES",
   `AccountReference` = our payment reference, a short `TransactionDesc` ("Bigstore order BS-261201-4795") and
   `CallBackURL` = `{API_BASE_URL}/api/payments/sasapay/callback/{SASAPAY_CALLBACK_TOKEN}/`. Save the returned
   `CheckoutRequestID` (and `MerchantRequestID`) on the Payment. A non-success response → payment `failed`, order
   `payment_failed`, and return SasaPay's customer message to the buyer.
3. **Callback** `POST /api/payments/sasapay/callback/<token>/`: no login, CSRF-exempt, wrong token → 404. SasaPay
   publishes **no signature** for callbacks, so treat the body as a hint only: store it raw, find the Payment by
   `CheckoutRequestID` (unknown → log, reply 200), then call `confirm_payment()`, which uses SasaPay's
   **Check Transaction Status** API (`merchantCode` + `checkoutRequestId`) and checks the status, the amount and that the
   returned `CheckoutRequestID` matches. Reply 200 quickly (do the confirmation in a Celery task if it's slow).
4. **No callback:** a Beat task every minute runs `confirm_payment()` for SasaPay payments pending over 60 s; still
   pending after 10 minutes → `failed` ("No response from M-Pesa. Try again."), order `payment_failed`.
5. Buyer-facing failure reasons: cancelled on the phone, timed out, insufficient funds, wrong PIN: map SasaPay's result
   codes/descriptions to short messages; unknown → "M-Pesa didn't complete the payment. Try again."

**Paystack (cards)**: client in `payments/providers/paystack.py`, base `https://api.paystack.co`,
`Authorization: Bearer {PAYSTACK_SECRET_KEY}`.
1. **Initialize:** `POST /transaction/initialize` `{email, amount: total * 100, currency: "KES", reference,
   callback_url: "{FRONTEND_URL}/checkout/confirmation?order={number}", channels: ["card"], metadata: {orderNumber}}`
   → `data.authorization_url`, `data.access_code`, `data.reference`. Save them; the Order JSON returns
   `payment.redirectUrl` = `authorization_url` and the frontend sends the buyer there. Bigstore never sees card numbers.
2. **Webhook** `POST /api/payments/paystack/webhook/`: verify `x-paystack-signature` = HMAC-SHA512 of the **raw** body with
   `PAYSTACK_SECRET_KEY` (constant-time compare; mismatch → 401). On `charge.success` (or `charge.failed`), find the Payment
   by `data.reference` and call `confirm_payment()`. Reply 200 fast; process in a task.
3. **Verify** (`confirm_payment()` for Paystack): `GET /transaction/verify/{reference}` → paid only if `data.status ==
   "success"`, `data.currency == "KES"` and `data.amount == total * 100`. Also run it when the buyer lands back on the
   confirmation page (`GET /api/orders/{number}/` triggers a verify if a Paystack payment is still pending).
4. Beat task: verify Paystack payments pending over 15 minutes; abandoned after 1 hour → `cancelled`, order `payment_failed`.

**Fakes for dev and tests:** `FakeSasaPay` (records requests; a dev-only endpoint `POST /api/dev/sasapay/{reference}/{succeed|fail}`
simulates the callback) and `FakePaystack` (its `authorization_url` points to a dev-only page with Pay / Fail buttons).
`PAYMENTS_BACKEND=fake|live` picks them.

**Tests (with `respx` mocks):** SasaPay success; cancelled on phone; no callback → status query → paid; duplicate callback
(no double processing); callback with a forged success but the status API says failed (stays unpaid); amount mismatch;
Paystack webhook with bad signature (401); good signature + verify success; verify amount mismatch; retry after failure.

### 4.8 `notifications` (Onfon SMS, Resend email)
**Interfaces:** `SmsSender.send(phone_254, text) -> provider_message_id` and `EmailSender.send(to, subject, html, text,
idempotency_key) -> provider_id`, chosen by `SMS_BACKEND=console|onfon` and `EMAIL_BACKEND_NAME=console|resend`.
Every send is a Celery task with 3 retries and exponential backoff, and writes a **NotificationLog** (`channel`, `to`
(masked), `template`, `order →` nullable, `status`, `provider_id`, `error`, `sent_at`).

**Onfon Media SMS**: `notifications/providers/onfon.py`. Confirm details in Onfon's docs
(https://www.docs.onfonmedia.co.ke/rest/sms/) and your Onfon dashboard (Settings → API settings for the API key and client
ID; the sender ID under Sender IDs).
- `POST https://api.onfonmedia.co.ke/v1/sms/SendBulkSMS` JSON:
  `{"SenderId": ONFON_SENDER_ID, "IsUnicode": false, "IsFlash": false, "MessageParameters": [{"Number": "254712345678", "Text": "…"}], "ApiKey": ONFON_API_KEY, "ClientId": ONFON_CLIENT_ID}`.
  The docs also mention an `AccessKey` header: send it too if your account requires it (`ONFON_ACCESS_KEY`, optional).
- `ErrorCode` `"000"` = accepted; read the message IDs from the per-message response. Other codes (e.g. `003` blank sender
  ID, `015` invalid sender ID, `023` missing parameter) → log and raise (no retry for configuration errors).
- Keep texts under 160 characters, plain GSM characters (no emoji), e.g.
  `Bigstore: Order BS-261201-4795 is on its way. Arrives in 1–2 business days.`

**Resend email**: `notifications/providers/resend_email.py`, `resend` SDK, `RESEND_API_KEY`.
- `resend.Emails.send({"from": RESEND_FROM ("Bigstore <orders@bigstore.co.ke>"), "to": [email], "subject": …, "html": …,
  "text": …, "reply_to": SUPPORT_EMAIL})`; pass an idempotency key (`order-{number}-receipt`) so a retried task never
  sends twice. The sending domain must be verified in Resend (SPF/DKIM DNS records) before production.
- Templates in `templates/emails/` (HTML + plain text), branded navy `#101C35` / amber `#FF941F`, with the order summary.

**Messages**
| Event | Buyer | Merchant |
|---|---|---|
| Order placed (paid) | SMS + email receipt | SMS + email with **only its own items** and the delivery details |
| Confirmed / shipped (or ready for pickup) / delivered (collected) | SMS | – |
| Cancelled | SMS + email | SMS |
| Payment failed | SMS with a link to retry | – |
| Password reset | email | – |

**Tests:** each template renders; tasks call the right sender with masked logging; Onfon error codes handled; Resend
called once per idempotency key; merchant emails contain only their items.

### 4.9 `adminapi` (staff only: `IsStaff` on every view; merchant-scoped access comes later)
- `GET /api/admin/dashboard/` →
  `{"tiles": {"revenue30", "orders30", "averageOrder", "customers"}, "revenueByDay": [{"date", "revenue", "orders"}] (14 days),
    "statusCounts": {...}, "toFulfil": 10, "recent": [Order × 6], "topProducts": [{"productId", "name", "image", "units", "revenue"} × 5]}`.
  Revenue = totals of paid, non-cancelled orders.
- `GET /api/admin/orders/?status=all|open|placed|confirmed|shipped|delivered|cancelled|awaiting_payment|payment_failed&q=&page=`
  (`open` = placed + confirmed; `q` matches number, name, email, phone) → paginated Orders + `counts` per tab.
- `GET /api/admin/orders/{number}/` → Order + `events` + `payments` (provider, status, receipt, failure reason).
  `PATCH /api/admin/orders/{number}/` `{status, note}`: allowed transitions only, else
  `{"status": ["An order that is shipped can't go back to confirmed."]}`. Triggers the buyer SMS.
- `GET /api/admin/products/?q=&category=&stock=low|out&page=` → `{id, slug, name, brand, category, categoryName, merchant,
  spec, price, compareAtPrice, stock, status, image}`; `PATCH /api/admin/products/{slug}/` `{name, spec, price,
  compareAtPrice, stock, status}` with the frontend form's rules.
- `POST /api/admin/products/bulk-delete/` and `POST /api/admin/categories/bulk-delete/` `{ids: [slug]}` (1 to 100) →
  `{deleted: [slug], failed: [{id, name, error}]}`. Same rules as deleting one: ordered products and categories that
  still have products stay and come back in `failed`; the rest are deleted.
- `GET /api/admin/customers/?q=&page=` → `{name, email, phone, registered, orders, spend, lastOrder}` (guests grouped by email).
- `GET /api/admin/merchants/` (built with the merchants app) gains `{products, live, orders, units, revenue}`.
- `GET/PUT /api/admin/settings/delivery/` (the delivery rates; fees ≥ 0, eta texts required; clears the public cache).
- **Tests:** buyer and anonymous get 403/401 on every endpoint; dashboard numbers from a known fixture.

### 4.10 `content` (home page)
- **HeroSlide** (`title`, `href`, image + alt, `sort_order`, `active`), **PromoBanner** (fields of the frontend's
  `PromoBanner` type), **Brand** (`name`, logo), **NewsPost** (`date`, `title`, `excerpt`, `background`, image).
- `GET /api/home/` → `{heroSlides, promoBanners, categoryTiles, bestSellers, brands, newsPosts}` matching the frontend's
  `src/lib/data.ts` shapes. Cached 5 minutes.
- `seed_content` loads the current home page content.

### 4.11 `promotions` (timed deals and coupons)
- **Deal** (`name`, `starts_at`, `ends_at`, `active`) with **DealItem**s (`variant`, `price`). While a deal runs, its price
  *is* the size's price everywhere: `price` / `compareAtPrice` in every product shape, and in orders. The lowest running
  deal wins, and one that isn't below the size's own price is ignored. Products and `storageOptions` carry
  `deal: {name, endsAt, regularPrice, regularCompareAtPrice} | null`, so an open page can go back to the usual price on time.
  `GET /api/products/?deals=true` (ending soonest first); `/api/home/` has `deals` (up to 8). Cached catalogue responses
  expire no later than the next deal's start or end.
- **Coupon** (`code`, `kind` `percent` | `fixed` | `free_delivery`, `value`, `max_discount`, `min_spend`, `starts_at`,
  `ends_at`, `usage_limit`, `per_customer`, `with_deals`, `active`). 0 means no limit. Items in a running deal don't count
  unless `with_deals`. An order always leaves at least Ksh 1 to pay.
- `POST /api/coupons/check/` `{code, items: [{productId, qty}]}` → `{code, kind, discount}`, or `{"coupon": ["…"]}`. For
  `free_delivery` the discount is 0 here: it equals the delivery fee, which isn't known yet. Throttled per IP
  (`THROTTLE_COUPON_CHECK`, default `40/min`).
- `POST /api/orders/` also takes `coupon` and `expectedTotal`. The server works out the discount itself; when its total isn't
  the one the buyer saw, nothing is placed and it answers `{"total": ["…"]}`. Orders keep `discount` and `couponCode`.
  Every order holds one of the coupon's uses, except cancelled ones and failed payments. VAT is worked out after the discount.
- `/api/admin/coupons/` and `/api/admin/deals/` (GET, POST; PATCH and DELETE on `{id}/`): administrators and marketing.

### 4.12 Pickup points and pay on delivery (`delivery`, `orders`, `payments`)
- **PickupPoint** (`name`, `operator`, `code`, `county`, `town`, `address`, `phone`, `hours`, `fee`, `eta`,
  `pay_on_collection`, `active`): a Bigstore shop, a Posta branch or any other partner's counter. Nothing depends on who
  runs it. `GET /api/pickup-points/` (active ones); `/api/admin/pickup-points/` (administrators), and
  `POST …/import/` `{points: [...]}` for a pasted list: adds or updates by operator + county + town + name, all or nothing.
- **PayOnDelivery** (one row: `enabled` false, `home_delivery` false, `max_total` 0 = no limit):
  `GET /api/settings/pay-on-delivery/`, `GET/PUT /api/admin/settings/pay-on-delivery/`.
- Checkout: `delivery.pickupPoint` is required once any point is active (before that, pickup is from "our store", free).
  `payment.method: "cod"`. Refusals come back on `pickupPoint` and `payment`. The point's details are copied to the order.
- A `cod` order starts at `placed` with `paid_at` empty and `toCollect` = total, so it isn't revenue yet. `delivered` needs
  `{status: "delivered", paidWith: cash|mpesa|card|postapay, receipt}` (no receipt for cash): that writes a `collected`
  Payment and sets `paid_at`. Not built yet: collection OTPs, a partner portal, settlement with the partner.

### 4.13 `alerts` (tell me when it's available, tell me if the price drops)
- **ProductAlert** (`variant`, `kind` stock|price, `email` or `phone`, `from_price`, `token`, `notified_at`). One waiting
  alert per person, product and kind; at most 30 waiting per person.
- `POST /api/alerts/` `{productId, kind, contact}` (anyone; 20 an hour per IP) answers `{token}`; null when that contact had
  asked already. `DELETE /api/alerts/{token}/` cancels. `GET /api/alerts/`: the signed-in buyer's.
- `GET /api/admin/alerts/` (marketing, administrators): how many wait per product, without contact details.
- **Beat, every 5 minutes** (`send_due_task`): stock alerts go out when the product can be bought; price alerts when it can
  be bought for less than `from_price`, timed deals included. One message, then the alert is over. SMS only from 8 am to
  8 pm Nairobi time. Needs Celery Beat running.

### 4.14 `reviews` (star ratings from people who bought the product)
- **Review** (`product`, `order`, `email`, `name` "Jane W.", `bought`, `rating` 1–5, `text`, `status`, `reply`). One per buyer
  (the order's email) and product; rating again replaces it. `Product.rating` and `review_count` count published ones only.
- `GET|POST /api/orders/{number}/reviews/` (opened like the order: owner, `?email=` or `?k=`; 30 posts an hour per IP), once
  the order is delivered. POST `{productId, rating, text}`. Stars alone are published at once; words wait for staff.
- `GET /api/products/{slug}/reviews/?stars=&sort=newest|highest|lowest&page=`: 6 a page, shared by the product's sizes.
- `GET /api/admin/reviews/?status=&q=`, `PATCH /api/admin/reviews/{id}/` `{status, reply}` (catalogue, administrators). Staff
  can't change a buyer's stars or words.
- **Beat, every hour** (`ask_due_task`, 9 am to 7 pm Nairobi): one email per order, 3 to 14 days after delivery.

---

## 5. Security checklist
- `IsStaff` on every admin view, with tests that buyers and anonymous users are refused.
- Buyers only see and change their own orders, addresses, cart and profile (object-level checks, 404 for others').
- Server-side totals only; `select_for_update` on stock; order creation in `transaction.atomic`; payments started after commit.
- An order becomes paid **only** through `payments.services.confirm_payment()` (SasaPay status API or Paystack verify),
  never from a callback body alone. Callbacks are idempotent and amounts are checked.
- Paystack webhooks: HMAC-SHA512 signature check on the raw body. SasaPay callback URL: long random path token.
- Throttle login, register, password reset, order creation and payment retries.
- CORS: only `FRONTEND_ORIGINS`. Prod: `DEBUG=False`, HSTS, secure cookies, `SECURE_PROXY_SSL_HEADER`.
- Secrets only from env; never log API keys, tokens or full phone numbers.
- Uploads: png/jpg/webp only, ≤ 5 MB, re-encoded with Pillow.

## 6. Environment variables (`.env.example`)
```
DJANGO_SECRET_KEY=
DJANGO_DEBUG=true
DJANGO_ALLOWED_HOSTS=localhost,api.bigstore.co.ke
DATABASE_URL=postgres://bigstore:bigstore@db:5432/bigstore
REDIS_URL=redis://redis:6379/0
API_BASE_URL=http://localhost:8000
FRONTEND_URL=http://localhost:3000
FRONTEND_ORIGINS=http://localhost:3000,https://bigstore.co.ke
COOKIE_DOMAIN=

PAYMENTS_BACKEND=fake            # fake | live
SASAPAY_BASE_URL=                # sandbox or production base URL from SasaPay's docs
SASAPAY_CLIENT_ID=
SASAPAY_CLIENT_SECRET=
SASAPAY_MERCHANT_CODE=
SASAPAY_MPESA_NETWORK_CODE=      # from SasaPay docs/support
SASAPAY_CALLBACK_TOKEN=          # long random string
PAYSTACK_SECRET_KEY=             # sk_test_… / sk_live_…
PAYSTACK_PUBLIC_KEY=             # pk_test_… (frontend only if ever needed)

SMS_BACKEND=console              # console | onfon
ONFON_API_KEY=
ONFON_CLIENT_ID=
ONFON_SENDER_ID=
ONFON_ACCESS_KEY=                # only if your Onfon account needs the header

EMAIL_BACKEND_NAME=console       # console | resend
RESEND_API_KEY=
RESEND_FROM=Bigstore <orders@bigstore.co.ke>
SUPPORT_EMAIL=support@bigstore.co.ke

AWS_STORAGE_BUCKET_NAME=
AWS_S3_ENDPOINT_URL=
CDN_BASE_URL=
```

## 7. Connecting the frontend (after the backend is done; for reference)
- Replace the functions marked `// Django:` in `src/lib/*.ts` with `fetch()` calls (`credentials: "include"`, CSRF header).
- Checkout: after `POST /api/orders/`, M-Pesa → show "Check your phone" and poll `GET /api/orders/{number}/` until
  `placed` or `payment_failed`; card → redirect to `payment.redirectUrl` (Paystack), and Paystack sends the buyer back to
  `/checkout/confirmation?order=…&reference=…`.
- Add `awaiting_payment` and `payment_failed` to the frontend's `OrderStatus` and status badges.

## 8. Don'ts
- Don't change the JSON shapes without telling me: the frontend depends on them.
- Don't call SasaPay, Paystack, Resend or Onfon from tests; use the fakes and `respx`.
- Don't store card numbers, PINs or tokens; Bigstore never receives card details (Paystack's hosted page does).
- Don't mark an order paid from anything but `confirm_payment()`.
- Don't put business rules in views; keep them in `services.py`.
- Don't add features beyond this spec; write ideas in `docs/ideas.md`.
- Don't move to the next app until I've reviewed the current one.

## References
- SasaPay C2B: https://developer.sasapay.app/docs/apis/c2b · Transaction status: https://docs.sasapay.app/docs/waas/transactionstatus/
- Paystack: https://paystack.com/docs/api/transaction/ · Webhooks: https://paystack.com/docs/payments/webhooks/
- Resend: https://resend.com/docs/api-reference/emails/send-email
- Onfon Media SMS: https://www.docs.onfonmedia.co.ke/rest/sms/
