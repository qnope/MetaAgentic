// Delete or Backspace pressed outside any field deletes the selected state or transition.
import { useEffect, useRef } from 'react';
import type { Selection } from '../types';

/** Whether a key pressed in `target` edits text or a choice, and so must not delete the selection. */
function isField(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  return target.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName);
}

/**
 * Calls `onDelete` with the current selection each time Delete or Backspace is pressed while the focus is outside
 * any text field, textarea or select, and something is selected.
 */
export function useDeleteKey(selection: Selection, onDelete: (selection: NonNullable<Selection>) => void) {
  const latest = useRef({ selection, onDelete });
  latest.current = { selection, onDelete };

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      const { selection: selected, onDelete: remove } = latest.current;
      if ((event.key !== 'Delete' && event.key !== 'Backspace') || !selected || isField(event.target)) return;
      event.preventDefault();
      remove(selected);
    }
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, []);
}
