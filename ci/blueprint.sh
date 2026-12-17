#!/usr/bin/env bash
set -euo pipefail
umask 077
file=stacks/vps2/pangolin/config/blueprints/truenas-gateway.yml
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
ruby -ryaml -rjson -rbase64 -e '
  doc = YAML.safe_load(File.read(ARGV[0]), aliases: false)
  resources = doc.fetch("public-resources")
  %w[t3-code hermes-agent xmr-node fio-mcp datova-schranka third-ords-kangaroo-rat polished-south-african-pouched-mouse agent-wiki fair-deathstalker namko turbo-cache devbox-ssh-public].each do |name|
    targets = resources.fetch(name).fetch("targets")
    site = name == "devbox-ssh-public" ? "devbox-ssh" : "truenas-gateway"
    abort "Unexpected gateway target" unless targets.length == 1 && targets.first.fetch("site") == site
  end
  File.write(ARGV[1], JSON.generate(blueprint: Base64.strict_encode64(JSON.generate(doc))))
  # Repository-known domains only, so a conflict can be named without echoing the response.
  File.write(ARGV[2], resources.values.filter_map { |r| r["full-domain"] }.map { |d| d + "\n" }.join)
' "$file" "$work/body" "$work/domains"
[[ ${1:-} != check ]] || exit 0
[[ ${1:-} == apply ]] || exit 2
printf 'Authorization: Bearer %s\n' "${PANGOLIN_ORG_API_KEY:?}" > "$work/header"
unset PANGOLIN_ORG_API_KEY
api=https://pangolin-api.nas.kalny.net/v1/org/personal
# Public Actions logs must never contain a response body or server-supplied message.
check_response() {
  local operation=$1 code=$2 response=$3 reason
  if [[ $code == 200 || ( $operation == blueprint && $code == 201 ) ]] &&
    jq -es 'length == 1 and .[0].success == true and .[0].error == false' "$response" >/dev/null 2>&1; then
    return
  fi
  case "$code" in
    401|403) reason="access denied" ;;
    3??) reason="unexpected redirect" ;;
    *)
      reason="unexpected API response"
      if grep -Fq 'Domain not found for full-domain: namko.f8y.dev ' "$response"; then
        reason="no matching Pangolin domain for namko.f8y.dev"
      elif grep -Fq 'Domain not found for full-domain:' "$response"; then
        reason="missing Pangolin domain"
      elif grep -Fq 'Resource already exists:' "$response"; then
        reason="resource conflict"
        while IFS= read -r domain; do
          if grep -Fq "Resource already exists: $domain in org " "$response"; then
            reason="resource conflict on $domain (held by another resource)"
            break
          fi
        done < "$work/domains"
      elif grep -Fq 'User not found:' "$response"; then
        reason="unknown SSO user"
      elif grep -Fq 'Failed to update database from config' "$response"; then
        reason="blueprint rejected"
      fi ;;
  esac
  printf 'Pangolin %s failed (HTTP %s): %s\n' "$operation" "$code" "$reason" >&2
  return 1
}

# Wait for the integration API after a Compose recreation. Never retry a mutation.
code=$(curl -fsS --max-time 10 --retry 8 --retry-delay 5 --retry-all-errors \
  -H "@$work/header" "$api/sites" -o "$work/sites" -w '%{http_code}') || {
  echo "Pangolin sites request failed (HTTP $code); blueprint not sent" >&2
  exit 1
}
check_response sites "$code" "$work/sites"
code=$(curl -sS --max-time 90 -H "@$work/header" -H 'Content-Type: application/json' \
  -X PUT --data-binary "@$work/body" -o "$work/result" -w '%{http_code}' "$api/blueprint") || {
  echo "Pangolin blueprint transport failed; apply outcome unknown" >&2
  exit 1
}
check_response blueprint "$code" "$work/result"
