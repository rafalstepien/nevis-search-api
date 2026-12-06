#!/usr/bin/env bash
# Core end-to-end flows against the running API, one request per line, output via jq.
# Run ./manual-tests/upload-data.sh first. Comment out the calls you don't want to run.
#
# Expected results are in the comment on each line. Semantic matches need the real
# OpenAI embedder (provider "openai" in config/app.json); with the fake one only keyword
# matches work.
BASE_URL="${BASE_URL:-http://localhost:8000}"

# Documents keep every field (type and score included); only content over 80 characters
# is shortened, so result lists stay readable. Clients and error bodies pass through.
DOCS='def short: if type == "object" and (.content | length) > 80 then .content = .content[:80] + "…" else . end;
  if type == "array" then map(short) else short end'

# show <jq filter> <curl args...>: prints the HTTP status and the total response time as
# curl measured it (network included), then the body through jq.
show() {
  local filter="$1" response status seconds
  shift
  response="$(curl -s -w '\n%{http_code} %{time_total}' "$@")"
  read -r status seconds <<<"${response##*$'\n'}"
  echo "[$status, $(awk -v s="$seconds" 'BEGIN { printf "%.0f", s * 1000 }') ms]"
  jq "$filter" <<<"${response%$'\n'*}" 2>/dev/null || echo "${response%$'\n'*}"
  echo
}

search() {  # search <type> <query>
  echo "GET /search type=$1 q=$2"
  show "$DOCS" -G "$BASE_URL/search" --data-urlencode "type=$1" --data-urlencode "q=$2"
}

upload() {  # upload <client id> <json payload>
  echo "POST /clients/$1/documents"
  show "$DOCS" -X POST "$BASE_URL/clients/$1/documents" \
    -H 'Content-Type: application/json' -d @- <<<"$2"
}

client_id() {  # client_id <email>
  curl -s -G "$BASE_URL/search" --data-urlencode "q=$1" --data-urlencode "type=client" \
    | jq --arg email "$1" '.[] | select(.email == $email) | .id'
}

JOHN="$(client_id john.doe@neviswealth.com)"

echo "== 1. health"
show . "$BASE_URL/health"                                   # 200 {"status":"ok","database":"ok"}

echo "== 2. client search"
search client "john"                                        # John Doe first (name starts with it), then Mark Johnson
search client "Nevis Wealth"                                # John Doe and Rafał Stępień (email domain)
search client "Stepien"                                     # Rafał Stępień, accents ignored
search client "rafal stepien"                               # Rafał Stępień, full name
search client "Stępień Rafał"                               # Rafał Stępień, surname first
search client "mueller"                                     # Anna Müller, via her email anna.mueller@…
search client "muller"                                      # Anna Müller, via her name (ü -> u)
search client "sustainable"                                 # John Doe, by description

echo "== 3. document upload"
upload "$JOHN" '{"title": "Broker confirmation", "content": "Bought 10 shares of Nestlé, order NST-2024-881."}'  # 201, adds a document each run
upload 999999 '{"title": "Orphan", "content": "No such client."}'                                               # 404
upload "$JOHN" '{"title": "Blank", "content": "   "}'                                                           # 422
upload "$JOHN" "$(jq -n --arg t "$(printf 'x%.0s' {1..301})" '{title: $t, content: "Too long a title."}')"      # 422, title over 300 characters
upload "$JOHN" "$(jq -n --arg c "$(head -c 200001 /dev/zero | tr '\0' a)" '{title: "Huge", content: $c}')"       # 413, over 200k characters

echo "== 4. keyword search (exact codes)"
search document "INV-2024-0042"                             # Advisory fee invoice first
search document "EA1234567"                                 # Passport copy
search document "PF-7781"                                   # Annual portfolio review, once despite 3 matching chunks
search document "NST-2024-881"                              # Broker confirmation (after step 3)

echo "== 5. semantic search (meaning, not words)"
search document "address"                             # Utility bill
search document "address proof"                             # Utility bill
search document "payroll statement"                         # Salary slip first
search document "proof of identity"                         # Passport copy
search document "earnings from property abroad"             # Tax return first
search document "carbon footprint of my investments"        # Annual portfolio review
search document "zebra quantum spaceship"                   # [] (below the similarity threshold)

echo "== 6. embedding cache (Redis)"
search document "where do I live"                           # first call: cache miss
search document "Where do I   LIVE"                         # same entry: cache hit
# then: docker compose logs app | grep 'redis '            # "miss" + "set", then "hit"
# and:  docker compose logs app | grep 'openai embed'      # one embed call for the two searches

echo "== 7. search validation"
search document "ab"                                        # 422, query under 3 characters
search invoice "INV-2024-0042"                              # 422, unknown type

echo "== 8. search across clients and documents (no type)"
show "$DOCS" -G "$BASE_URL/search" --data-urlencode "q=NevisWealth"   # John Doe and Rafał Stępień, then documents mentioning NevisWealth
show "$DOCS" -G "$BASE_URL/search" --data-urlencode "q=address proof" --data-urlencode "limit=2"  # at most 2 per type: no clients, Utility bill first
