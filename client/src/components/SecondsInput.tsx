import { useEffect, useState } from "react";

const DECIMAL = /^\d*\.?\d*$/;
const DIGITS = /^\d*$/;

function parseSeconds(text: string): number | null {
  if (text === "" || text === "." || !DECIMAL.test(text)) return null;
  const parsed = Number(text);
  if (!Number.isFinite(parsed)) return null;
  return parsed;
}

export function SecondsInput({
  value,
  max,
  onChange,
}: {
  value: number;
  max?: number;
  onChange: (next: number) => void;
}) {
  const [draft, setDraft] = useState<string | null>(null);
  const limit = max !== undefined && max > 0 ? max : null;
  const shown = Number.isFinite(value) ? String(value) : "";

  useEffect(() => {
    if (draft === null || limit === null) return;
    const parsed = parseSeconds(draft);
    if (parsed !== null && parsed > limit) setDraft(String(limit));
  }, [draft, limit]);

  return (
    <input
      type="text"
      inputMode="decimal"
      autoComplete="off"
      spellCheck={false}
      value={draft ?? shown}
      onFocus={() => setDraft(shown)}
      onChange={(event) => {
        const text = event.target.value;
        if (!DECIMAL.test(text)) return;
        const parsed = parseSeconds(text);
        if (parsed !== null && limit !== null && parsed > limit) {
          setDraft(String(limit));
          onChange(limit);
          return;
        }
        setDraft(text);
        if (parsed !== null) onChange(parsed);
      }}
      onBlur={() => setDraft(null)}
    />
  );
}

function parseDigits(text: string): number | null {
  if (text === "" || !DIGITS.test(text)) return null;
  const parsed = Number(text);
  if (!Number.isFinite(parsed)) return null;
  return parsed;
}

export function WholeNumberInput({
  value,
  min = 1,
  max,
  onChange,
}: {
  value: number;
  min?: number;
  max?: number;
  onChange: (next: number) => void;
}) {
  const [draft, setDraft] = useState<string | null>(null);
  const limit = max !== undefined && max > 0 ? max : null;
  const shown = Number.isFinite(value) ? String(Math.round(value)) : "";

  useEffect(() => {
    if (draft === null || limit === null) return;
    const parsed = parseDigits(draft);
    if (parsed !== null && parsed > limit) setDraft(String(limit));
  }, [draft, limit]);

  return (
    <input
      type="text"
      inputMode="numeric"
      autoComplete="off"
      spellCheck={false}
      value={draft ?? shown}
      onFocus={() => setDraft(shown)}
      onChange={(event) => {
        const text = event.target.value;
        if (!DIGITS.test(text)) return;
        const parsed = parseDigits(text);
        if (parsed !== null && limit !== null && parsed > limit) {
          setDraft(String(limit));
          onChange(limit);
          return;
        }
        setDraft(text);
        if (parsed !== null && parsed >= min) onChange(parsed);
      }}
      onBlur={() => setDraft(null)}
    />
  );
}
