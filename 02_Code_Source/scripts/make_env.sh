#!/usr/bin/env bash
# Creates 02_Code_Source/.env (random passwords) and fog/mqtt/config/passwd (hashed, mosquitto_passwd in Docker).
# Both are git-ignored. Re-run with --force to rotate the passwords.  Usage: bash 02_Code_Source/scripts/make_env.sh [--force]
set -euo pipefail
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV="$SRC/.env"; CONF="$SRC/fog/mqtt/config"
if [ -f "$ENV" ] && [ "${1:-}" != "--force" ]; then echo ".env exists (use --force to regenerate)"; else
  pw() { LC_ALL=C tr -dc 'A-Za-z0-9' < /dev/urandom | head -c 24; }
  sed -e "s/^EDGE_PASSWORD=.*/EDGE_PASSWORD=$(pw)/" -e "s/^FOG_PASSWORD=.*/FOG_PASSWORD=$(pw)/" \
      -e "s/^VIEWER_PASSWORD=.*/VIEWER_PASSWORD=$(pw)/" -e "s/^CLOUD_API_KEY=.*/CLOUD_API_KEY=$(pw)/" "$SRC/.env.example" > "$ENV"
  echo "wrote $ENV"
fi
set -a; . "$ENV"; set +a
HOSTCONF="$CONF"; command -v cygpath >/dev/null 2>&1 && HOSTCONF="$(cygpath -w "$CONF")"
rm -f "$CONF/passwd"
run() { MSYS_NO_PATHCONV=1 docker run --rm -v "$HOSTCONF:/mosquitto/config" eclipse-mosquitto:2 "$@"; }
run sh -c "touch /mosquitto/config/passwd && chmod 0700 /mosquitto/config/passwd && \
  mosquitto_passwd -b /mosquitto/config/passwd '$EDGE_USER' '$EDGE_PASSWORD' && \
  mosquitto_passwd -b /mosquitto/config/passwd '$FOG_USER' '$FOG_PASSWORD' && \
  mosquitto_passwd -b /mosquitto/config/passwd '$VIEWER_USER' '$VIEWER_PASSWORD'"
run sh -c "chown mosquitto:mosquitto /mosquitto/config/passwd && chmod 0640 /mosquitto/config/passwd"
echo "wrote $CONF/passwd ($(wc -l < "$CONF/passwd") users, hashed)"
