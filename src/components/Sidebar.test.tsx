import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { callTool } from '../api';
import type { State, StateKind, Workflow } from '../types';
import { Sidebar, type WorkspaceEntry } from './Sidebar';

vi.mock('../api', () => ({ callTool: vi.fn() }));

const callToolMock = vi.mocked(callTool);

function state(id: string, kind: StateKind, children: State[] = []): State {
  return {
    id,
    name: id,
    kind,
    position: { x: 0, y: 0 },
    model: null,
    temperature: null,
    tools: [],
    max_turns: null,
    effort: null,
    prompt: '',
    subworkflow: null,
    transitions: [],
    children,
    collapsed: false,
  };
}

const HOUR = 60 * 60 * 1000;

function workflow(id: string, name: string, states: State[] = [], updated = Date.now() - 2 * HOUR): Workflow {
  return {
    id,
    name,
    updated,
    settings: { default_model: 'claude-sonnet-5-5', max_iterations: 20, mode: 'sequential', default_effort: null },
    states,
    messages: [],
  };
}

// Development holds a workflow with 4 states (Planner, Developer, and a box Review holding Checker),
// without counting the 2 Initial and 2 Final steps.
const tddDevelopment = workflow('tdd-development', 'TDD-development', [
  state('init', 'initial'),
  state('planner', 'agent'),
  state('developer', 'agent'),
  state('review', 'human', [state('review-init', 'initial'), state('checker', 'tool'), state('review-end', 'final')]),
  state('end', 'final'),
]);

function workspaces(): WorkspaceEntry[] {
  return [
    { id: 'development', name: 'Development', workflows: [tddDevelopment, workflow('tdd-bugfix', 'TDD-bugfix')] },
    { id: 'ticketing', name: 'Ticketing', workflows: [workflow('triage', 'Triage')] },
  ];
}

function renderSidebar(list: WorkspaceEntry[] = workspaces()) {
  const onOpen = vi.fn();
  const onFocusChat = vi.fn();
  render(<Sidebar workspaces={list} active={null} onOpen={onOpen} onFocusChat={onFocusChat} />);
  return { onOpen, onFocusChat, user: userEvent.setup() };
}

function workspaceRow(name: string): HTMLElement {
  return screen.getByText(name, { exact: false, selector: '.proj-h' });
}

beforeEach(() => {
  callToolMock.mockReset();
  callToolMock.mockResolvedValue({});
});

describe('Sidebar', () => {
  it('lists the workspaces and their workflows with the state count and the update time, and the caret toggles the list', async () => {
    const { user } = renderSidebar();

    expect(screen.getByRole('heading', { name: /Workspaces/ })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '+ Workspace' })).toBeInTheDocument();
    const caret = workspaceRow('Ticketing').querySelector('.caret') as HTMLElement;
    await user.click(caret);

    expect(screen.getByText('TDD-development')).toBeInTheDocument();
    expect(screen.getByText('4 states · 2 h ago')).toBeInTheDocument();
    expect(screen.getByText('TDD-bugfix')).toBeInTheDocument();
    expect(screen.queryByText('Triage')).not.toBeInTheDocument();
    expect(caret).toHaveTextContent('▸');

    await user.click(caret);

    expect(screen.getByText('Triage')).toBeInTheDocument();
    expect(caret).toHaveTextContent('▾');
  });

  it('creates a workspace with the first free name', async () => {
    const { user } = renderSidebar([{ id: 'workspace-1', name: 'Workspace 1', workflows: [] }]);

    await user.click(screen.getByRole('button', { name: '+ Workspace' }));

    expect(callToolMock).toHaveBeenCalledWith('create_workspace', { name: 'Workspace 2' });
  });

  it('creates a workflow named "New workflow" in a workspace, opens it and focuses the chat', async () => {
    const created = workflow('new-workflow', 'New workflow');
    callToolMock.mockResolvedValue(created);
    const { user, onOpen, onFocusChat } = renderSidebar();

    await user.click(within(workspaceRow('Ticketing')).getByTitle('New workflow'));

    expect(callToolMock).toHaveBeenCalledWith('create_workflow', { workspace: 'ticketing', name: 'New workflow' });
    await waitFor(() => expect(onOpen).toHaveBeenCalledWith('ticketing', 'new-workflow'));
    expect(onFocusChat).toHaveBeenCalled();
  });

  it('creates "New workflow 2" when "New workflow" is taken', async () => {
    callToolMock.mockResolvedValue(workflow('new-workflow-2', 'New workflow 2'));
    const { user, onOpen } = renderSidebar([
      { id: 'development', name: 'Development', workflows: [workflow('new-workflow', 'new workflow')] },
    ]);

    await user.click(within(workspaceRow('Development')).getByTitle('New workflow'));

    expect(callToolMock).toHaveBeenCalledWith('create_workflow', { workspace: 'development', name: 'New workflow 2' });
    await waitFor(() => expect(onOpen).toHaveBeenCalledWith('development', 'new-workflow-2'));
  });

  it('renames a workflow from the right-click menu', async () => {
    const { user } = renderSidebar();

    await user.pointer({ keys: '[MouseRight]', target: screen.getByText('TDD-bugfix') });
    await user.click(screen.getByRole('menuitem', { name: 'Rename' }));
    const input = screen.getByDisplayValue('TDD-bugfix');
    await user.clear(input);
    await user.type(input, 'Bugfix{Enter}');

    expect(callToolMock).toHaveBeenCalledWith('rename_workflow', {
      workspace: 'development',
      workflow: 'tdd-bugfix',
      name: 'Bugfix',
    });
  });

  it('renames a workspace from the right-click menu', async () => {
    const { user } = renderSidebar([{ id: 'workspace-1', name: 'Workspace 1', workflows: [] }]);

    await user.pointer({ keys: '[MouseRight]', target: workspaceRow('Workspace 1') });
    await user.click(screen.getByRole('menuitem', { name: 'Rename' }));
    const input = screen.getByDisplayValue('Workspace 1');
    await user.clear(input);
    await user.type(input, 'Ticketing{Enter}');

    expect(callToolMock).toHaveBeenCalledWith('rename_workspace', { workspace: 'workspace-1', name: 'Ticketing' });
  });

  it('shows the error of a delete as a banner', async () => {
    callToolMock.mockRejectedValue(new Error('Used by: Ticketing / Triage'));
    const { user } = renderSidebar();

    await user.pointer({ keys: '[MouseRight]', target: screen.getByText('TDD-bugfix') });
    await user.click(screen.getByRole('menuitem', { name: 'Delete' }));

    expect(callToolMock).toHaveBeenCalledWith('delete_workflow', { workspace: 'development', workflow: 'tdd-bugfix' });
    expect(await screen.findByText('Used by: Ticketing / Triage')).toHaveClass('banner');
  });

  it('deletes a workspace from the right-click menu', async () => {
    const { user } = renderSidebar();

    await user.pointer({ keys: '[MouseRight]', target: workspaceRow('Ticketing') });
    await user.click(screen.getByRole('menuitem', { name: 'Delete' }));

    expect(callToolMock).toHaveBeenCalledWith('delete_workspace', { workspace: 'ticketing' });
  });

  it('opens a workflow on a click', async () => {
    const { user, onOpen } = renderSidebar();

    await user.click(screen.getByText('Triage'));

    expect(onOpen).toHaveBeenCalledWith('ticketing', 'triage');
  });
});
