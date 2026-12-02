# Storefront build

`dist/` holds the Next.js storefront (repo `bigstore-ecommerce`) built as a standalone Node server. It isn't
committed: build it from the frontend repo.

## Build

```sh
cd ../bigstore-ecommerce
NEXT_PUBLIC_API_URL=https://api.bigstore.co.ke npm run build:backend   # the API the site will call
```

- `NEXT_PUBLIC_API_URL` is baked into the build. Without it, the frontend's `.env.local` / `.env` value is used
  (`http://localhost:8000` locally). `BUILD_INFO.json` records the build time and commit.
- The build calls the API to pre-render the home, category and product pages, so the API should be running.
  If it isn't, those pages start empty and fill in on their first 5-minute refresh.
- `BACKEND_FRONTEND_DIR` changes the destination (default `../BSBackend/frontend/dist`).

## Run

```sh
frontend/run.sh                 # http://0.0.0.0:3000
PORT=3100 frontend/run.sh
```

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
