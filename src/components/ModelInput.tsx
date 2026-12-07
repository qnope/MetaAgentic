// The inputs of the settings forms: each change is saved at once, and a field shows its error under it.
import { useEffect, useId, useRef, useState, type InputHTMLAttributes, type ReactNode } from 'react';

/** A field and the error under it, as `.field` / `.err` in the prototype. */
export function Field({ error, children }: { error: string; children: ReactNode }) {
  return (
    <div className="field">
      {children}
      <span className="err">{error}</span>
    </div>
  );
}

export interface SavedInputProps extends Omit<InputHTMLAttributes<HTMLInputElement>, 'value' | 'onChange'> {
  /** The saved value. */
  value: string;
  /** Called with the text of each change. */
  onSave: (text: string) => void;
  /** Marks the input `bad` and keeps the typed text, which was not saved. */
  invalid?: boolean;
}

/**
 * An input that saves each change. While it is edited, or while its text is invalid, it shows the typed
 * text, so that a saved value that comes back late never overwrites what the user types.
 */
export function SavedInput({ value, onSave, invalid = false, className, onFocus, onBlur, ...rest }: SavedInputProps) {
  const [typed, setTyped] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);

  // A text that turns valid after the input lost the focus shows the saved value again.
  useEffect(() => {
    if (!invalid && document.activeElement !== input.current) setTyped(null);
  }, [invalid]);

  return (
    <input
      type="text"
      {...rest}
      ref={input}
      className={[className, invalid ? 'bad' : ''].filter(Boolean).join(' ') || undefined}
      value={typed ?? value}
      onFocus={(event) => {
        setTyped((text) => text ?? value);
        onFocus?.(event);
      }}
      onChange={(event) => {
        setTyped(event.target.value);
        onSave(event.target.value);
      }}
      onBlur={(event) => {
        if (!invalid) setTyped(null);
        onBlur?.(event);
      }}
    />
  );
}

export interface ModelInputProps extends Omit<SavedInputProps, 'list' | 'type'> {
  /** The models offered in the list; any other text is accepted too. */
  suggestions: string[];
}

/** The free-text model input, with the model suggestions in a datalist. */
export function ModelInput({ suggestions, ...rest }: ModelInputProps) {
  const listId = useId();
  return (
    <>
      <SavedInput {...rest} list={listId} />
      <datalist id={listId}>
        {suggestions.map((model) => (
          <option key={model} value={model} />
        ))}
      </datalist>
    </>
  );
}
