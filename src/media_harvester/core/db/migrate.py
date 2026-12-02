from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path

from alembic import command
from alembic.config import Config as AlembicConfig
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy.engine import Connection

from media_harvester.core.config import InstanceConfig
from media_harvester.core.db.engine import DatabaseManager


class MigrationMismatchError(RuntimeError):
    """Raised when database schema version does not match heads and auto-migrate is disabled."""


def _migrations_dir() -> Path:
    return Path(__file__).resolve().parent / "migrations"


def build_alembic_config(
    config: InstanceConfig,
    *,
    extra_version_locations: Sequence[Path] = (),
) -> AlembicConfig:
    migrations_root = _migrations_dir()
    core_versions = migrations_root / "versions"
    locations = [str(core_versions), *(str(p) for p in extra_version_locations)]

    alembic_cfg = AlembicConfig()
    alembic_cfg.set_main_option("script_location", str(migrations_root))
    alembic_cfg.set_main_option("path_separator", "os")
    alembic_cfg.set_main_option("version_locations", os.pathsep.join(locations))
    alembic_cfg.set_main_option("sqlalchemy.url", config.effective_database_url)
    if config.effective_db_schema:
        alembic_cfg.attributes["db_schema"] = config.effective_db_schema
    return alembic_cfg


def _get_current_heads(connection: Connection, db_schema: str | None) -> tuple[str, ...]:
    opts: dict[str, object] = {}
    if db_schema:
        opts["version_table_schema"] = db_schema
    ctx = MigrationContext.configure(connection, opts=opts)
    return ctx.get_current_heads()


async def check_and_migrate(
    config: InstanceConfig,
    db: DatabaseManager,
    *,
    extra_version_locations: Sequence[Path] = (),
    force_upgrade: bool = False,
) -> tuple[str, ...]:
    """Ensure schema exists and Alembic migrations are at head (or raise actionable error)."""
    await db.ensure_schema()
    alembic_cfg = build_alembic_config(config, extra_version_locations=extra_version_locations)
    script = ScriptDirectory.from_config(alembic_cfg)
    expected_heads = set(script.get_heads())

    async with db.engine.begin() as conn:
        current_heads = set(await conn.run_sync(_get_current_heads, db.db_schema))
        # Preserve dormant domain branch heads when a previously enabled media type is disabled
        if expected_heads.issubset(current_heads):
            return tuple(sorted(current_heads))

        if not config.db_auto_migrate and not force_upgrade:
            raise MigrationMismatchError(
                f"Database schema revision mismatch: current={sorted(current_heads)}, "
                f"expected={sorted(expected_heads)}. Run `media-harvester db migrate` or "
                "set HARVESTER_DB_AUTO_MIGRATE=true."
            )

        known_revs = {rev.revision for rev in script.walk_revisions()}
        dormant_heads = current_heads - known_revs

        def _do_upgrade(sync_conn: Connection) -> None:
            alembic_cfg.attributes["connection"] = sync_conn
            if not dormant_heads:
                command.upgrade(alembic_cfg, "heads")
                return
            # Upgrade only the missing enabled heads without failing on dormant domain revisions
            for target_head in sorted(expected_heads - current_heads):
                command.upgrade(alembic_cfg, target_head)

        await conn.run_sync(_do_upgrade)
        updated_heads = await conn.run_sync(_get_current_heads, db.db_schema)
        return tuple(sorted(updated_heads))
