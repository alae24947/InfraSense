#!/bin/sh
# Builds users + ACL from env at every start (no secret stored in the repo).
set -e
: "${TEAM_PREFIX:?}" "${MQTT_EDGE_USER:?}" "${MQTT_EDGE_PASSWORD:?}" "${MQTT_FOG_USER:?}" "${MQTT_FOG_PASSWORD:?}"

: > /mosquitto/passwd
mosquitto_passwd -b /mosquitto/passwd "$MQTT_EDGE_USER" "$MQTT_EDGE_PASSWORD"
mosquitto_passwd -b /mosquitto/passwd "$MQTT_FOG_USER" "$MQTT_FOG_PASSWORD"

cat > /mosquitto/acl <<EOF
user ${MQTT_EDGE_USER}
topic write ${TEAM_PREFIX}/+/telemetry
topic write ${TEAM_PREFIX}/+/alert
topic write ${TEAM_PREFIX}/+/status
topic read ${TEAM_PREFIX}/+/cmd/model

user ${MQTT_FOG_USER}
topic readwrite ${TEAM_PREFIX}/#
EOF

chown mosquitto:mosquitto /mosquitto/passwd /mosquitto/acl
chmod 600 /mosquitto/passwd /mosquitto/acl
exec /usr/sbin/mosquitto -c /mosquitto/config/mosquitto.conf