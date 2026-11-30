import { useState } from "react";

interface SecretFieldProps {
  id: string;
  label: string;
  hasValue: boolean;
  onChange: (value: string) => void;
}

export function SecretField({ id, label, hasValue, onChange }: SecretFieldProps) {
  const [value, setValue] = useState("");

  return (
    <label htmlFor={id} className="form-stack">
      <span>
        {label} {hasValue ? <small>(stored — leave blank to keep existing)</small> : null}
      </span>
      <input
        id={id}
        type="password"
        className="input"
        placeholder={hasValue ? "••••••••••••" : "Enter secret value"}
        value={value}
        onChange={(e) => {
          setValue(e.target.value);
          onChange(e.target.value);
        }}
      />
    </label>
  );
}
