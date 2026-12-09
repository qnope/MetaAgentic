// The client of the Tauri commands, used by every UI component.
import { invoke } from '@tauri-apps/api/core';
import { listen, type UnlistenFn } from '@tauri-apps/api/event';
import type { Message, Selection, WorkflowChanged } from './types';

/** Invokes a Tauri command; a failed command rejects with an Error holding its message. */
async function command<T>(name: string, args?: Record<string, unknown>): Promise<T> {
  try {
    return await (args === undefined ? invoke<T>(name) : invoke<T>(name, args));
  } catch (error) {
    throw error instanceof Error ? error : new Error(String(error));
  }
}

/** Runs a tool of the tools library by name, with its JSON arguments. */
export function callTool<T = unknown>(name: string, args: Record<string, unknown>): Promise<T> {
  return command<T>('call_tool', { name, args });
}

/** Sends a chat message to the assistant that edits the workflow; resolves with the new messages. */
export function sendMessage(
  workspace: string,
  workflow: string,
  message: string,
  selection: Selection,
): Promise<Message[]> {
  return command<Message[]>('send_message', { workspace, workflow, message, selection });
}

/** The models suggested in the model inputs. */
export function modelSuggestions(): Promise<string[]> {
  return command<string[]>('model_suggestions');
}

/** Calls `cb` on each event `workflow-changed`; resolves with the function that stops listening. */
export function onWorkflowChanged(cb: (changed: WorkflowChanged) => void): Promise<UnlistenFn> {
  return listen<WorkflowChanged>('workflow-changed', (event) => cb(event.payload));
}

/** The result of `install_workflow`: the absolute paths of the written files and the settings the client cannot apply. */
export interface InstallResult {
  files: string[];
  warnings: string[];
}

/** Installs a workflow into a project folder as a skill of the client `target` (`claude` or `cursor`). */
export function installWorkflow(
  workspace: string,
  workflow: string,
  target: string,
  folder: string,
): Promise<InstallResult> {
  return command<InstallResult>('install_workflow', { workspace, workflow, target, folder });
}
