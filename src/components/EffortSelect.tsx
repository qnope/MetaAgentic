// The select of a reasoning effort: "Default" (null, the effort comes from elsewhere), then the allowed efforts.
import { EFFORTS, type Effort } from '../types';

interface EffortSelectProps {
  id: string;
  value: Effort | null;
  onChange: (effort: Effort | null) => void;
  className?: string;
}

const DEFAULT = '';

export function EffortSelect({ id, value, onChange, className }: EffortSelectProps) {
  return (
    <select
      id={id}
      className={className}
      value={value ?? DEFAULT}
      onChange={(event) => onChange(event.target.value === DEFAULT ? null : (event.target.value as Effort))}
    >
      <option value={DEFAULT}>Default</option>
      {EFFORTS.map((effort) => (
        <option key={effort} value={effort}>
          {effort}
        </option>
      ))}
    </select>
  );
}
