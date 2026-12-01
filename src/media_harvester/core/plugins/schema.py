from __future__ import annotations

from typing import Any, Literal, get_args, get_origin

from pydantic import BaseModel, Field, SecretStr, ValidationError

from media_harvester.core.plugins.contracts import PluginCategory, PluginConfigSchema

SECRET_MASK = "********"

UiFieldType = Literal[
    "string",
    "integer",
    "number",
    "boolean",
    "enum",
    "secret",
    "string_list",
]


class UiFieldHint(BaseModel):
    key: str
    label: str
    field_type: UiFieldType
    order: int
    required: bool
    secret: bool
    placeholder: str | None = None
    help_text: str | None = None
    default: Any = None
    options: list[str] | None = None
    visible_when: dict[str, Any] | None = None


class PluginSchemaDTO(BaseModel):
    plugin_id: str
    category: PluginCategory
    api_version: int
    json_schema: dict[str, Any]
    ui_fields: list[UiFieldHint] = Field(default_factory=list)


def _annotation_contains_secret(annotation: Any) -> bool:
    if annotation is SecretStr:
        return True
    origin = get_origin(annotation)
    if origin is not None:
        return any(_annotation_contains_secret(arg) for arg in get_args(annotation))
    return False


def get_secret_field_names(config_cls: type[PluginConfigSchema]) -> frozenset[str]:
    secrets: set[str] = set()
    for name, field_info in config_cls.model_fields.items():
        extra = field_info.json_schema_extra
        ui_meta = extra.get("x-ui", {}) if isinstance(extra, dict) else {}
        if _annotation_contains_secret(field_info.annotation) or (
            isinstance(ui_meta, dict) and bool(ui_meta.get("secret"))
        ):
            secrets.add(name)
    return frozenset(secrets)


def _resolve_prop_schema(
    prop: dict[str, Any],
    defs: dict[str, Any],
) -> dict[str, Any]:
    if "$ref" in prop:
        ref_name = str(prop["$ref"]).rsplit("/", 1)[-1]
        if ref_name in defs and isinstance(defs[ref_name], dict):
            merged = dict(defs[ref_name])
            merged.update({k: v for k, v in prop.items() if k != "$ref"})
            return merged
    if "anyOf" in prop and isinstance(prop["anyOf"], list):
        non_null = [
            branch
            for branch in prop["anyOf"]
            if isinstance(branch, dict) and branch.get("type") != "null"
        ]
        if non_null:
            resolved = _resolve_prop_schema(non_null[0], defs)
            merged = dict(resolved)
            merged.update({k: v for k, v in prop.items() if k != "anyOf"})
            return merged
    return prop


def _infer_field_type(
    prop: dict[str, Any], *, is_secret: bool
) -> tuple[UiFieldType, list[str] | None]:
    if is_secret:
        return "secret", None
    if "enum" in prop and isinstance(prop["enum"], list):
        return "enum", [str(opt) for opt in prop["enum"]]
    prop_type = prop.get("type")
    if prop_type == "boolean":
        return "boolean", None
    if prop_type == "integer":
        return "integer", None
    if prop_type == "number":
        return "number", None
    if prop_type == "array":
        return "string_list", None
    return "string", None


def extract_plugin_schema(
    *,
    plugin_id: str,
    category: PluginCategory,
    api_version: int,
    config_cls: type[PluginConfigSchema],
) -> PluginSchemaDTO:
    """Convert Pydantic v2 ConfigSchema into standardized JSON Schema + ordered UiFieldHints."""
    raw_schema = config_cls.model_json_schema()
    properties: dict[str, Any] = raw_schema.get("properties", {})
    defs: dict[str, Any] = raw_schema.get("$defs", {})
    required_set = set(raw_schema.get("required", []))
    secret_fields = get_secret_field_names(config_cls)

    hints: list[UiFieldHint] = []
    for idx, (field_name, field_info) in enumerate(config_cls.model_fields.items()):
        prop_raw = properties.get(field_name, {})
        prop = _resolve_prop_schema(prop_raw if isinstance(prop_raw, dict) else {}, defs)
        extra = field_info.json_schema_extra
        ui_meta = extra.get("x-ui", {}) if isinstance(extra, dict) else {}
        if not isinstance(ui_meta, dict):
            ui_meta = {}

        is_secret = field_name in secret_fields
        field_type, options = _infer_field_type(prop, is_secret=is_secret)
        if is_secret and isinstance(prop_raw, dict):
            prop_raw["writeOnly"] = True
            prop_raw["format"] = "password"

        raw_order = ui_meta.get("order")
        order = (
            int(raw_order)
            if isinstance(raw_order, (int, float, str))
            else (idx + 1) * 10
        )
        label = str(
            ui_meta.get("label") or prop.get("title") or field_name.replace("_", " ").title()
        )
        placeholder_val = ui_meta.get("placeholder")
        help_text_val = ui_meta.get("help_text") or prop.get("description")
        visible_when_val = ui_meta.get("visible_when")
        default_val = None if is_secret else prop.get("default")

        hints.append(
            UiFieldHint(
                key=field_name,
                label=label,
                field_type=field_type,
                order=order,
                required=field_name in required_set,
                secret=is_secret,
                placeholder=str(placeholder_val) if placeholder_val is not None else None,
                help_text=str(help_text_val) if help_text_val is not None else None,
                default=default_val,
                options=options,
                visible_when=dict(visible_when_val) if isinstance(visible_when_val, dict) else None,
            )
        )

    hints.sort(key=lambda h: (h.order, h.key))
    return PluginSchemaDTO(
        plugin_id=plugin_id,
        category=category,
        api_version=api_version,
        json_schema=raw_schema,
        ui_fields=hints,
    )


def format_validation_errors(exc: ValidationError) -> dict[str, list[str]]:
    """Convert Pydantic v2 ValidationError into structured per-field error lists."""
    errors: dict[str, list[str]] = {}
    for err in exc.errors():
        loc_parts = [str(part) for part in err.get("loc", ()) if part != "__root__"]
        field_key = ".".join(loc_parts) if loc_parts else "_general"
        msg = str(err.get("msg", "Invalid value"))
        errors.setdefault(field_key, []).append(msg)
    return errors
