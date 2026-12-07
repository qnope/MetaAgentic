import { beforeEach, describe, expect, it, vi } from 'vitest';

const { invoke, listen } = vi.hoisted(() => ({ invoke: vi.fn(), listen: vi.fn() }));
vi.mock('@tauri-apps/api/core', () => ({ invoke }));
vi.mock('@tauri-apps/api/event', () => ({ listen }));

import { callTool, modelSuggestions, onWorkflowChanged, sendMessage } from './api';

beforeEach(() => {
  invoke.mockReset();
  listen.mockReset();
});

describe('callTool', () => {
  it('invokes call_tool with the name and the arguments and returns its result', async () => {
    const workflow = { id: 'tdd', name: 'TDD' };
    invoke.mockResolvedValue(workflow);

    const result = await callTool('get_workflow', { workspace: 'dev', workflow: 'tdd' });

    expect(invoke).toHaveBeenCalledWith('call_tool', {
      name: 'get_workflow',
      args: { workspace: 'dev', workflow: 'tdd' },
    });
    expect(result).toEqual(workflow);
  });

  it('rejects with an Error holding the message of the command error', async () => {
    invoke.mockRejectedValue('The name is required.');

    const call = callTool('rename_workflow', { workspace: 'dev', workflow: 'tdd', name: '' });

    await expect(call).rejects.toBeInstanceOf(Error);
    await expect(call).rejects.toThrow(/^The name is required\.$/);
  });
});

describe('sendMessage', () => {
  it('invokes send_message with the workspace, the workflow, the text and the selection', async () => {
    const messages = [
      { role: 'user', text: 'Add a planner' },
      { role: 'assistant', text: 'I added {{planner}}.' },
    ];
    invoke.mockResolvedValue(messages);
    const selection = { type: 'state' as const, id: 'dev' };

    const result = await sendMessage('dev', 'tdd', 'Add a planner', selection);

    expect(invoke).toHaveBeenCalledWith('send_message', {
      workspace: 'dev',
      workflow: 'tdd',
      message: 'Add a planner',
      selection,
    });
    expect(result).toEqual(messages);
  });

  it('rejects with an Error holding the message of the command error', async () => {
    invoke.mockRejectedValue('Set METAAGENTIC_MODEL to choose the model of the assistant.');

    await expect(sendMessage('dev', 'tdd', 'Hi', null)).rejects.toThrow(
      'Set METAAGENTIC_MODEL to choose the model of the assistant.',
    );
  });
});

describe('modelSuggestions', () => {
  it('invokes model_suggestions and returns the list', async () => {
    invoke.mockResolvedValue(['claude-sonnet-5-5', 'gpt-5']);

    const result = await modelSuggestions();

    expect(invoke).toHaveBeenCalledWith('model_suggestions');
    expect(result).toEqual(['claude-sonnet-5-5', 'gpt-5']);
  });
});

describe('onWorkflowChanged', () => {
  it('listens to workflow-changed and calls the callback with the emitted payload', async () => {
    const unlisten = vi.fn();
    listen.mockResolvedValue(unlisten);
    const cb = vi.fn();

    const stop = await onWorkflowChanged(cb);

    expect(listen).toHaveBeenCalledWith('workflow-changed', expect.any(Function));
    const handler = listen.mock.calls[0][1];
    handler({ event: 'workflow-changed', id: 1, payload: { workspace: 'dev', workflow: 'tdd' } });
    expect(cb).toHaveBeenCalledWith({ workspace: 'dev', workflow: 'tdd' });
    expect(stop).toBe(unlisten);
  });
});
