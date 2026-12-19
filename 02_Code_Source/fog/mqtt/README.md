# Fog: MQTT broker (Mosquitto 2, Docker)

Option E of README P18: our own broker, **passwords + ACL, no anonymous access** (CdC E5, Gantt 4.1).

| File | In git | Content |
|---|---|---|
| `config/mosquitto.conf` | yes | listener 1883, `allow_anonymous false`, password file, ACL, persistence, logs to stdout (debug level shows the `Denied PUBLISH` lines) |
| `config/acl` | yes | least privilege per user (below) |
| `config/passwd` | **no** | hashed passwords, made by `scripts/make_env.sh` |

| User | Write | Read |
|---|---|---|
| `edge21` | `+/telemetry`, `+/alert`, `+/status` | `+/cmd/model` |
| `fog21` | `+/fog/state`, `+/cmd/model` | `m2i2a/equipe21/#` |
| `viewer21` | — | `m2i2a/equipe21/#` |
| anonymous | — | — |

Notes:
- All topics start with `m2i2a/equipe21/`.
- An Edge node can't forge a command or a Fog decision.
- The dashboard is read-only.

## Run (from `02_Code_Source/`)

```bash
bash scripts/make_env.sh          # .env with random passwords + config/passwd (both git-ignored)
docker compose up -d mosquitto
bash scripts/test_broker_acl.sh   # IT-6: 6 tests, evidence -> 03_Simulation/mqtt_logs/<date>_acl/
docker compose logs mosquitto     # broker evidence
```

| IT-6 test | Result 4 Dec 2026 [M] |
|---|---|
| 1 anonymous publish | refused: `Connection Refused: not authorised` |
| 2 wrong password | refused |
| 3 edge21 writes `fog/state`, 4 edge21 forges `cmd/model`, 6 viewer21 publishes `cmd/model` | broker logs `Denied PUBLISH` ×3; nothing delivered |
| 5 edge21 alert QoS 1 | delivered to fog21; IT-1 0 rejected |

The public Wokwi link uses option A (`broker.emqx.io`, no credentials, F.2). The browser simulator can't reach this broker unless a member's VS Code Wokwi uses the private gateway (option D, `host.wokwi.internal`; see `../../edge/secrets.h.example`).
