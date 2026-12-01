# Bigstore Kenya: Django backend build spec

You are building the backend for **Bigstore Kenya** (bigstore.co.ke), a marketplace where
approved official brand stores (Samsung, Apple, TCL, Sony, Lenovo, Tecno, Redmi) sell
phones, tablets, TVs, laptops and accessories to buyers across Kenya.

The **frontend already exists** (Next.js 15, repo `serenade18/bigstore-ecommerce`, branch
`home-v4`). Today it runs on mock data stored in the browser, behind small functions marked
`// Django: <endpoint>`. Your API must return **exactly the JSON shapes in this document**
so those functions can be swapped for `fetch()` calls with no page changes. If the frontend
repo is available (e.g. `../bigstore-ecommerce`), read `src/lib/types.ts`, `src/lib/catalog.ts`,
`src/lib/checkout.ts`, `src/lib/auth.ts`, `src/lib/account.ts` and `src/lib/admin.ts` first.

Work milestone by milestone (section 12). After each milestone: run the tests, show me what
passed, and stop for review before starting the next.

---

## 1. Stack

| Piece | Choice |
|---|---|
| Language | Python 3.12 |
| Framework | Django 5.2 LTS + Django REST Framework 3.15+ |
| Database | PostgreSQL 16 |
| Cache, sessions, queue | Redis 7 |
| Background jobs | Celery 5 + Celery Beat (Redis broker) |
| Auth | `djangorestframework-simplejwt` (tokens in httpOnly cookies, see §5) |
| JSON casing | `djangorestframework-camel-case` (API speaks camelCase, Python stays snake_case) |
| API docs | `drf-spectacular` → `/api/schema/` and `/api/docs/` |
| Files | `django-storages` + S3-compatible bucket; local `MEDIA_ROOT` in dev |
| Images | Pillow (store width and height on upload) |
| CORS | `django-cors-headers` |
| Config | `django-environ`, everything secret from env vars |
| Tests | `pytest`, `pytest-django`, `factory_boy`, `responses` (mock Daraja/HTTP) |
| Lint/format | `ruff` |
| Local run | `docker compose` with web, worker, beat, postgres, redis |

Project name `bigstore`, API host `api.bigstore.co.ke`, all endpoints under `/api/`.

## 2. Project layout

```
backend/
  manage.py
  bigstore/            settings (base, dev, prod), urls, celery.py
  apps/
    accounts/          User (custom), Address, auth views
    catalog/           Category, Product, ProductVariant, ProductColour, ProductImage
    merchants/         Merchant
    cart/              CartItem
    orders/            Order, OrderItem, status machine, numbering
    payments/          Payment, M-Pesa (Daraja) client, card gateway interface
    settings_app/      DeliveryRate (singleton), delivery quote
    notifications/     SMS + email senders, Celery tasks
    content/           HeroSlide, PromoBanner, Brand, NewsPost (home page)
    adminapi/          staff-only endpoints (dashboard, orders, products, customers, merchants)
  fixtures/            seed JSON
  docker-compose.yml, Dockerfile, .env.example, pyproject.toml
```

## 3. Conventions (apply everywhere)

- **Money:** integer Kenyan shillings (`PositiveIntegerField`). No decimals, no floats. `0` price means "coming soon".
- **Phone numbers:** always stored as `2547XXXXXXXX` or `2541XXXXXXXX` (12 digits). One shared
  `normalize_phone(value) -> str | None` accepts `0712 345 678`, `0110…`, `712…`, `+254 7…`,
  `2547…` (spaces, dashes, brackets allowed). Same regex as the frontend: `^(?:\+?254|0)?([17]\d{8})$`.
- **Emails:** stored lowercase, unique.
- **JSON keys:** camelCase in and out (camel-case renderer and parser).
- **Dates:** ISO 8601 with timezone. `TIME_ZONE = "Africa/Nairobi"`, `USE_TZ = True`.
- **Errors:** DRF default shape: `{"field": ["message"]}` for validation, `{"detail": "..."}` otherwise.
  Messages are plain sentences a buyer can act on ("Enter a Kenyan mobile number, like 0712 345 678.").
- **Pagination:** page-number, `?page=`, default 15, `{count, next, previous, results}`, but only on
  admin lists and `/api/orders/`. Catalogue lists are small: return plain arrays.
- **Images** in responses are always `{"src", "width", "height", "alt"}` (the frontend's `ImageAsset`),
  `src` an absolute URL.
- **Slugs** are stable and match the frontend's (`galaxy-s25-ultra-256`, `tcl-55c645`, …).
- Never trust prices, totals or delivery fees sent by the client. Recompute everything on the server.

## 4. Data model

Arrows mean "belongs to" (foreign key). All models get `created_at` / `updated_at`.

### catalog
**Category**: `slug` (unique), `name` ("Smartphones"), `title` ("Smartphones & Mobile Phones"),
`description`, `banner` (image + `banner_alt`), `option_label` (blank allowed: "Storage", "Screen size"),
`sort_order`.
**CategoryGroup**: `category →`, `key` ("fold"), `label` ("Foldables"), `sort_order`. The API adds
`{"id": "all", "label": "All phones"}` first (label stored on Category as `all_label`).
**CategoryHeroImage**: `category →`, image, `sort_order` (cut-outs for the phone layout).

**Product** (a model family, e.g. "Samsung Galaxy S25 Ultra"): `name`, `brand`, `category →`,
`merchant →`, `group_key` (blank or one of the category's group keys), `specs` (JSON list of
`{label, value}`), `in_the_box` (JSON list of strings), `warranty` (default "1-year manufacturer warranty"),
`watermark` (blank = brand in capitals), `status` (`active` | `hidden` | `coming_soon`),
`best_seller` (bool), `sort_order`.
**ProductVariant** (what is actually sold and put in a cart; one card per variant in listings):
`product →`, `slug` (unique), `sku` (unique), `name` (full display name, e.g.
"Samsung Galaxy S25 Ultra 256GB"), `storage` (blank or "256GB"), `option` (blank or '55"'),
`spec` (card line, "256GB · 12GB RAM"), `price`, `compare_at_price` (nullable, must be > price),
`stock` (int ≥ 0), `image` (primary cut-out), `image_alt`, `listed` (bool, default true), `sort_order`.
**ProductColour**: `product →`, `name` ("Titanium Black"), `hex`, `sort_order`.

### merchants
**Merchant**: `name` (unique, "Samsung Official Store"), `brand`, `logo`, `status`
(`approved` | `paused`), `contact_email`, `contact_phone`, `mpesa_till` (blank), `staff` (M2M → User).

### accounts
**User** (custom `AbstractBaseUser` + `PermissionsMixin`, set `AUTH_USER_MODEL` before the first
migration): `email` (unique, USERNAME_FIELD), `phone` (unique, normalized), `first_name`,
`last_name`, `is_staff`, `is_active`, `date_joined`, `marketing_opt_in`.
API id is a public string: use `public_id = "u_" + shortuuid` and never expose the integer pk.
**Address**: `user →`, `label`, `name` (receiver), `phone`, `county` (one of the 47 counties, choices),
`town`, `address`, `notes` (blank), `is_default`. Exactly one default per user (enforce in the service
layer: the first address is default; deleting the default promotes the next).

### cart
**CartItem**: `user →`, `variant →`, `variant_label` (colour/storage text, blank allowed), `qty` (1–5),
unique on (`user`, `variant`, `variant_label`).

### orders
**Order**: `number` (unique, `BS-YYMMDD-NNNN`, NNNN random 4 digits, retry on clash), `user →`
(nullable: guests can check out), contact `name` / `email` / `phone`, `delivery_method`
(`delivery` | `pickup`), address copy (`county`, `town`, `address`, `notes`), `delivery_eta` (text),
`subtotal`, `savings`, `delivery_fee`, `total`, `status`, `payment_method` (`mpesa` | `card`),
`placed_at`, `paid_at` (nullable), `cancelled_reason` (blank).
**OrderItem**: `order →`, `variant →` (PROTECT), `merchant →`, copies of `name`, `variant_label`,
`price`, `compare_at_price`, `image_url`; `qty`; `fulfilment_status` (per merchant: `pending` |
`confirmed` | `shipped` | `delivered` | `cancelled`).

**Order status machine** (enforce in one function, `orders.services.transition(order, to, by)`):

```
awaiting_payment ─► placed ─► confirmed ─► shipped ─► delivered
       │               │           │           │
       ▼               └───────────┴───────────┴─► cancelled
 payment_failed ─► (buyer retries payment) ─► awaiting_payment
```

- `awaiting_payment`: created, waiting for M-Pesa/card. Stock is **reserved** (decremented).
- `payment_failed`: payment failed, cancelled or timed out. Stock released. Buyer can retry.
- `placed`: paid. Merchants are notified.
- `shipped` means "ready for pickup" when `delivery_method = pickup`; `delivered` means "collected".
- Every transition writes an **OrderEvent** (`order →`, `from_status`, `to_status`, `by` (user or "system"), `note`, `at`).
- Cancelling a paid order flags it for refund (`refund_due = True`); refunds are manual for now.
- NOTE for the frontend: it currently has `placed | confirmed | shipped | delivered | cancelled`;
  `awaiting_payment` and `payment_failed` are new and the frontend will add them.

### payments
**Payment**: `order →`, `method`, `amount`, `status` (`pending` | `succeeded` | `failed` | `cancelled`),
`phone` (M-Pesa), `merchant_request_id`, `checkout_request_id` (unique, nullable),
`mpesa_receipt` (unique, nullable), `gateway_reference` (card), `raw_request`, `raw_callback`
(JSON), `failure_reason`, `created_at`, `completed_at`. An order can have several attempts.

### settings_app
**DeliveryRate** (singleton row; `get_solo()` pattern): `nairobi_fee` (300), `nairobi_eta`
("1–2 business days"), `other_fee` (600), `other_eta` ("2–4 business days"), `pickup_eta`
("Ready in 1 business day"), `free_over` (0 = never). These defaults are PLACEHOLDERS: Bigstore will
set real values in the admin.

### content (home page; milestone 7)
**HeroSlide** (`title`, `href`, image + alt, `sort_order`, `active`), **PromoBanner** (fields of the
frontend `PromoBanner` type), **Brand** (`name`, logo), **NewsPost** (`date`, `title`, `excerpt`,
`background`, image).

## 5. Auth

- `POST /api/auth/register/`: `{firstName, lastName, email, phone, password, acceptedTerms, marketingOptIn}`.
  Validation (same as frontend): both names required; valid email; valid Kenyan phone; password ≥ 8
  characters with a letter and a number (add Django's common-password validator); `acceptedTerms` must be true.
  Duplicate email → `{"email": ["An account with this email already exists. Sign in instead."]}`;
  duplicate phone → `{"phone": ["This number is already linked to an account. Sign in instead."]}`.
  Returns `201 {user}` and signs the buyer in.
- `POST /api/auth/login/`: `{identifier, password, remember}`. `identifier` is an email OR a phone
  number in any accepted format. On failure always the same message, whichever was wrong:
  `{"detail": "That email or phone number and password don't match. Check them and try again."}`.
  Throttle: 5 attempts per minute per IP and per identifier.
- **Tokens:** the login/register response sets two httpOnly, Secure, SameSite=Lax cookies on
  `.bigstore.co.ke`: `access` (15 min) and `refresh` (`remember` ? 30 days : session cookie). A cookie
  authentication class reads `access` (also accept `Authorization: Bearer` for tools). Unsafe methods
  require the `X-CSRFToken` header (double-submit cookie `csrftoken`) when authenticated by cookie.
- `POST /api/auth/refresh/` (rotates refresh, blacklists the old one), `POST /api/auth/logout/`.
- `GET /api/auth/me/` → `{user}`; `PATCH /api/auth/me/` `{firstName, lastName, email, phone}` with the
  same duplicate checks ("Another account already uses this email.").
- `POST /api/auth/password/change/` `{currentPassword, newPassword}`. Wrong current →
  `{"currentPassword": ["That isn't your current password."]}`; same as current → error on `newPassword`.
- `POST /api/auth/password-reset/` `{email}` → always `204` (never reveals whether the account
  exists); emails a link `https://bigstore.co.ke/reset-password?uid=…&token=…` (Django's token generator).
  `POST /api/auth/password-reset/confirm/` `{uid, token, newPassword}`.

User JSON (matches frontend `User`):
```json
{ "id": "u_8fK2pQ", "firstName": "Jane", "lastName": "Wanjiku", "email": "jane@example.com", "phone": "254712345678" }
```

## 6. Public API (shop)

### Catalogue
`GET /api/categories/` → list; `GET /api/categories/{slug}/` → one (frontend `Category`):
```json
{
  "slug": "tablets", "name": "Tablets", "title": "Tablets",
  "description": "iPad and Galaxy Tab models with storage, Wi-Fi or cellular options, …",
  "banner": { "src": "https://cdn…/category-tablets.png", "width": 2740, "height": 880, "alt": "Category: Tablets. …" },
  "heroImages": [ { "src": "…", "width": 330, "height": 412, "alt": "" } ],
  "groups": [ { "id": "all", "label": "All tablets" }, { "id": "ipad", "label": "iPad" } ],
  "optionLabel": "Storage"
}
```

`GET /api/products/?category={slug}` (also `?best_seller=true`, `?slugs=a,b,c`): listed variants of
`active` and `coming_soon` products, ordered by `sort_order`. Each item (frontend `Product`;
`id` is the **variant** id, used by the cart):
```json
{
  "id": 1, "slug": "galaxy-s25-ultra-256", "name": "Samsung Galaxy S25 Ultra 256GB", "brand": "Samsung",
  "price": 120000, "compareAtPrice": 130000,
  "image": { "src": "…/galaxy-s25-ultra.png", "width": 473, "height": 473, "alt": "Samsung Galaxy S25 Ultra" },
  "category": "smartphones", "spec": "256GB · 12GB RAM", "storage": "256GB", "option": null,
  "group": "new", "merchant": "Samsung Official Store", "comingSoon": false, "inStock": true
}
```
`comingSoon` products have `price: 0` and cannot be added to a cart or ordered.

`GET /api/products/{slug}/` → `Product` fields plus (frontend `ProductDetail`):
```json
{
  "storageOptions": [
    { "label": "256GB", "price": 120000, "compareAtPrice": 130000, "slug": "galaxy-s25-ultra-256" },
    { "label": "512GB", "price": 130000, "compareAtPrice": 140000, "slug": "galaxy-s25-ultra-512" }
  ],
  "colours": [ { "name": "Titanium Silverblue", "hex": "#B7C3D6" } ],
  "specs": [ { "label": "Display", "value": "6.9\" Dynamic AMOLED 2X, 120Hz" }, { "label": "Storage", "value": "256GB" } ],
  "inTheBox": ["Galaxy S25 Ultra", "S Pen (built in)"],
  "warranty": "1-year manufacturer warranty",
  "watermark": "ULTRA",
  "related": [ /* up to 4 Product items: hand-picked list if set, else same category */ ]
}
```
`storageOptions` = the product's listed variants (one entry with label `storage or "Standard"` if only one).
Specs: if the product has full `specs`, insert a `Storage` row after `Memory`; always end with
`Warranty: 1-year manufacturer`. 404 for hidden products and unknown slugs.

### Delivery settings
`GET /api/settings/delivery/` (public, cached 5 min) → frontend `DeliveryRates`:
```json
{ "nairobiFee": 300, "nairobiEta": "1–2 business days", "otherFee": 600, "otherEta": "2–4 business days", "pickupEta": "Ready in 1 business day", "freeOver": 0 }
```
Quote rule (implement once in `settings_app.services.quote(method, county, merchant_count, subtotal)`,
identical to the frontend): pickup → fee 0, `pickupEta`. Delivery → if `freeOver > 0 and subtotal >= freeOver`
fee 0, else (`nairobiFee` if county == "Nairobi" else `otherFee`) × number of distinct merchants in the order
(each merchant ships separately); eta from the same zone. Expose `POST /api/delivery/quote/` with
`{method, county, items:[{productId, qty}]}` → `{fee, eta}`.

### Cart (signed-in buyers; guests keep the cart in the browser)
- `GET /api/cart/` → `[{ "key": "1|256GB · Titanium Black", "productId": 1, "variant": "256GB · Titanium Black", "qty": 1 }]`
- `PUT /api/cart/` replaces the whole cart with that list (the frontend saves after every change).
- `POST /api/cart/merge/` with the guest's lines right after sign-in: add quantities, cap each at 5,
  drop unknown or coming-soon products.

### Addresses (signed-in)
`GET/POST /api/addresses/`, `PATCH/DELETE /api/addresses/{id}/`, `POST /api/addresses/{id}/default/`.
JSON (frontend `Address`): `{id, label, name, phone, county, town, address, notes, isDefault}`; create
takes `makeDefault`. List: default first. Validation messages as in the frontend (`src/lib/account.ts`).

### Orders and checkout
`POST /api/orders/` (guest or signed-in):
```json
{
  "items": [ { "productId": 24, "qty": 1, "variant": "" } ],
  "contact": { "name": "Jane Wanjiku", "email": "jane@example.com", "phone": "0712 345 678" },
  "delivery": { "method": "delivery", "county": "Nairobi", "town": "Kilimani", "address": "Argwings Kodhek Rd, Apt 5B", "notes": "" },
  "payment": { "method": "mpesa", "phone": "0712 345 678" },
  "saveAddress": true
}
```
In one DB transaction: validate (same rules and messages as `validateCheckout` in the frontend); lock
the variants with `select_for_update()`; reject coming-soon, hidden or out-of-stock items
(`{"items": ["Samsung Galaxy Tab S10 Ultra has only 1 left."]}`); copy name/price/image onto each
OrderItem; compute subtotal, savings (`Σ (compareAt − price) × qty` where on sale), delivery fee via
`quote()`, total; reserve stock; create the order as `awaiting_payment`; attach `user` if signed in;
save the address if asked and new. Then start payment (§7) **after commit**. Respond `201` with the
Order JSON plus `"payment": {"method": "mpesa", "status": "pending", "phone": "254712345678"}`.

Order JSON (frontend `Order`, minus the demo-only fields):
```json
{
  "number": "BS-261201-4795", "placedAt": "2026-12-01T18:42:10+03:00", "status": "awaiting_payment",
  "items": [ { "productId": 24, "name": "TCL 75C645 75\" 4K QLED", "variant": "", "qty": 1, "price": 196800, "merchant": "TCL Official Store", "image": "https://cdn…/tcl-75c645.png" } ],
  "subtotal": 196800, "savings": 0, "deliveryFee": 300, "total": 197100,
  "contact": { "name": "Jane Wanjiku", "phone": "254712345678", "email": "jane@example.com" },
  "delivery": { "method": "delivery", "county": "Nairobi", "town": "Kilimani", "address": "Argwings Kodhek Rd, Apt 5B", "notes": "", "eta": "1–2 business days" },
  "payment": { "method": "mpesa", "phone": "254712345678", "status": "pending", "mpesaReceipt": null },
  "timeline": [ { "status": "awaiting_payment", "at": "2026-12-01T18:42:10+03:00" } ]
}
```
- `GET /api/orders/` (signed-in): the buyer's orders, newest first, paginated; `?status=open|done`.
- `GET /api/orders/{number}/`: owner only; guests may read their order with `?email=` matching the contact email
  (the checkout page polls this every 3 s, up to 90 s, while `awaiting_payment`).
- `POST /api/orders/{number}/pay/`: retry payment for `payment_failed` (optionally a new M-Pesa phone).
- `POST /api/orders/{number}/cancel/`: buyer may cancel while `awaiting_payment` or `placed`.

## 7. Payments

### M-Pesa (Safaricom Daraja, STK push / Lipa na M-Pesa Online)
Client in `payments/mpesa.py`, base URL from env (`https://sandbox.safaricom.co.ke` in dev,
`https://api.safaricom.co.ke` in prod).
1. **Token:** `GET /oauth/v1/generate?grant_type=client_credentials` with Basic auth (consumer key:secret).
   Cache in Redis for 55 minutes.
2. **STK push:** `POST /mpesa/stkpush/v1/processrequest`:
   `BusinessShortCode`, `Password` = base64(shortcode + passkey + timestamp), `Timestamp` (`YYYYMMDDHHmmss`,
   Nairobi time), `TransactionType` = `CustomerPayBillOnline` (or `CustomerBuyGoodsOnline` for a till),
   `Amount` (order total, integer), `PartyA` and `PhoneNumber` = buyer's `2547…`, `PartyB` = shortcode,
   `CallBackURL` = `https://api.bigstore.co.ke/api/payments/mpesa/callback/<MPESA_CALLBACK_TOKEN>/`,
   `AccountReference` = order number without dashes (12 chars max, e.g. `BS2612014795`),
   `TransactionDesc` = "Bigstore order". Save `MerchantRequestID` and `CheckoutRequestID` on a new Payment.
   A non-zero `ResponseCode` → Payment `failed`, order `payment_failed`, show the buyer the reason.
3. **Callback** `POST /api/payments/mpesa/callback/<token>/` (no auth, CSRF-exempt; reject a wrong token
   with 404; optionally allowlist Safaricom IPs at the proxy). Body `Body.stkCallback`:
   `MerchantRequestID`, `CheckoutRequestID`, `ResultCode`, `ResultDesc`, and when successful
   `CallbackMetadata.Item[]` with `Amount`, `MpesaReceiptNumber`, `TransactionDate`, `PhoneNumber`.
   - Find the Payment by `CheckoutRequestID`. Unknown → log and accept.
   - **Idempotent:** if the payment is already final, do nothing.
   - `ResultCode == 0` and `Amount == order.total` → Payment `succeeded` (save receipt), order
     `awaiting_payment → placed`, `paid_at` now, queue notifications.
   - `ResultCode == 0` but amount mismatch → Payment `failed` with reason, alert staff, do not mark paid.
   - Any other code (1032 = cancelled by user, 1037 = timeout, 2001 = wrong PIN, …) → Payment `failed`/`cancelled`,
     order `payment_failed`, release stock.
   - Always reply `{"ResultCode": 0, "ResultDesc": "Accepted"}` with HTTP 200.
   - Store the raw body on the Payment.
4. **No callback:** a Celery Beat task every minute queries pending payments older than 60 s with
   `POST /mpesa/stkpushquery/v1/query` and applies the same result logic. Pending for 10 minutes → `payment_failed`.

### Card payments
Define a `CardGateway` interface: `create_payment(order) -> redirect_url, reference` and
`handle_result(request) -> (reference, succeeded, raw)`. Ship a `FakeGateway` (dev/tests; its "hosted page"
is a Django view with Pay / Fail buttons) and a stub `PesapalGateway` with the method signatures and TODOs.
Bigstore never receives or stores card numbers. Card checkout response includes `"payment": {"redirectUrl": …}`.

## 8. Notifications (Celery)
Tasks in `notifications/tasks.py`, retried 3 times with backoff:
- order placed → buyer SMS + email receipt; each merchant SMS/email with **only their items**;
- status change to confirmed / shipped (or ready for pickup) / delivered / cancelled → buyer SMS;
- payment failed → buyer SMS with a link to retry;
- password reset email.
SMS behind an `SmsSender` interface: `ConsoleSms` (dev), `AfricasTalkingSms` (prod). Email via Django's
email backend (console in dev). Keep messages short and plain: "Bigstore: Order BS-261201-4795 is on its way. Arrives in 1–2 business days."

## 9. Staff API (`/api/admin/`, permission: `is_staff`; merchant-scoped access comes later)

- `GET /api/admin/dashboard/` →
  `{ "tiles": {"revenue30": 0, "orders30": 0, "averageOrder": 0, "customers": 0},
     "revenueByDay": [{"date": "2026-11-18", "revenue": 0, "orders": 0}, … 14 days],
     "statusCounts": {"placed": 8, "confirmed": 2, "shipped": 5, "delivered": 47, "cancelled": 3},
     "toFulfil": 10, "recent": [Order, … 6], "topProducts": [{"productId", "name", "image", "units", "revenue"}, … 5] }`
  Revenue = sum of `total` for paid, non-cancelled orders.
- `GET /api/admin/orders/?status=all|open|placed|confirmed|shipped|delivered|cancelled|awaiting_payment|payment_failed&q=&page=`
  (`open` = placed + confirmed; `q` matches number, name, email, phone) → paginated Orders with `counts` per tab.
- `GET /api/admin/orders/{number}/` → Order + `events`.
  `PATCH /api/admin/orders/{number}/` `{status, note}`: only allowed transitions (§4), else
  `400 {"status": ["An order that is shipped can't go back to confirmed."]}`. Buyer sees the change in `/api/orders/`.
- `GET /api/admin/products/?q=&category=&stock=low|out&page=` → variants with
  `{id, slug, name, brand, category, categoryName, merchant, spec, price, compareAtPrice, stock, status, image}`
  (`low` = 1–5 in stock and active).
  `PATCH /api/admin/products/{slug}/` `{name, spec, price, compareAtPrice, stock, status}`: same validation as the
  frontend form (`compareAtPrice` must be higher than `price` or null; price > 0 unless coming soon; stock ≥ 0).
- `GET /api/admin/customers/?q=&page=` → `{name, email, phone, registered, orders, spend, lastOrder}`
  (guests grouped by email).
- `GET /api/admin/merchants/` → `{name, brand, logo, status, products, live, orders, units, revenue}`.
- `GET/PUT /api/admin/settings/delivery/`: the `DeliveryRates` object; fees ≥ 0, eta texts required.
  Clears the public cache.
- Also register every model in **Django admin** (`/django-admin/`, staff only) as the fallback back office,
  with list filters and search.

## 10. Security checklist
- Staff endpoints: `IsAdminUser` on every view, plus tests that a buyer and an anonymous user get 403/401.
- Buyers can only read and change their own orders, addresses, cart and profile (object-level checks + tests).
- Server-side totals only; `select_for_update` on stock; all order creation in `transaction.atomic`.
- Throttle login, register, password reset and order creation. CORS: only the frontend origins.
- Secrets only from env; `DEBUG=False`, HSTS, secure cookies and `SECURE_PROXY_SSL_HEADER` in prod.
- The M-Pesa callback path token is a long random secret; callbacks are idempotent; amounts are checked.
- Never log full card or M-Pesa PINs (we never receive them anyway); mask phone numbers in logs (`2547****678`).
- Uploaded images: allow png/jpg/webp only, max 5 MB, re-encode with Pillow.

## 11. Seed data
`python manage.py seed_catalog` loads `fixtures/catalog.json`: the 5 categories, 7 merchants, and all
44 products with real prices, specs, groups and images from the frontend's `src/lib/catalog.ts`
(transcribe it; image files are in the frontend's `public/images/`). Include the S25 Ultra's full specs,
colours and hand-picked related products, and the storage variants (S25 Ultra 256/512, Tab A9+ 64/128,
iPad Air M2 128/256). `python manage.py seed_demo` (dev only) creates a staff user, a buyer and some orders
across all statuses. Never generate fake data in production.

## 12. Milestones (stop for review after each)

1. **Skeleton:** project, settings split, Docker Compose (web, worker, beat, postgres, redis), custom User,
   camelCase, drf-spectacular, health check `GET /api/health/`, ruff + pytest running in CI-ready form.
2. **Catalogue:** models, admin, seed command, category and product endpoints matching §6 exactly.
   Tests compare responses against the JSON examples.
3. **Accounts:** register, login (email or phone), cookies + refresh + logout, me, password change and reset,
   addresses. Tests for every validation message and for throttling.
4. **Cart + delivery:** cart endpoints and merge, delivery settings and quote. Tests for the fee rule
   (per merchant, Nairobi vs other, free threshold, pickup).
5. **Orders + M-Pesa:** order creation, stock reservation, status machine, Daraja client (sandbox),
   callback, status query task, retry, cancel. Tests with mocked Daraja for success, cancel (1032),
   timeout (no callback → query), duplicate callback, amount mismatch.
6. **Notifications + staff API:** Celery tasks, dashboard, orders, products, customers, merchants, settings.
   Permission tests for every staff endpoint.
7. **Content:** home page endpoint `GET /api/home/` (hero slides, promo banners, category tiles,
   best sellers, brands, news) + card gateway interface with the fake gateway.

Acceptance for every milestone: `ruff check` clean, all tests pass, the OpenAPI schema builds, and
`docker compose up` starts with a seeded catalogue.

## 13. Environment variables (`.env.example`)
```
DJANGO_SECRET_KEY=
DJANGO_DEBUG=true
DJANGO_ALLOWED_HOSTS=localhost,api.bigstore.co.ke
DATABASE_URL=postgres://bigstore:bigstore@db:5432/bigstore
REDIS_URL=redis://redis:6379/0
FRONTEND_ORIGINS=http://localhost:3000,https://bigstore.co.ke
COOKIE_DOMAIN=
MPESA_ENV=sandbox
MPESA_CONSUMER_KEY=
MPESA_CONSUMER_SECRET=
MPESA_SHORTCODE=174379
MPESA_PASSKEY=
MPESA_TRANSACTION_TYPE=CustomerPayBillOnline
MPESA_CALLBACK_BASE=https://api.bigstore.co.ke
MPESA_CALLBACK_TOKEN=
CARD_GATEWAY=fake
SMS_BACKEND=console
AFRICASTALKING_USERNAME=
AFRICASTALKING_API_KEY=
EMAIL_URL=consolemail://
AWS_STORAGE_BUCKET_NAME=
AWS_S3_ENDPOINT_URL=
CDN_BASE_URL=
```

## 14. Don'ts
- Don't change the JSON shapes above without saying so: the frontend depends on them.
- Don't store passwords, tokens, PINs or card numbers anywhere but Django's hashed password field.
- Don't mark an order paid from anything except a verified payment result (callback or status query).
- Don't put business rules in views: keep them in `services.py` per app so they're testable.
- Don't add features not listed here; note ideas in `docs/ideas.md` instead.
