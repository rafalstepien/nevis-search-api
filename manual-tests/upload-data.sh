#!/usr/bin/env bash
# Uploads the test data in data/ to the running API: `docker compose up --build -d`, then
# `./manual-tests/upload-data.sh`.
#
# Clients are safe to re-upload: on 409 the existing client is looked up by email.
# Documents are not deduplicated (the API has no way to tell), so re-running adds copies.
# For a clean slate: `docker compose down -v && docker compose up --build -d`.
set -euo pipefail

BASE_URL="${BASE_URL:-http://localhost:8000}"
DATA_DIR="$(cd "$(dirname "$0")/data" && pwd)"

# Prints the id of the client with this email, found through client search.
client_id() {
  curl -s -G "$BASE_URL/search" --data-urlencode "q=$1" --data-urlencode "type=client" \
    | jq --arg email "$1" '.[] | select(.email == $email) | .id'
}

echo "== clients"
jq -c '.[]' "$DATA_DIR/clients.json" | while read -r client; do
  email="$(jq -r .email <<<"$client")"
  response="$(curl -s -w '\n%{http_code}' -X POST "$BASE_URL/clients" \
    -H 'Content-Type: application/json' -d "$client")"
  status="${response##*$'\n'}"
  case "$status" in
    201) echo "created  $email  id=$(jq .id <<<"${response%$'\n'*}")" ;;
    409) echo "exists   $email  id=$(client_id "$email")" ;;
    *) echo "FAILED   $email  [$status] ${response%$'\n'*}"; exit 1 ;;
  esac
done

echo "== documents"
jq -c '.[]' "$DATA_DIR/documents.json" | while read -r document; do
  email="$(jq -r .client_email <<<"$document")"
  title="$(jq -r .title <<<"$document")"
  id="$(client_id "$email")"
  payload="$(jq -n --arg title "$title" --rawfile content "$DATA_DIR/$(jq -r .file <<<"$document")" \
    '{title: $title, content: $content}')"
  response="$(curl -s -w '\n%{http_code}' -X POST "$BASE_URL/clients/$id/documents" \
    -H 'Content-Type: application/json' -d "$payload")"
  status="${response##*$'\n'}"
  if [[ "$status" == 201 ]]; then
    echo "uploaded client=$id  document=$(jq .id <<<"${response%$'\n'*}")  $title"
  else
    echo "FAILED   client=$id  $title  [$status] ${response%$'\n'*}"
    exit 1
  fi
done
