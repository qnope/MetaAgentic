// The error of a failed change of the graph, shown until the workflow is loaded again after a successful change.
import { useState } from 'react';
import type { Workflow } from '../types';

interface ErrorOf {
  workflow: Workflow | null;
  message: string;
}

/**
 * The message of the last failed change of `workflow`, and the function that sets it ('' clears it). A new
 * `workflow` object, loaded after a successful change, clears it.
 */
export function useWorkflowError(workflow: Workflow | null): [string, (message: string) => void] {
  const [error, setError] = useState<ErrorOf>({ workflow: null, message: '' });
  const message = error.workflow === workflow ? error.message : '';
  return [message, (next: string) => setError({ workflow, message: next })];
}
