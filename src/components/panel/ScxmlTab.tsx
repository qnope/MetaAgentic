// The SCXML tab: the read-only SCXML of the workflow, with the lines of the selected state highlighted.
import { useEffect, useRef, type ReactNode } from 'react';
import { scxmlLines } from '../../scxml';
import type { Selection, Workflow } from '../../types';

interface ScxmlTabProps {
  workflow: Workflow;
  selection: Selection;
  onSelect: (selection: Selection) => void;
}

/** A tag name, or an attribute with its quoted value. */
const TOKEN = /(<\/?)(\w+)|(\w+)=("[^"]*")/g;

/** The text of a line with its tag names, attribute names and values in colored spans. */
function highlight(text: string): ReactNode[] {
  const parts: ReactNode[] = [];
  let last = 0;
  for (const match of text.matchAll(TOKEN)) {
    const [whole, bracket, tag, attr, value] = match;
    const start = match.index ?? 0;
    parts.push(text.slice(last, start));
    if (tag) {
      parts.push(bracket, <span key={start} className="tag">{tag}</span>);
    } else {
      parts.push(<span key={start} className="attr">{attr}</span>, '=', <span key={`${start}v`} className="val">{value}</span>);
    }
    last = start + whole.length;
  }
  parts.push(text.slice(last));
  return parts;
}

/** The state whose lines are highlighted: the selected state, or the source of the selected transition. */
function highlightedState(selection: Selection): string | null {
  if (!selection) return null;
  return selection.type === 'state' ? selection.id : selection.from;
}

export function ScxmlTab({ workflow, selection, onSelect }: ScxmlTabProps) {
  const pre = useRef<HTMLPreElement>(null);
  const current = highlightedState(selection);
  const lines = scxmlLines(workflow);

  useEffect(() => {
    pre.current?.querySelector('.ln.hl')?.scrollIntoView({ block: 'center' });
  }, [current, workflow]);

  return (
    <pre className="scxml" ref={pre}>
      {lines.map(({ text, state }, index) => (
        <span
          key={index}
          className={state !== null && state === current ? 'ln hl' : 'ln'}
          data-state={state ?? undefined}
          onClick={state === null ? undefined : () => onSelect({ type: 'state', id: state })}
        >
          {highlight(text)}
        </span>
      ))}
    </pre>
  );
}
