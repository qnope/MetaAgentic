import { fireEvent, renderHook } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { Selection } from '../types';
import { useDeleteKey } from './useDeleteKey';

const onDelete = vi.fn();

function listen(selection: Selection) {
  return renderHook(({ current }) => useDeleteKey(current, onDelete), { initialProps: { current: selection } });
}

/** Adds a field of the given tag to the document and gives it the focus. */
function focusedField(tag: 'input' | 'textarea' | 'select'): HTMLElement {
  const field = document.createElement(tag);
  document.body.appendChild(field);
  field.focus();
  return field;
}

afterEach(() => {
  onDelete.mockReset();
  document.body.innerHTML = '';
});

describe('useDeleteKey', () => {
  it('B1: deletes the selected state on Delete pressed outside any field', () => {
    listen({ type: 'state', id: 'research' });

    fireEvent.keyDown(document.body, { key: 'Delete' });

    expect(onDelete).toHaveBeenCalledWith({ type: 'state', id: 'research' });
  });

  it('B2: deletes the selected transition on Backspace pressed outside any field', () => {
    listen({ type: 'transition', from: 'research', idx: 1 });

    fireEvent.keyDown(document.body, { key: 'Backspace' });

    expect(onDelete).toHaveBeenCalledWith({ type: 'transition', from: 'research', idx: 1 });
  });

  it.each(['input', 'textarea', 'select'] as const)('B3: deletes nothing on Delete or Backspace in a %s', (tag) => {
    listen({ type: 'state', id: 'research' });
    const field = focusedField(tag);

    fireEvent.keyDown(field, { key: 'Delete' });
    fireEvent.keyDown(field, { key: 'Backspace' });

    expect(onDelete).not.toHaveBeenCalled();
  });

  it('deletes nothing when nothing is selected', () => {
    listen(null);

    fireEvent.keyDown(document.body, { key: 'Delete' });

    expect(onDelete).not.toHaveBeenCalled();
  });

  it('deletes nothing on another key', () => {
    listen({ type: 'state', id: 'research' });

    fireEvent.keyDown(document.body, { key: 'a' });

    expect(onDelete).not.toHaveBeenCalled();
  });

  it('deletes the latest selection and stops listening once unmounted', () => {
    const { rerender, unmount } = listen({ type: 'state', id: 'research' });
    rerender({ current: { type: 'state', id: 'team' } });

    fireEvent.keyDown(document.body, { key: 'Delete' });
    unmount();
    fireEvent.keyDown(document.body, { key: 'Delete' });

    expect(onDelete).toHaveBeenCalledTimes(1);
    expect(onDelete).toHaveBeenCalledWith({ type: 'state', id: 'team' });
  });
});
