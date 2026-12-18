#!/usr/bin/env bash
# Run this on the public VPS, not on the desktop running Noah.
set -euo pipefail
cd -- "$(dirname -- "$0")"
domain=${1:-}
if [[ ! $domain =~ ^([[:alnum:]]([[:alnum:]-]*[[:alnum:]])?\.)+[[:alpha:]]([[:alnum:]-]*[[:alnum:]])?$ ]]; then
  echo 'Usage: bash relay/setup-https.sh relay.example.com' >&2
  exit 2
fi
domain=${domain,,}
docker compose version >/dev/null
umask 077
env_file=.https-relay.env
if [[ ! -f $env_file ]]; then
  secret=$(openssl rand -hex 32)
  client_key=$(openssl rand -hex 32)
  (set -o noclobber; printf 'NOAH_RELAY_DOMAIN=%s\nNOAH_RELAY_SECRET=%s\nNOAH_RELAY_CLIENT_KEY=%s\n' \
    "$domain" "$secret" "$client_key" > "$env_file")
fi
if ! grep -Fxq "NOAH_RELAY_DOMAIN=$domain" "$env_file"; then
  echo 'The existing HTTPS relay is configured for another domain; refusing to overwrite it.' >&2
  exit 2
fi
chmod 600 "$env_file"
docker compose --project-name noah-relay-https --env-file "$env_file" -f docker-compose.https.yml up -d --build
printf 'Relay URL: https://%s\nCredentials are stored locally in %s/%s.\n' "$domain" "$PWD" "$env_file"
printf 'After HTTPS is ready, verify: curl --fail https://%s/health\n' "$domain"
