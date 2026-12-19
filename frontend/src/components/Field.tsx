import { useId, type InputHTMLAttributes } from "react";

import "./Field.css";

interface Props extends InputHTMLAttributes<HTMLInputElement> {
  label: string;
  /** Field-level message from `ApiError.fieldErrors()`. */
  error?: string | undefined;
  hint?: string;
}

export function Field({ label, error, hint, ...rest }: Props) {
  const id = useId();
  const describedBy = error ? `${id}-error` : hint ? `${id}-hint` : undefined;

  return (
    <div className="field">
      <label className="field__label" htmlFor={id}>{label}</label>
      <input
        {...rest}
        id={id}
        className="field__input"
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy}
      />
      {error ? (
        <p className="field__error" id={`${id}-error`}>{error}</p>
      ) : hint ? (
        <p className="field__hint" id={`${id}-hint`}>{hint}</p>
      ) : null}
    </div>
  );
}
