import { fireEvent, getDefaultNormalizer, render, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { Workflow } from '../../types';

const { invoke } = vi.hoisted(() => ({ invoke: vi.fn() }));
vi.mock('@tauri-apps/api/core', () => ({ invoke }));

import { Panel, type PanelTab } from '../Panel';
import { McpTab } from './McpTab';

const config = {
  mcpServers: {
    'tdd-loop': {
      command: 'python3',
      args: ['/repo/mcp-servers/workflow/server.py', '/home/me/.metaagentic/dev/tdd-loop.json'],
    },
  },
};

const formatted = JSON.stringify(config, null, 2);

/** The exact text, its spaces and line breaks kept. */
const exact = { normalizer: getDefaultNormalizer({ trim: false, collapseWhitespace: false }) };

const writeText = vi.fn();

beforeEach(() => {
  invoke.mockReset();
  writeText.mockReset();
  writeText.mockResolvedValue(undefined);
  Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
});

const workflow: Workflow = {
  id: 'tdd-loop',
  name: 'TDD loop',
  updated: 0,
  settings: { default_model: 'claude-sonnet-4-5', max_iterations: 10, mode: 'sequential', default_effort: null },
  states: [],
  messages: [],
} as Workflow;

function renderPanel(tab: PanelTab) {
  return render(
    <Panel
      workspace="dev"
      workflow={workflow}
      selection={null}
      onSelect={() => {}}
      tab={tab}
      onTab={() => {}}
      workspaces={[]}
      models={[]}
      graph={{ nodes: [], edges: [] }}
      onOpen={() => {}}
    />,
  );
}

describe('Panel', () => {
  it('has a tab "MCP" after "SCXML"', () => {
    renderPanel('scxml');

    const tabs = within(screen.getByRole('tablist')).getAllByRole('tab').map((tab) => tab.textContent);
    expect(tabs.slice(-2)).toEqual(['SCXML', 'MCP']);
  });

  it('shows the MCP tab of the open workflow when "MCP" is the open tab', async () => {
    invoke.mockResolvedValue(config);
    renderPanel('mcp');

    expect(await screen.findByText(formatted, exact)).toBeInTheDocument();
    expect(invoke).toHaveBeenCalledWith('mcp_config', { workspace: 'dev', workflow: 'tdd-loop' });
  });
});

describe('McpTab', () => {
  it('shows the JSON of mcp_config formatted with 2 spaces', async () => {
    invoke.mockResolvedValue(config);
    render(<McpTab workspace="dev" workflow="tdd-loop" />);

    const shown = await screen.findByText(formatted, exact);
    expect(shown.textContent).toBe(formatted);
    expect(invoke).toHaveBeenCalledWith('mcp_config', { workspace: 'dev', workflow: 'tdd-loop' });
  });

  it('puts the shown JSON in the clipboard on a click on "Copy"', async () => {
    invoke.mockResolvedValue(config);
    render(<McpTab workspace="dev" workflow="tdd-loop" />);
    await screen.findByText(formatted, exact);

    fireEvent.click(screen.getByRole('button', { name: 'Copy' }));

    expect(writeText).toHaveBeenCalledWith(formatted);
  });

  it('draws "Copy" as a button of the app, with the class btn', async () => {
    invoke.mockResolvedValue(config);
    render(<McpTab workspace="dev" workflow="tdd-loop" />);
    await screen.findByText(formatted, exact);

    expect(screen.getByRole('button', { name: 'Copy' })).toHaveClass('btn');
  });

  it('shows the error when mcp_config fails', async () => {
    invoke.mockRejectedValue('The workflow tdd-loop does not exist in the workspace dev');
    render(<McpTab workspace="dev" workflow="tdd-loop" />);

    expect(await screen.findByText('The workflow tdd-loop does not exist in the workspace dev')).toBeInTheDocument();
    expect(screen.queryByText(formatted, exact)).toBeNull();
  });

  it('asks the config of the new workflow when the workflow changes', async () => {
    invoke.mockResolvedValue(config);
    const { rerender } = render(<McpTab workspace="dev" workflow="tdd-loop" />);
    await screen.findByText(formatted, exact);

    const other = { mcpServers: { review: { command: 'python3', args: ['/s.py', '/review.json'] } } };
    invoke.mockResolvedValue(other);
    rerender(<McpTab workspace="dev" workflow="review" />);

    expect(await screen.findByText(JSON.stringify(other, null, 2), exact)).toBeInTheDocument();
    expect(invoke).toHaveBeenLastCalledWith('mcp_config', { workspace: 'dev', workflow: 'review' });
  });
});
