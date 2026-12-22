#!/usr/bin/env bash
# Run the Lambda image the way Lambda does: read-only root, no /dev/shm, no network.
# Usage: scripts/smoke_image.sh IMAGE
set -euo pipefail
image=$1
work=$(mktemp -d)
uv run --frozen python scripts/sample_snapshots.py "$work/raw-bucket"
mkdir -p "$work/public-bucket"
chmod -R a+rwX "$work"

start() { # name handler
  docker run -d --name "$1" --read-only --ipc=none --memory 3008m --tmpfs /tmp:rw,size=1g \
    -v "$work:/buckets" -p 127.0.0.1:9000:8080 \
    -e REQTRAIL_RAW_STORE=/buckets/raw-bucket -e REQTRAIL_PUBLIC_STORE=/buckets/public-bucket \
    -e REQTRAIL_DUCKDB_MEMORY=2GB -e REQTRAIL_DBT_THREADS=2 "$image" "$2" >/dev/null
}
invoke() { # name payload
  curl -sS --retry 20 --retry-delay 1 --retry-all-errors --max-time 300 -d "$2" \
    http://127.0.0.1:9000/2015-03-31/functions/function/invocations || true
  echo
  docker logs "$1" 2>&1 | tail -n 40 >&2
  docker rm -f "$1" >/dev/null
}

start reqtrail-transform reqtrail.handlers.transform_handler
invoke reqtrail-transform '{}' | tee "$work/transform.json"
grep -q '"snapshot_days": 3' "$work/transform.json"

start reqtrail-api reqtrail.handlers.api_handler
invoke reqtrail-api '{"version":"2.0","routeKey":"$default","rawPath":"/companies/acme","rawQueryString":"","headers":{"host":"x"},"requestContext":{"http":{"method":"GET","path":"/companies/acme","protocol":"HTTP/1.1","sourceIp":"192.0.2.1","userAgent":"smoke"},"stage":"$default"},"isBase64Encoded":false}' | tee "$work/api.json"
grep -q '"statusCode": 200' "$work/api.json"
echo "image smoke test passed"
