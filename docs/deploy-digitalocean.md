# Deploying staging to DigitalOcean App Platform

Staging runs as **one App Platform app** at **https://staging.bigstore.co.ke**:

| Path | Goes to | From |
|---|---|---|
| `/api/...` | `api` service (Django) | `serenade18/BSBackend`, `backend/Dockerfile` |
| everything else | `web` service (Next.js) | `serenade18/bigstore-ecommerce` |

The store and the API share one address, so sign-in cookies work without any cross-domain setup.
The spec is in [`deploy/digitalocean/app.yaml`](../deploy/digitalocean/app.yaml).

## 1. Create a Space for images (once)

App Platform wipes a container's disk on every deploy, so uploaded images (products, logos) live in a
DigitalOcean Space.

1. **Spaces Object Storage → Create**: region **Frankfurt (fra1)**, name **`bigstore-media`**.
2. **API → Spaces Keys → Generate New Key**. Keep the key and secret for step 3.
3. Optional: enable the Space's **CDN**. If you do, use the CDN address for `NEXT_PUBLIC_IMAGE_CDN_URL`
   (web) and `CDN_BASE_URL` (api).

## 2. Create or update the app

The existing frontend component is a **Static Site**; it must become a **web service**, because the
store renders pages on a server (product pages refresh every 5 minutes, sign-in and admin pages render
on request). The spec does this.

- **With doctl:** `doctl apps create --spec deploy/digitalocean/app.yaml`
  (or `doctl apps update <app-id> --spec deploy/digitalocean/app.yaml` for the existing app).
- **In the dashboard:** open the app → **Settings → App Spec → Edit**, paste the file, save.

App Platform needs access to both GitHub repos (Settings → GitHub in your DigitalOcean account).

## 3. Fill in the secrets

In the app → **Settings → `api` component → Environment Variables**, replace each `CHANGE_ME`
and tick **Encrypt**:

| Variable | Value |
|---|---|
| `DJANGO_SECRET_KEY` | a long random string, e.g. `python3 -c "import secrets; print(secrets.token_urlsafe(50))"` |
| `ADMIN_SIGNUP_CODE` | the code staff enter at `/admin/signup` (another long random string) |
| `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` | the Spaces key from step 1 |

Then **Settings → `migrate` job**: set `DJANGO_SECRET_KEY` to the same value as the api's.

## 4. Point the domain at the app

App → **Settings → Domains** shows the DNS record to add for `staging.bigstore.co.ke`
(a CNAME to the app's `….ondigitalocean.app` address). Add it where `bigstore.co.ke` is registered.
App Platform issues the HTTPS certificate once the record resolves.

## 5. First deploy

1. Deploy. The `migrate` job runs the database migrations before the api starts.
2. Check **https://staging.bigstore.co.ke/api/health/** → `{"status": "ok", "db": true, "redis": null}`
   (`redis: null` means no Redis is configured; the API uses an in-memory cache).
3. Load the catalogue once: app → **Console** → `api` → run
   `python manage.py seed_catalog`, then `python manage.py seed_content` (the home page). They upload the
   images to the Space; safe to run again.
4. Open **https://staging.bigstore.co.ke/admin/signup** and create the first admin account with the
   `ADMIN_SIGNUP_CODE`.
5. Open the store and check a product page shows its image.

The home page's best sellers appear within 5 minutes of the first deploy: the build can't reach the
API, so the page is built without them and fills them in on the server.

## Later

- **Redis:** create a Managed Caching (Valkey) cluster, add it to the app, uncomment `REDIS_URL`, and add a
  worker (`celery -A bigstore worker`) and Beat (`celery -A bigstore beat`). Without Redis, SMS and email are
  sent from the web process (a little slower for the request that triggers them) and the payment sweeps
  (M-Pesa prompts with no callback, abandoned card payments) don't run.
- **SMS and email:** staging logs them (`SMS_BACKEND=console`, `EMAIL_BACKEND_NAME=console`): read them in
  the api's **Runtime Logs**. For real messages set `SMS_BACKEND=onfon` with the Onfon keys and sender ID,
  and `EMAIL_BACKEND_NAME=resend` with `RESEND_API_KEY` once `bigstore.co.ke` is verified in Resend
  (it gives you SPF/DKIM DNS records to add).
- **Production:** use a managed PostgreSQL cluster (`production: true`), the production domain, and
  real provider keys (SasaPay, Paystack, Resend, Onfon) as they are built.
- **Costs:** two `apps-s-1vcpu-1gb` services, a development database and a Space. Check current prices
  in the dashboard before deploying.
