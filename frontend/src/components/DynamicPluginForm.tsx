import { type FormEvent, useEffect, useState } from "react";
import {
  type ConnectionTestResponse,
  type PluginSchemaResponse,
  type UiFieldHint,
} from "../api/client";
import { SecretField } from "./SecretField";

interface DynamicPluginFormProps {
  schema: PluginSchemaResponse;
  initialValues?: Record<string, unknown>;
  secretFieldsSet?: string[];
  fieldErrors?: Record<string, string[]>;
  submitting?: boolean;
  testing?: boolean;
  testResult?: ConnectionTestResponse | null;
  submitLabel?: string;
  onSubmit: (values: Record<string, unknown>) => void;
  onTestConnection?: (values: Record<string, unknown>) => void;
}

function buildInitialState(
  fields: UiFieldHint[],
  initialValues?: Record<string, unknown>,
): Record<string, unknown> {
  const next: Record<string, unknown> = {};
  for (const field of fields) {
    if (field.secret) {
      next[field.key] = "";
    } else if (initialValues && field.key in initialValues && initialValues[field.key] !== undefined) {
      next[field.key] = initialValues[field.key];
    } else if (field.default !== undefined && field.default !== null) {
      next[field.key] = field.default;
    } else if (field.field_type === "boolean") {
      next[field.key] = false;
    } else if (field.field_type === "string_list") {
      next[field.key] = [];
    } else if (field.field_type === "enum" && field.options && field.options.length > 0) {
      next[field.key] = field.options[0];
    } else {
      next[field.key] = "";
    }
  }
  return next;
}

function serializePayload(
  fields: UiFieldHint[],
  values: Record<string, unknown>,
): Record<string, unknown> {
  const payload: Record<string, unknown> = {};
  for (const field of fields) {
    const raw = values[field.key];
    if (field.secret) {
      if (typeof raw === "string" && raw.length > 0) {
        payload[field.key] = raw;
      }
      continue;
    }
    if (field.field_type === "integer") {
      payload[field.key] = raw === "" || raw === undefined ? undefined : Number.parseInt(String(raw), 10);
    } else if (field.field_type === "number") {
      payload[field.key] = raw === "" || raw === undefined ? undefined : Number(raw);
    } else if (field.field_type === "boolean") {
      payload[field.key] = Boolean(raw);
    } else if (field.field_type === "string_list") {
      if (Array.isArray(raw)) {
        payload[field.key] = raw;
      } else {
        payload[field.key] = String(raw ?? "")
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean);
      }
    } else {
      payload[field.key] = raw;
    }
  }
  return payload;
}

export function DynamicPluginForm({
  schema,
  initialValues,
  secretFieldsSet = [],
  fieldErrors = {},
  submitting = false,
  testing = false,
  testResult = null,
  submitLabel = "Save Plugin",
  onSubmit,
  onTestConnection,
}: DynamicPluginFormProps) {
  const orderedFields = [...schema.ui_fields].sort((a, b) => a.order - b.order);
  const [values, setValues] = useState<Record<string, unknown>>(() =>
    buildInitialState(orderedFields, initialValues),
  );

  useEffect(() => {
    setValues(buildInitialState(orderedFields, initialValues));
    // Re-initialize only when schema plugin_id or initialValues reference changes
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [schema.plugin_id, initialValues]);

  const setField = (key: string, val: unknown) => {
    setValues((prev) => ({ ...prev, [key]: val }));
  };

  const isVisible = (field: UiFieldHint): boolean => {
    if (!field.visible_when) return true;
    return values[field.visible_when.field] === field.visible_when.equals;
  };

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    onSubmit(serializePayload(orderedFields, values));
  };

  return (
    <form onSubmit={handleSubmit} className="form-stack" data-testid={`dynamic-form-${schema.plugin_id}`}>
      {orderedFields.filter(isVisible).map((field) => {
        const errors = fieldErrors[field.key] ?? [];
        const inputId = `plugin-field-${schema.plugin_id}-${field.key}`;

        if (field.secret || field.field_type === "secret") {
          return (
            <div key={field.key} className="form-stack">
              <SecretField
                id={inputId}
                label={field.label}
                hasValue={secretFieldsSet.includes(field.key)}
                onChange={(val) => setField(field.key, val)}
              />
              {field.help_text ? <small className="instance-badge">{field.help_text}</small> : null}
              {errors.map((err) => (
                <small key={err} role="alert" style={{ color: "var(--danger)" }}>
                  {err}
                </small>
              ))}
            </div>
          );
        }

        if (field.field_type === "boolean") {
          return (
            <div key={field.key} className="form-stack">
              <label htmlFor={inputId} style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
                <input
                  id={inputId}
                  type="checkbox"
                  checked={Boolean(values[field.key])}
                  onChange={(e) => setField(field.key, e.target.checked)}
                />
                <span>{field.label}</span>
              </label>
              {field.help_text ? <small className="instance-badge">{field.help_text}</small> : null}
              {errors.map((err) => (
                <small key={err} role="alert" style={{ color: "var(--danger)" }}>
                  {err}
                </small>
              ))}
            </div>
          );
        }

        if (field.field_type === "enum" && field.options) {
          return (
            <label key={field.key} htmlFor={inputId} className="form-stack">
              <span>{field.label}</span>
              <select
                id={inputId}
                className="input"
                value={String(values[field.key] ?? "")}
                onChange={(e) => setField(field.key, e.target.value)}
              >
                {field.options.map((opt) => (
                  <option key={opt} value={opt}>
                    {opt}
                  </option>
                ))}
              </select>
              {field.help_text ? <small className="instance-badge">{field.help_text}</small> : null}
              {errors.map((err) => (
                <small key={err} role="alert" style={{ color: "var(--danger)" }}>
                  {err}
                </small>
              ))}
            </label>
          );
        }

        const isNumeric = field.field_type === "integer" || field.field_type === "number";
        const displayValue =
          field.field_type === "string_list" && Array.isArray(values[field.key])
            ? (values[field.key] as string[]).join(", ")
            : String(values[field.key] ?? "");

        return (
          <label key={field.key} htmlFor={inputId} className="form-stack">
            <span>
              {field.label}
              {field.required ? " *" : ""}
            </span>
            <input
              id={inputId}
              type={isNumeric ? "number" : "text"}
              step={field.field_type === "number" ? "any" : undefined}
              className="input"
              placeholder={field.placeholder ?? ""}
              value={displayValue}
              onChange={(e) => setField(field.key, e.target.value)}
            />
            {field.help_text ? <small className="instance-badge">{field.help_text}</small> : null}
            {errors.map((err) => (
              <small key={err} role="alert" style={{ color: "var(--danger)" }}>
                {err}
              </small>
            ))}
          </label>
        );
      })}

      {testResult ? (
        <div
          role="status"
          data-testid="connection-test-result"
          className={`badge ${testResult.ok ? "badge-ok" : "badge-error"}`}
        >
          {testResult.ok ? "Connection OK" : "Connection Failed"}: {testResult.message}
          {testResult.latency_ms !== null ? ` (${testResult.latency_ms}ms)` : ""}
        </div>
      ) : null}

      <div style={{ display: "flex", gap: "0.75rem" }}>
        {onTestConnection ? (
          <button
            type="button"
            className="btn btn-secondary"
            disabled={testing}
            onClick={() => onTestConnection(serializePayload(orderedFields, values))}
          >
            {testing ? "Testing..." : "Test Connection"}
          </button>
        ) : null}
        <button type="submit" className="btn" disabled={submitting}>
          {submitting ? "Saving..." : submitLabel}
        </button>
      </div>
    </form>
  );
}
