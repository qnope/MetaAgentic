// A text whose `{{state-id}}` references are shown as clickable chips, as in the prototype.
import type { CSSProperties, ReactNode } from 'react';
import { KINDS } from '../kinds';
import { findState } from '../tree';
import type { Selection, State } from '../types';

export interface RichTextProps {
  text: string;
  /** The top-level states of the workflow: a reference may name a state at any depth. */
  states: State[];
  selection: Selection;
  onSelect: (selection: Selection) => void;
}

const REFERENCE = /\{\{([\w.-]+)\}\}/g;

export function RichText({ text, states, selection, onSelect }: RichTextProps) {
  const parts: ReactNode[] = [];
  let end = 0;
  for (const match of text.matchAll(REFERENCE)) {
    if (match.index > end) parts.push(text.slice(end, match.index));
    parts.push(<StateChip key={match.index} id={match[1]} states={states} selection={selection} onSelect={onSelect} />);
    end = match.index + match[0].length;
  }
  if (end < text.length) parts.push(text.slice(end));
  return <>{parts}</>;
}

interface StateChipProps extends Omit<RichTextProps, 'text'> {
  id: string;
}

function StateChip({ id, states, selection, onSelect }: StateChipProps) {
  const state = findState(states, id);
  if (!state) return <span className="chip gone">deleted state</span>;
  const { icon, color } = KINDS[state.kind];
  const selected = selection?.type === 'state' && selection.id === id;
  return (
    <span
      className={selected ? 'chip sel' : 'chip'}
      data-ref={id}
      style={{ '--c': color } as CSSProperties}
      onClick={() => onSelect({ type: 'state', id })}
    >
      <span style={{ color }}>{icon}</span>
      {state.name}
    </span>
  );
}
