#!/usr/bin/env bash
set -euo pipefail
umask 077
file=stacks/vps2/pangolin/config/blueprints/truenas-gateway.yml
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
ruby -ryaml -rjson -rbase64 -e '
  doc = YAML.safe_load(File.read(ARGV[0]), aliases: false)
  resources = doc.fetch("public-resources")
  %w[t3-code hermes-agent xmr-node fio-mcp datova-schranka open-webui docuseal agent-wiki tmate namko devbox-ssh-public].each do |name|
    targets = resources.fetch(name).fetch("targets")
    site = name == "devbox-ssh-public" ? "devbox-ssh" : "truenas-gateway"
    abort "Unexpected gateway target" unless targets.length == 1 && targets.first.fetch("site") == site
  end
  File.write(ARGV[1], JSON.generate(blueprint: Base64.strict_encode64(JSON.generate(doc))))
' "$file" "$work/body"
[[ ${1:-} != check ]] || exit 0
[[ ${1:-} == apply ]] || exit 2
printf 'Authorization: Bearer %s\n' "${PANGOLIN_ORG_API_KEY:?}" > "$work/header"
unset PANGOLIN_ORG_API_KEY
api=https://pangolin-api.nas.kalny.net/v1/org/personal
# Wait for the integration API after a Compose recreation. Never retry a mutation.
curl -fsS --max-time 10 --retry 8 --retry-delay 5 --retry-all-errors \
  -H "@$work/header" "$api/sites" -o "$work/sites"
jq -e '.success == true and .error == false' "$work/sites" >/dev/null
code=$(curl -sS --max-time 90 -H "@$work/header" -H 'Content-Type: application/json' \
  -X PUT --data-binary "@$work/body" -o "$work/result" -w '%{http_code}' "$api/blueprint")
[[ $code == 200 || $code == 201 ]]
jq -e '.success == true and .error == false' "$work/result" >/dev/null
