# Decisions (ADR log)

Short entries: decision, alternatives, why.

## 2026-12-21: Build the TMS client against a transcript-derived schema while the sandbox is down
- **Decision:** all wire details (paths, fields, headers, pagination, "is this write applied?" checks) live in `app/tms/schema.py`, each marked UNVERIFIED. The client, outbox and FakeTMS only use that module, so reconciling with the real API is a one-file change.
- **Alternatives:** wait for the sandbox (blocks M2); spread guesses through the client (expensive to undo).
- **Why:** the sandbox host is NXDOMAIN; the user chose to proceed.

## 2026-12-21: Call tools via `python -m`
- **Decision:** the Makefile runs `uv run python -m pytest|ruff|alembic|uvicorn|mypy`.
- **Why:** on the dev machine, Windows Application Control blocks the venv `.exe` shims and mypyc-compiled DLLs. `python -m` works everywhere; mypy is pinned `<1.18` and built from source (no `librt` dependency).

## 2026-12-21: STOP calls the TMS opt-out endpoint
- **Decision:** on STOP, enqueue an `opt_out` outbox write; never any delivery outcome.
- **Alternatives:** CLAUDE.md's original "write nothing to the TMS".
- **Why:** the kick-off call (Karan): "If someone says STOP, we call the opt-out endpoint." Legal wants it recorded system-wide.

## 2026-12-21: Silence after the reminder → hand to ops, not RTO
- **Why:** Ritu: "One reminder. Then it comes to my team." Gold label: "one reminder, then hand to ops".

## 2026-12-21: FakeTMS is an `httpx.MockTransport`, not a socket server
- **Why:** in-process, deterministic fault injection with no ports or threads; it exercises the real client code down to the transport.

## 2026-12-21: Outbox keeps the API key in memory, not in the DB
- **Decision:** outbox rows hold `tenant_fp` only; the worker looks up the key in an in-memory registry filled when a tenant is first seen (env key at startup, eval key on each request).
- **Trade-off:** after a restart, rows for an eval tenant wait until that tenant calls again. Avoids storing third-party secrets at rest.
