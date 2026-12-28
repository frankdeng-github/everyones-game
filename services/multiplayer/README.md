# Everyone's Game — Multiplayer Control Plane (Go)

Stdlib-only Go control-plane service (`services/multiplayer/`) following the **Go Control Plane ↔ Rust `voxel-server` Data Plane** architecture:

- **Go Control Plane (`services/multiplayer/`)**: Guest session auth, HMAC-SHA256 signed join tickets, Rust `voxel-server` node registry & least-loaded room scheduler, heartbeat stale-node sweeper, and HTTP JSON gateway (`ProtocolVersion = 2`).
- **Rust Data Plane (`rust/crates/voxel-server`)**: Authoritative 20 TPS simulation, terrain generation, chunk tickets, AABB physics, and `.egr` region persistence.

## Endpoints
- `GET /healthz`
- `POST /api/v1/auth/guest`
- `POST /api/v1/nodes/register` (optional `EG_MP_NODE_TOKEN` bearer auth)
- `POST /api/v1/nodes/{id}/heartbeat`
- `GET /api/v1/nodes`
- `POST /api/v1/rooms` (bearer session token)
- `GET /api/v1/rooms` (`?open=true`)
- `GET /api/v1/rooms/{id}`
- `POST /api/v1/rooms/{id}/join` (returns signed `join_token` + `node_addr`)
- `POST /api/v1/rooms/{id}/leave`
- `DELETE /api/v1/rooms/{id}` (host only)
- `POST /api/v1/tickets/verify` (for Rust `voxel-server` handshake validation)

## Environment Variables
- `EG_MP_ADDR` (default `127.0.0.1:18080`)
- `EG_MP_SIGNING_SECRET` (optional in dev; ephemeral 32-byte random key generated if unset)
- `EG_MP_NODE_TOKEN` (optional shared bearer token for node register/heartbeat/ticket-verify)
- `EG_MP_HEARTBEAT_TTL` (default `15s`)

## Verify & Run
```bash
cd services/multiplayer
go vet ./...
go test -race -count=1 ./...
go run ./cmd/controlplane
```
