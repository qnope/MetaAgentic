import { describe, expect, it } from 'vitest';
import { LIBRARY_CALLS, insertAt, snippet } from './libraryCalls';

describe('libraryCalls', () => {
  it('lists the nine AgenticProject functions with a description', () => {
    expect(LIBRARY_CALLS.map((c) => c.name)).toEqual([
      'create_or_get_project',
      'specification',
      'create_specification',
      'approve_specification',
      'create_task',
      'tasks',
      'available_tasks',
      'change_state',
      'mark_as_done',
    ]);
    for (const c of LIBRARY_CALLS) expect(c.description.trim()).not.toBe('');
  });

  it('gives the Python call of a function', () => {
    expect(snippet('available_tasks', 'python')).toContain(
      'create_or_get_project("<name>").available_tasks',
    );
  });

  it('gives the bash command of a function', () => {
    expect(snippet('create_task', 'bash').startsWith(
      'python3 "$METAAGENTIC_RUNNER" project create_task',
    )).toBe(true);
  });

  it('gives the PowerShell command of a function', () => {
    expect(snippet('create_task', 'powershell').startsWith(
      'python3 $env:METAAGENTIC_RUNNER project create_task',
    )).toBe(true);
  });

  it('inserts a snippet at the cursor and returns the new cursor', () => {
    expect(insertAt('ab', 1, 'XYZ')).toEqual({ text: 'aXYZb', cursor: 4 });
  });
});
