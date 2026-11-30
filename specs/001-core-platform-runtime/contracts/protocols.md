# Internal & Extension Contracts: Core Platform Runtime

**Feature**: `001-core-platform-runtime`  
**Date**: 2026-11-29

All contracts below are strictly typed Python `typing.Protocol` / Pydantic v2 interfaces (`mypy --strict` clean) and TypeScript strict interfaces for the modular frontend shell.

---

## 1. `MediaModule` Registration Contract (`media_harvester.core.modules`)

Every media domain (`movies`, `audiobooks`, `tv`, `music`, `books`) implements `MediaModule`. The runtime imports and mounts a module **strictly if and only if** `descriptor.media_type in config.enabled_media_types`.

```python
class MediaModule(Protocol):
    @property
    def descriptor(self) -> MediaModuleDescriptor: ...

    def build_router(self) -> APIRouter:
        """Return FastAPI router mounted at /api/v1/{media_type}."""
        ...

    def get_scheduled_tasks(self) -> Sequence[ScheduledTaskDefinition]:
        """Return recurring/manual task definitions owned by this domain."""
        ...

    def get_health_checks(self) -> Sequence[HealthCheck]:
        """Return optional domain health checks."""
        ...

    def get_migrations_path(self) -> Path | None:
        """Return optional Alembic version directory for domain tables (006-010)."""
        ...
```

**Invariants**:
- Disabled modules MUST NOT have `build_router()`, `get_scheduled_tasks()`, `get_health_checks()`, or `get_migrations_path()` invoked.
- Removing a media type from `enabled_media_types` MUST NOT delete persisted rows in `scoped_settings` or domain tables.

---

## 2. `TaskQueueBackend` Protocol (`media_harvester.core.tasks`)

Pluggable task queue abstraction decoupling scheduling/dispatch from storage or external brokers (`001` ships `DatabaseTaskQueue` + a `MockExternalBrokerBackend` compliance test fixture; `012` plugs in Redis/RabbitMQ).

```python
class TaskQueueBackend(Protocol):
    backend_name: str

    async def startup(self) -> None: ...
    async def shutdown(self) -> None: ...
    async def health_check(self) -> HealthCheckOutcome: ...

    async def register_task(self, definition: ScheduledTaskDefinition) -> None: ...
    async def enqueue(
        self,
        task_key: str,
        *,
        trigger_source: TriggerSource = "manual",
        correlation_id: str | None = None,
        attempt: int = 1,
        max_attempts: int | None = None,
        available_at: datetime | None = None,
    ) -> TaskRunDTO:
        """Raises SingletonTaskConflictError if singleton task already queued/running."""
        ...

    async def schedule_due_tasks(self, now: datetime) -> list[TaskRunDTO]: ...
    async def claim(self, worker_id: str, lease_seconds: int) -> TaskRunDTO | None: ...
    async def heartbeat(self, run_id: str, worker_id: str, lease_seconds: int) -> bool: ...
    async def ack(self, run_id: str, duration_ms: int) -> TaskRunDTO: ...
    async def nack(self, run_id: str, error_message: str, duration_ms: int) -> TaskRunDTO: ...
    async def cancel(self, run_id: str) -> TaskRunDTO: ...
    async def reap_stale_leases(self, now: datetime) -> list[TaskRunDTO]:
        """Marks expired running leases as interrupted and re-enqueues if attempt < max_attempts, else failed."""
        ...
    async def get_status(self, run_id: str) -> TaskRunDTO | None: ...
    async def list_runs(self, *, task_key: str | None = None, media_types: set[str] | None = None, limit: int = 50) -> list[TaskRunDTO]: ...
```

**Contract Compliance Suite**:
Both `DatabaseTaskQueue` (on SQLite WAL and PostgreSQL) and a simulated external broker backend MUST pass the identical `TaskQueueBackend` contract test suite verifying: enqueue, singleton conflict (`409`), claim isolation, heartbeat lease renewal, ack/nack, cancel, stale-lease reaping with bounded retry (`attempt 1 -> 2 -> 3 -> failed`), and health check failure reporting.

---

## 3. `AuthProvider` Protocol (`media_harvester.core.auth`)

```python
class AuthProvider(Protocol):
    mode: AuthMode

    async def authenticate_request(self, request: Request) -> Principal | None:
        """Resolve authenticated Principal from request credentials/session/headers, or None."""
        ...

    async def health_check(self) -> HealthCheckOutcome | None:
        """Optional diagnostic (e.g., AUTH_NONE_WARNING or OIDC issuer connectivity)."""
        ...
```

**Resolution Precedence per Request**:
1. `X-Api-Key` header (always checked first; valid key authenticates with its bound `role` and `allowed_media_types`; invalid key immediately returns `401 Unauthorized`).
2. Active `AuthProvider` (`none`, `basic`, `forms`, `external`, or `oidc` + optional local admin session fallback).
3. `AuthorizationService` enforces `admin`, `curator`, and `readonly` policies (`401` if unauthenticated, `403` if authenticated but lacking role or `allowed_media_types` scope).

---

## 4. `HealthCheck` Protocol (`media_harvester.core.health`)

```python
class HealthCheck(Protocol):
    check_key: str
    source: str
    media_type: str  # "core" or canonical media type

    async def run(self) -> HealthCheckOutcome: ...
```

Built-in `core` checks:
- `core.data_dir_writable` (verifies `data_dir` exists and is writable)
- `core.database_connectivity` (verifies async DB ping & Alembic head alignment)
- `core.task_queue_readiness` (delegates to `TaskQueueBackend.health_check()`)
- `core.auth_security_notice` (warns when `auth_mode == "none"` or `external` reminding operator to enforce proxy/LAN isolation)
- `core.oidc_connectivity` (registered when `auth_mode == "oidc"`, checks OIDC discovery reachability)

---

## 5. Optional API Compatibility Shim Mount Hook (`FR-011`)

The FastAPI application builder exposes `app.state.compat_router_registry` / `mount_compat_router(router: APIRouter, prefix: str)` so post-MVP plugins (e.g., `*arr v3` shim) can mount without modifying core routes. No shim routes are mounted in `001`.

---

## 6. Frontend Lazy Workspace Registry Contract (`frontend/src/workspaces/registry.ts`)

```typescript
export type MediaType = "movies" | "audiobooks" | "tv" | "music" | "books";

export interface WorkspaceDescriptor {
  media_type: MediaType;
  display_name: string;
  icon: string;
  accent_color: string;
  accent_name: string;
  route_prefix: string;
  settings_scope: string;
  workspace_path: string;
}

export type LazyWorkspaceLoader = () => Promise<{
  default: React.ComponentType<{ workspace: WorkspaceDescriptor }>;
}>;

export const WORKSPACE_LOADERS: Record<MediaType, LazyWorkspaceLoader>;
```

**Invariant**: `AppRouter` maps ONLY over `bootstrap.workspaces` returned by `GET /api/v1/system/bootstrap`. Disabled or RBAC-forbidden media types are never passed to `React.lazy` and their JS chunks are never fetched by the browser.
