// The inputs of the settings forms: each committed change is saved, and a field shows its error under it.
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

/** The error of the tool that a button called, next to the button. */
export function ButtonError({ message }: { message: string }) {
  return message ? (
    <span className="err" role="alert">
      {message}
    </span>
  ) : null;
}

export interface SavedInputProps extends Omit<InputHTMLAttributes<HTMLInputElement>, 'value' | 'onChange'> {
  /** The saved value. */
  value: string;
  /** Called with the typed text when it is committed: Enter, or the input left. */
  onSave: (text: string) => void;
  /** Marks the input `bad` and keeps the typed text, which was not saved. */
  invalid?: boolean;
  /** Called when the saved value is committed again, which saves nothing: the field holds a valid value again. */
  onRestore?: () => void;
}

/**
 * An input that saves its text when it is committed (Enter, or the input left), never a text half typed. It
 * shows the typed text until the saved value comes back, or while the text is refused; a refused text that
 * turns valid after the input lost the focus (e.g. once another change succeeds) shows the saved value again.
 */
export function SavedInput({
  value,
  onSave,
  invalid = false,
  onRestore,
  className,
  onBlur,
  onKeyDown,
  ...rest
}: SavedInputProps) {
  const [typed, setTyped] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);
  /** The text last given to `onSave`, not saved again until it is changed. */
  const committed = useRef<string | null>(null);

  useEffect(() => {
    if (!invalid && document.activeElement !== input.current) setTyped(null);
  }, [invalid, value]);

  function commit() {
    if (typed === value) onRestore?.();
    if (typed === null || typed === value || typed === committed.current) return;
    committed.current = typed;
    onSave(typed);
  }

  return (
    <input
      type="text"
      {...rest}
      ref={input}
      className={[className, invalid ? 'bad' : ''].filter(Boolean).join(' ') || undefined}
      value={typed ?? value}
      onChange={(event) => {
        committed.current = null;
        setTyped(event.target.value);
      }}
      onKeyDown={(event) => {
        if (event.key === 'Enter') commit();
        onKeyDown?.(event);
      }}
      onBlur={(event) => {
        commit();
        if (typed === value) setTyped(null);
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
