#!/usr/bin/env bash
# Local CA + broker certificate for the TLS listener 8883 (git-ignored). Usage: bash 02_Code_Source/scripts/gen_certs.sh
set -euo pipefail
D="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/fog/mqtt/config/certs"; mkdir -p "$D"; cd "$D"
export MSYS_NO_PATHCONV=1
openssl req -x509 -newkey rsa:2048 -nodes -days 365 -subj "/CN=InfraSense-CA" -keyout ca.key -out ca.crt
openssl req -newkey rsa:2048 -nodes -subj "/CN=mosquitto" -keyout server.key -out server.csr
printf "subjectAltName=DNS:mosquitto,DNS:localhost,IP:127.0.0.1" > san.ext
openssl x509 -req -in server.csr -CA ca.crt -CAkey ca.key -CAcreateserial -days 365 -extfile san.ext -out server.crt
rm -f server.csr san.ext ca.srl
chmod 644 ca.crt server.crt server.key   # the mosquitto user inside the container must read them
echo "certs written to $D"
