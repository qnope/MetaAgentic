import { describe, expect, it } from 'vitest';
import { KINDS } from './kinds';

describe('KINDS (B7)', () => {
  it('has an icon, a color and the label Script for a script step', () => {
    expect(KINDS.script.label).toBe('Script');
    expect(KINDS.script.icon).not.toBe('');
    expect(KINDS.script.color).toMatch(/^#/);
  });
});
