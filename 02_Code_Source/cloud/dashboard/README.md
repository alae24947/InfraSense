# Cloud: dashboard

**Planned (Jalon 3).** Not part of the Jalon 2 deliverable.

Plan: FastAPI + SQLite fed by the Fog store-and-forward (`../../fog/storage/`), plus the first Grafana/Node-RED panel reading `fog/state` as `viewer21` (read-only ACL). The Cloud→Fog model-update path is REST; Fog→Edge is the retained `cmd/model` topic (`../../contract/README.md`).
