from __future__ import annotations

from typing import Literal

import pytest
from pydantic import AnyHttpUrl, Field, SecretStr, ValidationError

from media_harvester.core.plugins.contracts import PLUGIN_API_VERSION, PluginConfigSchema
from media_harvester.core.plugins.schema import (
    extract_plugin_schema,
    format_validation_errors,
    get_secret_field_names,
)


class _ComplexPluginCfg(PluginConfigSchema):
    timeout: int = Field(
        default=15,
        ge=1,
        json_schema_extra={
            "x-ui": {
                "order": 30,
                "help_text": "Must be positive.",
                "visible_when": {"field": "enable_custom", "equals": True},
            }
        },
    )
    url: AnyHttpUrl = Field(
        title="Endpoint URL",
        json_schema_extra={"x-ui": {"order": 10, "placeholder": "https://api.example.com"}},
    )
    api_key: SecretStr = Field(
        title="API Secret",
        json_schema_extra={"x-ui": {"order": 20}},
    )
    mode: Literal["fast", "accurate"] = Field(
        default="fast",
        json_schema_extra={"x-ui": {"order": 25}},
    )
    enable_custom: bool = Field(
        default=False,
        json_schema_extra={"x-ui": {"order": 28}},
    )


@pytest.mark.unit
def test_extract_plugin_schema_ordering_secrets_enums_and_conditional_hints() -> None:
    dto = extract_plugin_schema(
        plugin_id="complex-test",
        category="indexers",
        api_version=PLUGIN_API_VERSION,
        config_cls=_ComplexPluginCfg,
    )
    assert [f.key for f in dto.ui_fields] == ["url", "api_key", "mode", "enable_custom", "timeout"]
    by_key = {f.key: f for f in dto.ui_fields}

    assert by_key["url"].required is True
    assert by_key["url"].placeholder == "https://api.example.com"
    assert by_key["api_key"].secret is True
    assert by_key["api_key"].field_type == "secret"
    assert by_key["api_key"].default is None
    assert by_key["mode"].field_type == "enum"
    assert by_key["mode"].options == ["fast", "accurate"]
    assert by_key["enable_custom"].field_type == "boolean"
    assert by_key["timeout"].field_type == "integer"
    assert by_key["timeout"].visible_when == {"field": "enable_custom", "equals": True}
    assert get_secret_field_names(_ComplexPluginCfg) == frozenset({"api_key"})


@pytest.mark.unit
def test_format_validation_errors_produces_structured_field_map() -> None:
    with pytest.raises(ValidationError) as exc_info:
        _ComplexPluginCfg.model_validate({"url": "not-a-url", "api_key": "k", "timeout": -5})
    field_errors = format_validation_errors(exc_info.value)
    assert "url" in field_errors
    assert "timeout" in field_errors
