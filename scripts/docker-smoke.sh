#!/usr/bin/env bash
# Container smoke test for agent-html-drop (design §15.7).
#
# Requires docker. Builds (or pulls) the image and exercises:
#   - public health / file reads
#   - management password auth and opaque session cookie
#   - raw PUT + Content-SHA256, overwrite, rejection and rollback
#   - the agent client against the real container
#   - cookie + CSRF annotation and HTML deletion
#   - data and session survival across restart
#   - password rotation invalidating old credentials
#
# Run modes:
#   bash scripts/docker-smoke.sh              # build local image
#   SMOKE_IMAGE=ghcr.io/...:tag bash ...      # pull specified image
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
IMG="${SMOKE_IMAGE:-ahd-smoke:latest}"
HOST_PORT=18765
CID=ahd-smoke
SMOKE_PASSWORD='smoke-password-$0123456789abcdef'
SMOKE_PASSWORD_NEW='rotated-password-$fedcba9876543210'
BASE_URL="http://127.0.0.1:${HOST_PORT}"
DATA_DIR="$(mktemp -d)"
WORK_DIR="$(mktemp -d)"
COOKIE_JAR="${WORK_DIR}/cookies.txt"
COOKIE_HEADERS="${WORK_DIR}/auth.headers"

cleanup() {
  docker rm -f "$CID" >/dev/null 2>&1 || true
  rm -rf "$DATA_DIR" "$WORK_DIR" 2>/dev/null || true
}
trap cleanup EXIT

wait_for_health() {
  for _ in $(seq 1 60); do
    if curl -sf "${BASE_URL}/api/health" >/dev/null 2>&1; then
      return 0
    fi
    sleep 0.5
  done
  echo "container did not become healthy" >&2
  docker logs "$CID" >&2 || true
  exit 1
}

start_container() {
  local password="$1"
  docker run -d --name "$CID" \
    -p "127.0.0.1:${HOST_PORT}:8765" \
    -e "AGENT_HTML_DROP_PASSWORD=${password}" \
    -e "PUBLIC_BASE_URL=${BASE_URL}" \
    -e "ALLOW_INSECURE_ANNOTATIONS=1" \
    -v "${DATA_DIR}:/data" \
    "$IMG" >/dev/null
  wait_for_health
}

if [[ -n "${SMOKE_IMAGE:-}" ]]; then
  echo ">> pulling image: $IMG"
  docker pull --quiet "$IMG" >/dev/null
else
  echo ">> building image"
  docker build -q -t "$IMG" .
fi

echo ">> preparing docroot"
mkdir -p "${DATA_DIR}/docroot"
printf '<html><body>smoke</body></html>' > "${DATA_DIR}/docroot/smoke.html"

echo ">> starting container"
start_container "$SMOKE_PASSWORD"

echo ">> probing public reads"
curl -sf "${BASE_URL}/api/health" | grep -Eq '"status":[[:space:]]*"ok"'
curl -sf "${BASE_URL}/files/smoke.html" | grep -q 'smoke'
curl -sf "${BASE_URL}/api/files" | grep -q 'smoke.html'

echo ">> probing management password"
test "$(curl -s -o /dev/null -w '%{http_code}' \
  -H "Authorization: Bearer ${SMOKE_PASSWORD}" \
  "${BASE_URL}/api/nginx-config")" = "200"
test "$(curl -s -o /dev/null -w '%{http_code}' \
  "${BASE_URL}/api/nginx-config")" = "401"
test "$(curl -s -o /dev/null -w '%{http_code}' \
  -H "Authorization: Bearer old-config-token" \
  "${BASE_URL}/api/nginx-config")" = "401"

echo ">> probing raw PUT, integrity and rollback"
printf '<html><body>upload-v1</body></html>' > "${WORK_DIR}/upload.html"
UPLOAD_SHA="$(python3 -c 'import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' "${WORK_DIR}/upload.html")"
test "$(curl -s -o /dev/null -w '%{http_code}' \
  -X PUT \
  -H "Authorization: Bearer ${SMOKE_PASSWORD}" \
  -H "Content-SHA256: ${UPLOAD_SHA}" \
  --data-binary "@${WORK_DIR}/upload.html" \
  "${BASE_URL}/files/upload.html?force=true")" = "201"
curl -sf "${BASE_URL}/files/upload.html" | grep -q 'upload-v1'
printf '<html><body>upload-v2</body></html>' > "${WORK_DIR}/upload.html"
test "$(curl -s -o /dev/null -w '%{http_code}' \
  -X PUT \
  -H "Authorization: Bearer ${SMOKE_PASSWORD}" \
  --data-binary "@${WORK_DIR}/upload.html" \
  "${BASE_URL}/files/upload.html?force=true")" = "201"
curl -sf "${BASE_URL}/files/upload.html" | grep -q 'upload-v2'
test "$(curl -s -o /dev/null -w '%{http_code}' \
  -X PUT \
  -H "Authorization: Bearer ${SMOKE_PASSWORD}" \
  --data-binary "@${WORK_DIR}/upload.html" \
  "${BASE_URL}/files/upload.html")" = "409"
test "$(curl -s -o /dev/null -w '%{http_code}' \
  -X PUT \
  -H "Authorization: Bearer ${SMOKE_PASSWORD}" \
  -H "Content-SHA256: 0000000000000000000000000000000000000000000000000000000000000000" \
  --data-binary "<html><body>must-not-land</body></html>" \
  "${BASE_URL}/files/upload.html?force=true")" = "400"
curl -sf "${BASE_URL}/files/upload.html" | grep -q 'upload-v2'

echo ">> probing agent client"
printf '<html><body>client-push</body></html>' > "${WORK_DIR}/client.html"
AGENT_HTML_DROP_URL="$BASE_URL" \
AGENT_HTML_DROP_TOKEN="$SMOKE_PASSWORD" \
  python3 "${ROOT}/client/html-drop.py" push "${WORK_DIR}/client.html" \
  > "${WORK_DIR}/client.url"
grep -q "/files/client.html" "${WORK_DIR}/client.url"
curl -sf "${BASE_URL}/files/client.html" | grep -q 'client-push'
if AGENT_HTML_DROP_URL="$BASE_URL" \
   AGENT_HTML_DROP_TOKEN="$SMOKE_PASSWORD" \
     python3 "${ROOT}/client/html-drop.py" push "${WORK_DIR}/client.html" \
       --no-clobber >/dev/null 2>&1; then
  echo "client --no-clobber unexpectedly overwrote an existing file" >&2
  exit 1
fi

echo ">> probing opaque annotation session"
curl -sS -D "$COOKIE_HEADERS" -c "$COOKIE_JAR" -o /dev/null -X POST \
  -H "Authorization: Bearer ${SMOKE_PASSWORD}" \
  "${BASE_URL}/api/auth"
grep -q 'anno_session=' "$COOKIE_HEADERS"
if grep -Fq "$SMOKE_PASSWORD" "$COOKIE_HEADERS"; then
  echo "password leaked into Set-Cookie" >&2
  exit 1
fi
test "$(curl -s -o /dev/null -w '%{http_code}' -b "$COOKIE_JAR" \
  "${BASE_URL}/api/auth")" = "204"

echo ">> probing cookie + CSRF annotation write"
test "$(curl -sS -o "${WORK_DIR}/anno.json" -w '%{http_code}' \
  -b "$COOKIE_JAR" \
  -H "Origin: ${BASE_URL}" \
  -H "Content-Type: application/json" \
  --data '{"quote":"smoke","comment":"container-note"}' \
  "${BASE_URL}/api/files/client.html/annotations")" = "201"
grep -q 'container-note' "${WORK_DIR}/anno.json"
curl -sf "${BASE_URL}/api/files/client.html/annotations" | grep -q 'container-note'
if grep -Fq "$SMOKE_PASSWORD" "${WORK_DIR}/anno.json"; then
  echo "password leaked into public annotations" >&2
  exit 1
fi

echo ">> probing browser HTML deletion"
printf '<html><body>delete-me</body></html>' > "${WORK_DIR}/delete-me.html"
curl -sf -X PUT \
  -H "Authorization: Bearer ${SMOKE_PASSWORD}" \
  --data-binary "@${WORK_DIR}/delete-me.html" \
  "${BASE_URL}/files/delete-me.html" >/dev/null
test "$(curl -sS -o /dev/null -w '%{http_code}' \
  -b "$COOKIE_JAR" \
  -H "Origin: ${BASE_URL}" \
  -H "Content-Type: application/json" \
  --data '{"quote":"delete-me","comment":"cascade"}' \
  "${BASE_URL}/api/files/delete-me.html/annotations")" = "201"
test "$(curl -s -o /dev/null -w '%{http_code}' \
  -X DELETE \
  -b "$COOKIE_JAR" \
  -H "Origin: ${BASE_URL}" \
  "${BASE_URL}/api/files/delete-me.html")" = "200"
test "$(curl -s -o /dev/null -w '%{http_code}' \
  "${BASE_URL}/files/delete-me.html")" = "404"
test ! -e "${DATA_DIR}/docroot/delete-me.html.meta"

echo ">> checking effective credential and persistence"
test "$(docker exec "$CID" agent-html-drop token show)" = "$SMOKE_PASSWORD"
if docker exec "$CID" sh -c 'grep -R -F "$AGENT_HTML_DROP_PASSWORD" /data/config' >/dev/null 2>&1; then
  echo "password was persisted to /data/config" >&2
  exit 1
fi
if docker exec "$CID" agent-html-drop token rotate >/dev/null 2>&1; then
  echo "token rotate must be refused for an environment-managed password" >&2
  exit 1
fi

echo ">> checking restart keeps files and session"
docker restart "$CID" >/dev/null
wait_for_health
curl -sf "${BASE_URL}/files/client.html" | grep -q 'client-push'
curl -sf "${BASE_URL}/api/files/client.html/annotations" | grep -q 'container-note'
test "$(curl -s -o /dev/null -w '%{http_code}' -b "$COOKIE_JAR" \
  "${BASE_URL}/api/auth")" = "204"

echo ">> checking password rotation invalidates old credentials"
docker rm -f "$CID" >/dev/null
start_container "$SMOKE_PASSWORD_NEW"
test "$(curl -s -o /dev/null -w '%{http_code}' -b "$COOKIE_JAR" \
  "${BASE_URL}/api/auth")" = "401"
test "$(curl -s -o /dev/null -w '%{http_code}' \
  -H "Authorization: Bearer ${SMOKE_PASSWORD}" \
  "${BASE_URL}/api/nginx-config")" = "401"
test "$(curl -s -o /dev/null -w '%{http_code}' \
  -H "Authorization: Bearer ${SMOKE_PASSWORD_NEW}" \
  "${BASE_URL}/api/nginx-config")" = "200"
curl -sf "${BASE_URL}/files/client.html" | grep -q 'client-push'
curl -sf "${BASE_URL}/api/files/client.html/annotations" | grep -q 'container-note'

echo ">> checking missing password fails fast"
if MISSING_OUTPUT="$(docker run --rm \
  -e "PUBLIC_BASE_URL=${BASE_URL}" \
  -v "${DATA_DIR}:/data" \
  "$IMG" 2>&1)"; then
  echo "container started without AGENT_HTML_DROP_PASSWORD" >&2
  exit 1
fi
grep -q 'AGENT_HTML_DROP_PASSWORD is required' <<<"$MISSING_OUTPUT"

echo "SMOKE OK"