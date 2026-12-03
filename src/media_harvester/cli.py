from __future__ import annotations

import asyncio
import json
from pathlib import Path

import typer
import uvicorn

from media_harvester.core.app import create_app
from media_harvester.core.config import InstanceConfig, load_config
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.migrate import check_and_migrate
from media_harvester.core.modules.registry import MediaModuleRegistry

app = typer.Typer(
    name="media-harvester",
    help="Media Harvester — composable media automation runtime.",
    no_args_is_help=True,
)
db_app = typer.Typer(help="Database schema management commands.")
config_app = typer.Typer(help="Configuration validation commands.")
app.add_typer(db_app, name="db")
app.add_typer(config_app, name="config")


def _load_cli_config(
    *,
    config_file: Path | None = None,
    enabled_media_types: str | None = None,
    instance_id: str | None = None,
    instance_name: str | None = None,
    host: str | None = None,
    port: int | None = None,
    data_dir: Path | None = None,
    auth_mode: str | None = None,
    process_role: str | None = None,
) -> InstanceConfig:
    overrides = {
        "enabled_media_types": enabled_media_types,
        "instance_id": instance_id,
        "instance_name": instance_name,
        "host": host,
        "port": port,
        "data_dir": data_dir,
        "auth_mode": auth_mode,
        "process_role": process_role,
    }
    return load_config(cli_overrides=overrides, config_file=config_file)


@app.command()
def serve(
    config_file: Path | None = typer.Option(
        None, "--config", "-c", help="YAML or TOML config file"
    ),
    enabled_media_types: str | None = typer.Option(
        None, "--media-types", help="Comma-separated media types (movies,audiobooks,tv,music,books)"
    ),
    instance_id: str | None = typer.Option(None, "--instance-id"),
    instance_name: str | None = typer.Option(None, "--instance-name"),
    host: str | None = typer.Option(None, "--host"),
    port: int | None = typer.Option(None, "--port"),
    data_dir: Path | None = typer.Option(None, "--data-dir"),
    auth_mode: str | None = typer.Option(None, "--auth-mode"),
    process_role: str | None = typer.Option(None, "--role", help="all, web, or worker"),
) -> None:
    """Start the Media Harvester server runtime."""
    try:
        cfg = _load_cli_config(
            config_file=config_file,
            enabled_media_types=enabled_media_types,
            instance_id=instance_id,
            instance_name=instance_name,
            host=host,
            port=port,
            data_dir=data_dir,
            auth_mode=auth_mode,
            process_role=process_role,
        )
    except Exception as exc:
        typer.secho(f"Configuration error: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from exc

    fastapi_app = create_app(cfg)
    uvicorn.run(fastapi_app, host=cfg.host, port=cfg.port)


@app.command()
def worker(
    config_file: Path | None = typer.Option(
        None, "--config", "-c", help="YAML or TOML config file"
    ),
    enabled_media_types: str | None = typer.Option(
        None, "--media-types", help="Comma-separated media types (movies,audiobooks,tv,music,books)"
    ),
    instance_id: str | None = typer.Option(None, "--instance-id"),
    instance_name: str | None = typer.Option(None, "--instance-name"),
    host: str | None = typer.Option(None, "--host"),
    port: int | None = typer.Option(None, "--port"),
    data_dir: Path | None = typer.Option(None, "--data-dir"),
) -> None:
    """Start Media Harvester in dedicated worker mode (with /healthz, /readyz, /metrics)."""
    serve(
        config_file=config_file,
        enabled_media_types=enabled_media_types,
        instance_id=instance_id,
        instance_name=instance_name,
        host=host,
        port=port,
        data_dir=data_dir,
        auth_mode=None,
        process_role="worker",
    )


@db_app.command("migrate")
def db_migrate(
    config_file: Path | None = typer.Option(None, "--config", "-c"),
    enabled_media_types: str | None = typer.Option(None, "--media-types"),
    data_dir: Path | None = typer.Option(None, "--data-dir"),
) -> None:
    """Apply pending Alembic migrations for core and enabled media domains."""
    cfg = _load_cli_config(
        config_file=config_file,
        enabled_media_types=enabled_media_types,
        data_dir=data_dir,
    )

    async def _run() -> tuple[str, ...]:
        registry = MediaModuleRegistry(cfg.enabled_media_types_tuple)
        db = DatabaseManager(cfg)
        try:
            return await check_and_migrate(
                cfg,
                db,
                extra_version_locations=registry.migration_paths(),
                force_upgrade=True,
            )
        finally:
            await db.dispose()

    heads = asyncio.run(_run())
    typer.echo(f"Database migrated cleanly to heads: {', '.join(heads)}")


@config_app.command("check")
def config_check(
    config_file: Path | None = typer.Option(None, "--config", "-c"),
    enabled_media_types: str | None = typer.Option(None, "--media-types"),
    instance_id: str | None = typer.Option(None, "--instance-id"),
) -> None:
    """Validate configuration and print redacted effective runtime summary."""
    try:
        cfg = _load_cli_config(
            config_file=config_file,
            enabled_media_types=enabled_media_types,
            instance_id=instance_id,
        )
    except Exception as exc:
        typer.secho(f"Invalid configuration: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from exc

    summary = {
        "instance_id": cfg.instance_id,
        "instance_name": cfg.instance_name,
        "instance_mode": cfg.instance_mode,
        "enabled_media_types": list(cfg.enabled_media_types_tuple),
        "process_role": cfg.process_role,
        "database_dialect": cfg.database_dialect,
        "db_schema": cfg.effective_db_schema,
        "task_queue_backend": cfg.task_queue_backend,
        "auth_mode": cfg.auth_mode,
        "auth_rbac_enabled": cfg.auth_rbac_enabled,
    }
    typer.echo(json.dumps(summary, indent=2))
