#!/usr/bin/env bash
# Run this on the public VPS, not on the desktop running Noah.
set -euo pipefail
cd -- "$(dirname -- "$0")"
domain=${1:-}
mode=${2:-}
enrollment=${3:-}
if [[ $# -gt 3 || ( -n $mode && $mode != --api-only ) || ( -n $enrollment && $enrollment != --open-enrollment ) ]]; then
  echo 'Usage: bash relay/setup-https.sh relay.example.com [--api-only [--open-enrollment]]' >&2
  exit 2
fi
if [[ ! $domain =~ ^([[:alnum:]]([[:alnum:]-]*[[:alnum:]])?\.)+[[:alpha:]]([[:alnum:]-]*[[:alnum:]])?$ ]]; then
  echo 'Usage: bash relay/setup-https.sh relay.example.com' >&2
  exit 2
fi
domain=${domain,,}
docker compose version >/dev/null
umask 077
env_file=.https-relay.env
project=noah-relay-https
compose_args=(-f docker-compose.https.yml)
if [[ $mode == --api-only ]]; then
  env_file=.https-api-relay.env
  project=noah-api-relay-https
  compose_args+=(-f docker-compose.api.yml)
  if [[ $enrollment == --open-enrollment ]]; then
    compose_args+=(-f docker-compose.api-enrollment.yml)
  fi
fi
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
docker compose --project-name "$project" --env-file "$env_file" "${compose_args[@]}" up -d --build
if [[ $mode == --api-only ]]; then
  printf 'Set NOAH_MANAGED_RELAY_URL=https://%s on Noah installations, or enter the URL once in Noah.\n' "$domain"
  if [[ $enrollment == --open-enrollment ]]; then
    printf 'Automatic enrollment is OPEN. After enrolling your devices, re-run this command without --open-enrollment.\n'
  else
    printf 'Automatic enrollment is CLOSED. Previously enrolled devices retain their URLs.\n'
  fi
fi
printf 'Relay URL: https://%s\nCredentials are stored locally in %s/%s.\n' "$domain" "$PWD" "$env_file"
printf 'After HTTPS is ready, verify: curl --fail https://%s/health\n' "$domain"
