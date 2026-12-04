# Storefront build

`dist/` holds the Next.js storefront (repo `bigstore-ecommerce`) built as a standalone Node server. It is
committed, so this repo runs the site without the frontend repo: rebuild it from the frontend repo after every
frontend change and commit it with the commit `BUILD_INFO.json` names. Its runtime cache
(`dist/.next-standalone/cache/`) stays out of git.

## Build

```sh
cd ../bigstore-ecommerce
NEXT_PUBLIC_API_URL= npm run build:backend   # same address as the API (staging.bigstore.co.ke/api/…)
```

- `NEXT_PUBLIC_API_URL` is the API as the browser reaches it, baked into the build. Set it empty when the site
  and the API share one address: the browser then calls `/api/…` on the site it is on, so one build works on
  any domain. Unset, the frontend's `.env.local` / `.env` value is used (`http://localhost:8000` locally).
  `BUILD_INFO.json` records the build time and commit.
- The build calls the API to pre-render the home, category and product pages, so the API should be running.
  If it isn't, those pages start empty and fill in on their first 5-minute refresh.
- `BACKEND_FRONTEND_DIR` changes the destination (default `../BSBackend/frontend/dist`).

## Run with Django (one address)

```sh
python manage.py runsite        # http://127.0.0.1:8000/ is the store, /api/ the API
```

`runsite` starts `dist/server.js` on `STOREFRONT_URL` (development default `http://127.0.0.1:3001`) and then
`runserver`. Django passes every path that isn't `/api/` or `/media/` to the store (`apps/core/storefront.py`),
so build it with `NEXT_PUBLIC_API_URL=` (empty) and the browser calls the API on the same address. Plain
`runserver` does the same if the store is already running. Leave `STOREFRONT_URL` empty where a proxy in front
routes the paths itself (staging).

## Run on its own

```sh
API_INTERNAL_URL=http://127.0.0.1:8000 frontend/run.sh   # http://0.0.0.0:3000
PORT=3100 frontend/run.sh
```

`API_INTERNAL_URL` is how the Node server reaches Django directly when it renders pages (read at start-up, so
no rebuild to change it). Without it the server uses `NEXT_PUBLIC_API_URL`, then `http://localhost:8000`.

Needs Node 18.18 or newer (built with Node 22). The server needs no `npm install`: `dist/node_modules` has
what it uses.

## Static files

The Node server serves them itself; Django isn't involved:

| URL | From | Caching |
|---|---|---|
| `/_next/static/…` | `dist/.next-standalone/static/` (hashed CSS/JS) | `public, max-age=31536000, immutable` |
| `/images/…`, `/favicon.ico`, … | `dist/public/` | Next.js defaults |
| `/_next/image?url=…` | resized on request (sharp) from `public/` or the API's `/media/` | cached in `dist/.next-standalone/cache/` |

Pages refresh from the API every 5 minutes, so admin edits appear without a rebuild. The process needs write
access to `dist/.next-standalone/cache/` for that cache and the image cache.
