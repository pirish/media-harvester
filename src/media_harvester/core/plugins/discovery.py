from __future__ import annotations

import importlib.metadata
import importlib.util
import inspect
import sys
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import Any

import structlog
from pydantic import BaseModel, Field

from media_harvester.core.logging import redact_string
from media_harvester.core.plugins.contracts import (
    CATEGORY_BASE_CLASSES,
    PLUGIN_API_VERSION,
    PLUGIN_ENTRY_POINT_GROUPS,
    BasePlugin,
    PluginCategory,
    PluginConfigSchema,
    PluginLoadStatus,
    PluginMetadata,
    PluginSource,
)

logger = structlog.get_logger(__name__)


class PluginDescriptorDTO(BaseModel):
    plugin_id: str
    name: str
    version: str
    api_version: int
    category: PluginCategory
    source: PluginSource
    source_location: str
    load_status: PluginLoadStatus
    author: str
    description: str
    capabilities: dict[str, Any] = Field(default_factory=dict)
    load_error: str | None = None


class DiscoveredPluginRecord:
    """Internal pairing of a discovery descriptor with its validated plugin class (if available)."""

    def __init__(
        self,
        descriptor: PluginDescriptorDTO,
        plugin_cls: type[BasePlugin[Any]] | None = None,
    ) -> None:
        self.descriptor = descriptor
        self.plugin_cls = plugin_cls


EntryPointsFn = Callable[..., Iterable[Any]]


def _validate_plugin_class(
    candidate: Any,
    *,
    source: PluginSource,
    source_location: str,
    expected_category: PluginCategory | None = None,
) -> DiscoveredPluginRecord:
    fallback_id = f"invalid-{Path(source_location).stem.lower().replace(' ', '-')}"[:60]
    fallback_cat: PluginCategory = expected_category or "indexers"

    if not inspect.isclass(candidate) or not issubclass(candidate, BasePlugin):
        return DiscoveredPluginRecord(
            PluginDescriptorDTO(
                plugin_id=fallback_id,
                name=getattr(candidate, "__name__", "Invalid Plugin"),
                version="0.0.0",
                api_version=0,
                category=fallback_cat,
                source=source,
                source_location=source_location,
                load_status="error",
                author="unknown",
                description="",
                load_error="Plugin entry does not subclass BasePlugin.",
            )
        )

    raw_meta = getattr(candidate, "metadata", None)
    if not isinstance(raw_meta, PluginMetadata):
        return DiscoveredPluginRecord(
            PluginDescriptorDTO(
                plugin_id=fallback_id,
                name=candidate.__name__,
                version="0.0.0",
                api_version=0,
                category=fallback_cat,
                source=source,
                source_location=source_location,
                load_status="error",
                author="unknown",
                description="",
                load_error=(
                    f"Plugin class '{candidate.__name__}' is missing a valid PluginMetadata."
                ),
            )
        )

    if expected_category is not None and raw_meta.category != expected_category:
        return DiscoveredPluginRecord(
            PluginDescriptorDTO(
                plugin_id=raw_meta.plugin_id,
                name=raw_meta.name,
                version=raw_meta.version,
                api_version=raw_meta.api_version,
                category=raw_meta.category,
                source=source,
                source_location=source_location,
                load_status="error",
                author=raw_meta.author,
                description=raw_meta.description,
                capabilities=dict(raw_meta.capabilities),
                load_error=(
                    f"Plugin category '{raw_meta.category}' does not match entry-point group "
                    f"category '{expected_category}'."
                ),
            )
        )

    if raw_meta.api_version != PLUGIN_API_VERSION:
        return DiscoveredPluginRecord(
            PluginDescriptorDTO(
                plugin_id=raw_meta.plugin_id,
                name=raw_meta.name,
                version=raw_meta.version,
                api_version=raw_meta.api_version,
                category=raw_meta.category,
                source=source,
                source_location=source_location,
                load_status="incompatible",
                author=raw_meta.author,
                description=raw_meta.description,
                capabilities=dict(raw_meta.capabilities),
                load_error=(
                    f"Incompatible plugin api_version={raw_meta.api_version}; "
                    f"host supports api_version={PLUGIN_API_VERSION}."
                ),
            )
        )

    expected_base = CATEGORY_BASE_CLASSES[raw_meta.category]
    if not issubclass(candidate, expected_base):
        return DiscoveredPluginRecord(
            PluginDescriptorDTO(
                plugin_id=raw_meta.plugin_id,
                name=raw_meta.name,
                version=raw_meta.version,
                api_version=raw_meta.api_version,
                category=raw_meta.category,
                source=source,
                source_location=source_location,
                load_status="error",
                author=raw_meta.author,
                description=raw_meta.description,
                capabilities=dict(raw_meta.capabilities),
                load_error=(
                    f"Plugin '{raw_meta.plugin_id}' declares category '{raw_meta.category}' "
                    f"but does not subclass {expected_base.__name__}."
                ),
            )
        )

    config_schema = getattr(candidate, "config_schema", None)
    if not inspect.isclass(config_schema) or not issubclass(config_schema, PluginConfigSchema):
        return DiscoveredPluginRecord(
            PluginDescriptorDTO(
                plugin_id=raw_meta.plugin_id,
                name=raw_meta.name,
                version=raw_meta.version,
                api_version=raw_meta.api_version,
                category=raw_meta.category,
                source=source,
                source_location=source_location,
                load_status="error",
                author=raw_meta.author,
                description=raw_meta.description,
                capabilities=dict(raw_meta.capabilities),
                load_error=(
                    f"Plugin '{raw_meta.plugin_id}' must define config_schema subclassing "
                    "PluginConfigSchema."
                ),
            )
        )

    return DiscoveredPluginRecord(
        PluginDescriptorDTO(
            plugin_id=raw_meta.plugin_id,
            name=raw_meta.name,
            version=raw_meta.version,
            api_version=raw_meta.api_version,
            category=raw_meta.category,
            source=source,
            source_location=source_location,
            load_status="available",
            author=raw_meta.author,
            description=raw_meta.description,
            capabilities=dict(raw_meta.capabilities),
            load_error=None,
        ),
        plugin_cls=candidate,
    )


def _discover_from_entry_points(
    entry_points_fn: EntryPointsFn,
) -> list[DiscoveredPluginRecord]:
    records: list[DiscoveredPluginRecord] = []
    for category, group in PLUGIN_ENTRY_POINT_GROUPS.items():
        try:
            eps = list(entry_points_fn(group=group))
        except Exception as exc:
            logger.warning(
                "plugin_entry_points_scan_failed", group=group, error=redact_string(str(exc))
            )
            continue
        for ep in eps:
            ep_name = str(getattr(ep, "name", "unknown"))
            ep_value = str(getattr(ep, "value", ep_name))
            source_loc = f"entrypoint:{group}:{ep_name} ({ep_value})"
            try:
                loaded = ep.load()
            except Exception as exc:
                err_msg = redact_string(f"Failed to load entry point '{ep_name}': {exc}")
                logger.warning("plugin_entrypoint_load_error", source=source_loc, error=err_msg)
                records.append(
                    DiscoveredPluginRecord(
                        PluginDescriptorDTO(
                            plugin_id=f"error-{ep_name.lower().replace(' ', '-')}"[:60],
                            name=ep_name,
                            version="0.0.0",
                            api_version=0,
                            category=category,
                            source="package",
                            source_location=source_loc,
                            load_status="error",
                            author="unknown",
                            description="",
                            load_error=err_msg,
                        )
                    )
                )
                continue
            records.append(
                _validate_plugin_class(
                    loaded,
                    source="package",
                    source_location=source_loc,
                    expected_category=category,
                )
            )
    return records


def _extract_module_plugin_classes(module: Any) -> list[Any]:
    register_fn = getattr(module, "register_plugins", None)
    if callable(register_fn):
        return list(register_fn())
    explicit = getattr(module, "PLUGIN_CLASSES", None)
    if isinstance(explicit, (list, tuple)):
        return list(explicit)

    found: list[Any] = []
    for _name, obj in inspect.getmembers(module, inspect.isclass):
        if (
            issubclass(obj, BasePlugin)
            and obj.__module__ == module.__name__
            and not inspect.isabstract(obj)
        ):
            found.append(obj)
    return found


def _discover_from_local_dir(plugins_dir: Path) -> list[DiscoveredPluginRecord]:
    if not plugins_dir.exists() or not plugins_dir.is_dir():
        return []

    candidates: list[Path] = []
    for entry in sorted(plugins_dir.iterdir(), key=lambda p: p.name):
        if entry.name.startswith("_") or entry.name.startswith("."):
            continue
        if entry.is_file() and entry.suffix == ".py":
            candidates.append(entry)
        elif entry.is_dir() and (entry / "__init__.py").is_file():
            candidates.append(entry / "__init__.py")

    records: list[DiscoveredPluginRecord] = []
    for path in candidates:
        stem = path.parent.name if path.name == "__init__.py" else path.stem
        mod_name = f"media_harvester_local_plugin_{stem}_{abs(hash(str(path.resolve())))}"
        source_loc = str(path)
        try:
            spec = importlib.util.spec_from_file_location(mod_name, path)
            if spec is None or spec.loader is None:
                raise ImportError(f"Could not construct module spec for {path}")
            module = importlib.util.module_from_spec(spec)
            sys.modules[mod_name] = module
            spec.loader.exec_module(module)
            classes = _extract_module_plugin_classes(module)
        except Exception as exc:
            err_msg = redact_string(f"Failed to load local plugin '{path.name}': {exc}")
            logger.warning("local_plugin_load_error", path=source_loc, error=err_msg)
            records.append(
                DiscoveredPluginRecord(
                    PluginDescriptorDTO(
                        plugin_id=f"local-error-{stem.lower().replace('_', '-')}"[:60],
                        name=stem,
                        version="0.0.0",
                        api_version=0,
                        category="indexers",
                        source="local",
                        source_location=source_loc,
                        load_status="error",
                        author="unknown",
                        description="",
                        load_error=err_msg,
                    )
                )
            )
            continue

        if not classes:
            records.append(
                DiscoveredPluginRecord(
                    PluginDescriptorDTO(
                        plugin_id=f"local-empty-{stem.lower().replace('_', '-')}"[:60],
                        name=stem,
                        version="0.0.0",
                        api_version=0,
                        category="indexers",
                        source="local",
                        source_location=source_loc,
                        load_status="error",
                        author="unknown",
                        description="",
                        load_error=f"No BasePlugin classes exported by '{path.name}'.",
                    )
                )
            )
            continue

        for cls in classes:
            records.append(
                _validate_plugin_class(
                    cls,
                    source="local",
                    source_location=source_loc,
                    expected_category=None,
                )
            )
    return records


def discover_plugins(
    *,
    builtin_plugins: Sequence[type[BasePlugin[Any]]] = (),
    plugins_dir: Path | None = None,
    plugins_local_enabled: bool = True,
    entry_points_fn: EntryPointsFn | None = None,
) -> list[DiscoveredPluginRecord]:
    """Startup-only plugin discovery in precedence order: builtin > package > local."""
    records: list[DiscoveredPluginRecord] = []

    for cls in builtin_plugins:
        records.append(
            _validate_plugin_class(
                cls,
                source="builtin",
                source_location=f"builtin:{cls.__module__}.{cls.__qualname__}",
            )
        )

    ep_fn = entry_points_fn or importlib.metadata.entry_points
    records.extend(_discover_from_entry_points(ep_fn))

    if plugins_local_enabled and plugins_dir is not None:
        records.extend(_discover_from_local_dir(plugins_dir))

    return records
