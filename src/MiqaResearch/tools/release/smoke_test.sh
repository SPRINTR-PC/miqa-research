#!/usr/bin/env bash
# Startup checks on the built web and OCR images, before they are published.
#
#   SMOKE_DATABASE_URL=psql://user:pass@host:5432/db tools/release/smoke_test.sh <web-image> <ocr-image>
#
# The database must be a throwaway: the web image is migrated against it.
# SMOKE_NETWORK is the docker network the containers join (default: host).
set -euo pipefail

web_image=$1
ocr_image=$2
run_args=(
  --network "${SMOKE_NETWORK:-host}"
  -e MIRES_SECRET_KEY=smoke-test
  -e MIRES_ALLOWED_HOSTS=localhost
  -e "MIRES_DATABASE_URL=${SMOKE_DATABASE_URL:?}"
)

echo "== web: migrations apply"
docker run --rm "${run_args[@]}" "$web_image" python manage.py migrate --no-input

echo "== web: built manuals and viewer bundle are in the image"
docker run --rm "$web_image" sh -c 'ls documentation/builds/*/ static/js/viewer/ && test -n "$(ls static/js/viewer/)"'

echo "== web: default command serves the login page"
web=$(docker run -d "${run_args[@]}" "$web_image")
trap 'docker rm -f "$web" >/dev/null' EXIT
for attempt in $(seq 30); do
  if docker exec "$web" python -c \
    'import urllib.request as r; assert r.urlopen("http://localhost:8000/accounts/login/", timeout=10).status == 200'; then
    break
  fi 2>/dev/null
  if [ "$attempt" = 30 ]; then
    docker logs "$web"
    echo "web image did not serve the login page" >&2
    exit 1
  fi
  sleep 2
done

echo "== ocr: Tesseract with Swedish, OCR libraries, Celery app"
docker run --rm "${run_args[@]}" "$ocr_image" sh -euc '
  tesseract --list-langs | grep -x swe
  python -c "import cv2, pymupdf, pytesseract"
  celery -A MiqaResearch report >/dev/null
'
echo "Smoke test passed"
