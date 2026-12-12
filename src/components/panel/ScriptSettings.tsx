// The settings of a script step: the Language select, the code field, the list of the AgenticProject functions
// (a click inserts the call at the cursor of the code) and the note on the exit codes of its transitions.
import { useEffect, useRef, useState } from 'react';
import { insertAt, LIBRARY_CALLS, snippet } from '../../libraryCalls';
import type { ScriptLanguage, State } from '../../types';
import { Field } from '../ModelInput';
import type { PanelTools } from './SettingsTab';

const LANGUAGES: { value: ScriptLanguage; label: string }[] = [
  { value: 'bash', label: 'Bash' },
  { value: 'powershell', label: 'PowerShell' },
  { value: 'python', label: 'Python' },
];

interface ScriptSettingsProps {
  state: State;
  tools: PanelTools;
}

export function ScriptSettings({ state, tools }: ScriptSettingsProps) {
  const language = state.language ?? 'bash';
  const saved = state.script ?? '';
  const [code, setCode] = useState(saved);
  const field = useRef<HTMLTextAreaElement>(null);
  /** Where the cursor goes after the next insertion rendered. */
  const cursor = useRef<number | null>(null);
  useEffect(() => setCode(saved), [saved, state.id]);
  useEffect(() => {
    if (cursor.current !== null) {
      field.current?.setSelectionRange(cursor.current, cursor.current);
      cursor.current = null;
    }
  }, [code]);

  const save = (text: string) => {
    if (text !== saved) void tools.run('script', 'update_state', { state: state.id, script: text });
  };

  function insert(name: string) {
    const at = field.current?.selectionStart ?? code.length;
    const next = insertAt(code, at, snippet(name, language));
    cursor.current = next.cursor;
    setCode(next.text);
    save(next.text);
  }

  return (
    <>
      <label htmlFor="f-language">Language</label>
      <Field error={tools.error('language')}>
        <select
          id="f-language"
          className={tools.invalid('language') ? 'bad' : undefined}
          value={language}
          onChange={(event) =>
            void tools.run('language', 'update_state', { state: state.id, language: event.target.value })
          }
        >
          {LANGUAGES.map(({ value, label }) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
      </Field>

      <label htmlFor="f-script">Code</label>
      <Field error={tools.error('script')}>
        <textarea
          id="f-script"
          ref={field}
          className={tools.invalid('script') ? 'bad' : undefined}
          rows={8}
          spellCheck={false}
          value={code}
          onChange={(event) => setCode(event.target.value)}
          onBlur={() => save(code)}
        />
      </Field>

      <label>Functions</label>
      <div className="trs">
        {LIBRARY_CALLS.map((call) => (
          <div className="tr" key={call.name}>
            <button className="btn" onClick={() => insert(call.name)}>
              {call.name}
            </button>
            <span className="muted">{call.description}</span>
          </div>
        ))}
      </div>

      <label>Exit codes</label>
      <span className="muted">
        The event of a transition is the exit code that follows it: the transition 0 is followed when the script exits
        with 0.
      </span>
    </>
  );
}
