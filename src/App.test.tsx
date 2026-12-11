import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import App from './App';
import { callTool, onWorkflowChanged } from './api';
import type { State, StateKind, Transition, Workflow, WorkflowChanged } from './types';

vi.mock('./api', () => ({
  callTool: vi.fn(),
  sendMessage: vi.fn(),
  modelSuggestions: vi.fn(() => Promise.resolve(['claude-sonnet-5-5'])),
  onWorkflowChanged: vi.fn(),
}));

const callToolMock = vi.mocked(callTool);
const onWorkflowChangedMock = vi.mocked(onWorkflowChanged);

/** Two non-breaking spaces per depth, as in the "Parent" select. */
const indent = (depth: number) => '  '.repeat(depth);

function state(id: string, name: string, kind: StateKind, extra: Partial<State> = {}): State {
  return {
    id,
    name,
    kind,
    position: { x: 40, y: 40 },
    model: kind === 'agent' ? 'claude-sonnet-5-5' : null,
    tools: [],
    max_turns: null,
    effort: null,
    prompt: '',
    subworkflow: null,
    transitions: [],
    children: [],
    collapsed: false,
    ...extra,
  };
}

const to = (target: string, event = ''): Transition => ({ event, target, cond: '' });

/** Top level: Initial → Research → Team (collapsed box: Initial → Writer → End) → End. */
function mainWorkflow(): Workflow {
  return {
    id: 'main',
    name: 'Main flow',
    updated: Date.now(),
    settings: { default_model: 'claude-sonnet-5-5', max_iterations: 20, mode: 'sequential', default_effort: null },
    states: [
      state('initial', 'Initial', 'initial', { transitions: [to('research')] }),
      state('research', 'Research', 'agent', { position: { x: 100, y: 40 }, transitions: [to('team', 'done')] }),
      state('team', 'Team', 'agent', {
        position: { x: 300, y: 40 },
        collapsed: true,
        transitions: [to('end', 'done')],
        children: [
          state('team-initial', 'Initial', 'initial', { transitions: [to('writer')] }),
          state('writer', 'Writer', 'agent', { position: { x: 80, y: 60 } }),
          state('team-end', 'End', 'final', { position: { x: 260, y: 60 } }),
        ],
      }),
      state('end', 'End', 'final', { position: { x: 500, y: 40 } }),
    ],
    messages: [],
  };
}

function otherWorkflow(): Workflow {
  return { ...mainWorkflow(), id: 'other', name: 'Other flow', states: [] };
}

const graph = {
  nodes: [
    { id: 'main', name: 'Main flow', workspace_id: 'ws', workspace_name: 'Workspace 1' },
    { id: 'other', name: 'Other flow', workspace_id: 'ws', workspace_name: 'Workspace 1' },
  ],
  edges: [],
};

let getWorkflow: (args: Record<string, unknown>) => Promise<unknown>;
let emitChanged: (changed: WorkflowChanged) => void;

beforeEach(() => {
  callToolMock.mockReset();
  getWorkflow = ({ workflow }) => Promise.resolve(workflow === 'other' ? otherWorkflow() : mainWorkflow());
  callToolMock.mockImplementation((name: string, args: Record<string, unknown>) => {
    if (name === 'list_workspaces') {
      return Promise.resolve([{ id: 'ws', name: 'Workspace 1', workflows: [mainWorkflow(), otherWorkflow()] }]);
    }
    if (name === 'get_workflow') return getWorkflow(args);
    if (name === 'dependency_graph') return Promise.resolve(graph);
    if (name === 'list_python_tools') return Promise.resolve([]);
    return Promise.resolve({});
  });
  onWorkflowChangedMock.mockReset();
  onWorkflowChangedMock.mockImplementation((cb) => {
    emitChanged = cb;
    return Promise.resolve(() => {});
  });
});

const calls = (tool: string) => callToolMock.mock.calls.filter(([name]) => name === tool).length;

/** Renders the app and opens "Main flow" from the sidebar. */
async function openMain() {
  const user = userEvent.setup();
  const view = render(<App />);
  await user.click(await screen.findByText('Main flow'));
  await screen.findByRole('tab', { name: 'Settings' });
  await waitFor(() => expect(document.getElementById('chatTitle')).toHaveTextContent('Main flow'));
  return { user, ...view };
}

const elementSelect = () => screen.getByRole('combobox', { name: 'Element' });
const tab = (name: string) => screen.getByRole('tab', { name });

describe('App', () => {
  it('shows the title bar, the four columns, the tabs and the "Element" select indented by depth', async () => {
    const { container } = await openMain();

    expect(container.querySelector('.titlebar')).toHaveTextContent('MetaAgentic');
    expect(container.querySelector('.side')).toHaveTextContent('Workspaces');
    expect(container.querySelector('.chat')).toHaveTextContent('Main flow');
    expect(container.querySelector('.graph svg')).not.toBeNull();
    const panel = container.querySelector('.panel') as HTMLElement;
    expect(within(panel).getAllByRole('tab').map((t) => t.textContent)).toEqual([
      'Settings',
      'Info',
      'System prompt',
      'SCXML',
      'MCP',
    ]);
    expect(within(elementSelect()).getAllByRole('option').map((o) => o.textContent)).toEqual([
      '— Workflow —',
      '● Initial',
      '◆ Research',
      '◆ Team',
      `${indent(1)}● Initial`,
      `${indent(1)}◆ Writer`,
      `${indent(1)}■ End`,
      '■ End',
    ]);
  });

  it('shows a state selected in the "Element" select everywhere and expands its collapsed parent box', async () => {
    const { user, container } = await openMain();
    expect(container.querySelector('.graph [data-id="writer"]')).toBeNull();

    await user.selectOptions(elementSelect(), 'writer');

    expect(elementSelect()).toHaveValue('writer');
    expect(container.querySelector('.graph .box[data-id="team"]')).not.toBeNull();
    expect(container.querySelector('.graph [data-id="writer"]')).toHaveClass('sel');
    expect(document.getElementById('chatCtx')).toHaveTextContent('Context: ◆Writer — your requests target this state');
    expect(container.querySelector('#f-name')).toHaveValue('Writer');
    expect(calls('update_state')).toBe(0);
  });

  it('shows the "Settings" tab when a transition is selected on the "System prompt" tab', async () => {
    const { user, container } = await openMain();
    await user.click(tab('System prompt'));
    expect(tab('System prompt')).toHaveAttribute('aria-selected', 'true');

    await user.click(container.querySelector('.graph .edge[data-from="research"] path.hit') as Element);

    expect(tab('Settings')).toHaveAttribute('aria-selected', 'true');
    expect(container.querySelector('.graph .edge[data-from="research"]')).toHaveClass('sel');
  });

  it('reloads the workspaces, the open workflow and the dependency graph on "workflow-changed"', async () => {
    await openMain();
    await waitFor(() => expect(onWorkflowChangedMock).toHaveBeenCalled());
    const before = { list: calls('list_workspaces'), get: calls('get_workflow'), graph: calls('dependency_graph') };

    await act(async () => emitChanged({ workspace: 'ws', workflow: 'main' }));

    await waitFor(() => {
      expect(calls('list_workspaces')).toBe(before.list + 1);
      expect(calls('get_workflow')).toBe(before.get + 1);
      expect(calls('dependency_graph')).toBe(before.graph + 1);
    });
    expect(callToolMock).toHaveBeenLastCalledWith('get_workflow', { workspace: 'ws', workflow: 'main' });
  });

  it('closes the open workflow when it was deleted', async () => {
    const { container } = await openMain();
    await waitFor(() => expect(onWorkflowChangedMock).toHaveBeenCalled());
    getWorkflow = () => Promise.reject(new Error('This workflow does not exist.'));

    await act(async () => emitChanged({ workspace: 'ws', workflow: 'main' }));

    await waitFor(() => expect(document.getElementById('chatTitle')).toBeNull());
    expect(container.querySelector('.conv.active')).toBeNull();
    expect(screen.queryByRole('tab', { name: 'Settings' })).toBeNull();
  });

  it('opens a node of the dependency graph in the "Workflow" view', async () => {
    const { user, container } = await openMain();

    await user.click(screen.getByRole('button', { name: 'Dependencies' }));
    const otherNode = within(container.querySelector('.graph svg') as HTMLElement).getByText('Other flow');
    await user.click(otherNode);

    await waitFor(() => expect(document.getElementById('chatTitle')).toHaveTextContent('Other flow'));
    expect(callToolMock).toHaveBeenCalledWith('get_workflow', { workspace: 'ws', workflow: 'other' });
    expect(screen.getByRole('button', { name: 'Workflow' })).toHaveAttribute('aria-pressed', 'true');
    expect(container.querySelector('.graph svg.workflow-graph')).not.toBeNull();
  });

  it('B66: draws no title bar of its own in the native window of Tauri, which already has one', async () => {
    const tauriWindow = window as unknown as Record<string, unknown>;
    tauriWindow.__TAURI_INTERNALS__ = {};
    try {
      const { container } = render(<App />);
      await screen.findByText('Main flow');

      expect(container.querySelector('.titlebar')).toBeNull();
      expect(container.querySelector('.dot')).toBeNull();
      expect(screen.queryByText('MetaAgentic')).toBeNull();
    } finally {
      delete tauriWindow.__TAURI_INTERNALS__;
    }
  });

  it('scrolls the graph to the state added with "+ Agent", placed out of view', async () => {
    const scrollIntoView = vi.fn();
    Element.prototype.scrollIntoView = scrollIntoView;
    const { user, container } = await openMain();
    const added = state('new-agent', 'New agent', 'agent', { position: { x: 900, y: 600 } });
    const answer = callToolMock.getMockImplementation()!;
    callToolMock.mockImplementation((name: string, args: Record<string, unknown>) => {
      if (name === 'add_state') return Promise.resolve(added);
      if (name === 'get_workflow') return Promise.resolve({ ...mainWorkflow(), states: [...mainWorkflow().states, added] });
      return answer(name, args);
    });

    await user.click(screen.getByRole('button', { name: '+ Agent' }));

    await waitFor(() => expect(scrollIntoView.mock.contexts).toContain(container.querySelector('.graph [data-id="new-agent"]')));
  });

  it('B1: deletes the selected state with Delete pressed outside any field, and selects nothing', async () => {
    const { user } = await openMain();
    await user.selectOptions(elementSelect(), 'research');
    (document.activeElement as HTMLElement).blur();

    await user.keyboard('{Delete}');

    expect(callToolMock).toHaveBeenCalledWith('delete_state', { workspace: 'ws', workflow: 'main', state: 'research' });
    await waitFor(() => expect(elementSelect()).toHaveValue(''));
  });

  it('B2: deletes the selected transition with Backspace, and selects nothing', async () => {
    const { user, container } = await openMain();
    await user.click(container.querySelector('.graph .edge[data-from="research"] path.hit') as Element);

    await user.keyboard('{Backspace}');

    expect(callToolMock).toHaveBeenCalledWith('delete_transition', {
      workspace: 'ws',
      workflow: 'main',
      state: 'research',
      index: 0,
    });
    await waitFor(() => expect(container.querySelector('.graph .edge.sel')).toBeNull());
  });

  it('B3: edits the text of the Name field with Backspace and deletes nothing', async () => {
    const { user, container } = await openMain();
    await user.selectOptions(elementSelect(), 'research');

    await user.click(container.querySelector('#f-name') as Element);
    await user.keyboard('{Backspace}');

    expect(container.querySelector('#f-name')).toHaveValue('Researc');
    expect(calls('delete_state')).toBe(0);
  });

  it('B4: shows the error of a refused deletion and keeps the selection', async () => {
    const { user, container } = await openMain();
    const answer = callToolMock.getMockImplementation()!;
    callToolMock.mockImplementation((name: string, args: Record<string, unknown>) =>
      name === 'delete_state' ? Promise.reject(new Error('The Initial step cannot be deleted.')) : answer(name, args),
    );
    await user.selectOptions(elementSelect(), 'initial');
    (document.activeElement as HTMLElement).blur();

    await user.keyboard('{Delete}');

    await waitFor(() => expect(container.querySelector('.graph-view > .banner')).toHaveTextContent('cannot be deleted'));
    expect(elementSelect()).toHaveValue('initial');
  });

  it('B5: keeps a renamed state selected under its new id', async () => {
    const withState = (added: State) => ({ ...mainWorkflow(), states: [...mainWorkflow().states, added] });
    getWorkflow = () => Promise.resolve(withState(state('new-agent', 'New agent', 'agent', { position: { x: 700, y: 40 } })));
    const { user, container } = await openMain();
    await waitFor(() => expect(onWorkflowChangedMock).toHaveBeenCalled());
    await user.selectOptions(elementSelect(), 'new-agent');
    getWorkflow = () => Promise.resolve(withState(state('planner', 'Planner', 'agent', { position: { x: 700, y: 40 } })));

    await user.clear(container.querySelector('#f-name') as Element);
    await user.type(container.querySelector('#f-name') as Element, 'Planner{Enter}');
    await act(async () => emitChanged({ workspace: 'ws', workflow: 'main' }));

    expect(callToolMock).toHaveBeenCalledWith('update_state', {
      workspace: 'ws',
      workflow: 'main',
      state: 'new-agent',
      name: 'Planner',
    });
    await waitFor(() => expect(elementSelect()).toHaveValue('planner'));
    expect(container.querySelector('#f-name')).toHaveValue('Planner');
    expect(container.querySelector('.graph [data-id="planner"]')).toHaveClass('sel');
  });

  it('B61: clears the banner of a failed "+ Agent" once the workflow is reloaded after a successful change', async () => {
    const { user, container } = await openMain();
    await waitFor(() => expect(onWorkflowChangedMock).toHaveBeenCalled());
    const answer = callToolMock.getMockImplementation()!;
    callToolMock.mockImplementation((name: string, args: Record<string, unknown>) =>
      name === 'add_state' ? Promise.reject(new Error('A state named "New agent" already exists.')) : answer(name, args),
    );
    await user.click(screen.getByRole('button', { name: '+ Agent' }));
    await waitFor(() => expect(container.querySelector('.graph-view > .banner')).toHaveTextContent('already exists'));

    await act(async () => emitChanged({ workspace: 'ws', workflow: 'main' }));

    await waitFor(() => expect(container.querySelector('.graph-view > .banner')).toBeNull());
  });
});
