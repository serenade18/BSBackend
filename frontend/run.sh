#!/bin/sh
# Start the built storefront (frontend/dist, made by `npm run build:backend` in bigstore-ecommerce).
# It serves its own static files: /_next/static/ (hashed CSS/JS, cached a year) and everything in public/.
#   PORT      port to listen on (default 3000)
#   HOSTNAME  address to bind (default 0.0.0.0)
#   API_INTERNAL_URL  how this server reaches Django (default: the build's NEXT_PUBLIC_API_URL, else localhost:8000)
set -e
cd "$(dirname "$0")/dist"
if [ ! -f server.js ]; then
  echo "No build in frontend/dist. In bigstore-ecommerce run: npm run build:backend" >&2
  exit 1
fi
export PORT="${PORT:-3000}" HOSTNAME="${HOSTNAME:-0.0.0.0}" NODE_ENV=production
exec node server.js
