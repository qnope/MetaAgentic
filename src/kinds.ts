import type { StateKind } from './types';

export interface KindStyle {
  label: string;
  icon: string;
  color: string;
}

/** The icon, color and label of each kind of state, as in the prototype. */
export const KINDS: Record<StateKind, KindStyle> = {
  initial: { label: 'Initial', icon: '●', color: '#c3c9d6' },
  agent: { label: 'Agent', icon: '◆', color: '#7aa2ff' },
  box: { label: 'Box', icon: '▢', color: '#e0b45a' },
  human: { label: 'Human validation', icon: '☺', color: '#d98ad9' },
  subworkflow: { label: 'Sub-workflow', icon: '↪', color: '#5ec4c4' },
  script: { label: 'Script', icon: '❯', color: '#e08a6a' },
  final: { label: 'Final', icon: '■', color: '#6cc28b' },
};
