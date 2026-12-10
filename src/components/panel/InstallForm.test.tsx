import { fireEvent, getDefaultNormalizer, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const { invoke } = vi.hoisted(() => ({ invoke: vi.fn() }));
vi.mock('@tauri-apps/api/core', () => ({ invoke }));

import { InstallForm } from './InstallForm';
import { McpTab } from './McpTab';

const written = [
  '/home/me/project/.cursor/skills/tdd-loop/SKILL.md',
  '/home/me/project/.cursor/agents/tdd-loop-develop.md',
  '/home/me/project/.cursor/mcp.json',
];

beforeEach(() => {
  invoke.mockReset();
});

function typeFolder(folder: string) {
  fireEvent.change(screen.getByLabelText('Project folder'), { target: { value: folder } });
}

describe('InstallForm', () => {
  it('shows a client choice with Claude Code first and selected, then Cursor', () => {
    render(<InstallForm workspace="dev" workflow="tdd-loop" />);

    const client = screen.getByLabelText('Client') as HTMLSelectElement;
    const options = Array.from(client.options).map((option) => [option.value, option.textContent]);
    expect(options).toEqual([
      ['claude', 'Claude Code'],
      ['cursor', 'Cursor'],
    ]);
    expect(client.value).toBe('claude');
  });

  it('shows an empty project folder field and a disabled "Install" button', () => {
    render(<InstallForm workspace="dev" workflow="tdd-loop" />);

    expect(screen.getByLabelText('Project folder')).toHaveValue('');
    expect(screen.getByRole('button', { name: 'Install' })).toBeDisabled();
  });

  it('enables "Install" once a folder is typed, and disables it again for a blank folder', () => {
    render(<InstallForm workspace="dev" workflow="tdd-loop" />);

    typeFolder('/home/me/project');
    expect(screen.getByRole('button', { name: 'Install' })).toBeEnabled();

    typeFolder('   ');
    expect(screen.getByRole('button', { name: 'Install' })).toBeDisabled();
  });

  it('invokes install_workflow with the workspace, the workflow, the target and the folder, then lists the files', async () => {
    invoke.mockResolvedValue({ files: written, warnings: [] });
    render(<InstallForm workspace="dev" workflow="tdd-loop" />);

    fireEvent.change(screen.getByLabelText('Client'), { target: { value: 'cursor' } });
    typeFolder('/home/me/project');
    fireEvent.click(screen.getByRole('button', { name: 'Install' }));

    for (const file of written) expect(await screen.findByText(file)).toBeInTheDocument();
    expect(invoke).toHaveBeenCalledWith('install_workflow', {
      workspace: 'dev',
      workflow: 'tdd-loop',
      target: 'cursor',
      folder: '/home/me/project',
    });
    expect(screen.getAllByRole('listitem').map((item) => item.textContent)).toEqual(written);
  });

  it('installs for Claude Code when the client is not changed', async () => {
    invoke.mockResolvedValue({ files: ['/p/.mcp.json'], warnings: [] });
    render(<InstallForm workspace="dev" workflow="tdd-loop" />);

    typeFolder('/p');
    fireEvent.click(screen.getByRole('button', { name: 'Install' }));

    expect(await screen.findByText('/p/.mcp.json')).toBeInTheDocument();
    expect(invoke).toHaveBeenCalledWith('install_workflow', {
      workspace: 'dev',
      workflow: 'tdd-loop',
      target: 'claude',
      folder: '/p',
    });
  });

  it('shows the written files, then each warning on its own line', async () => {
    const files = ['/p/.cursor/agents/tdd-loop-develop.md', '/p/.cursor/mcp.json'];
    const warnings = [
      'State develop: Cursor does not apply max_turns',
      'State review: Cursor does not apply the allowed tools Read, Grep',
    ];
    invoke.mockResolvedValue({ files, warnings });
    render(<InstallForm workspace="dev" workflow="tdd-loop" />);
    typeFolder('/p');
    fireEvent.click(screen.getByRole('button', { name: 'Install' }));

    await screen.findByText(warnings[1]);
    const lines = screen.getAllByRole('listitem').map((item) => item.textContent);
    expect(lines).toEqual([...files, ...warnings]);
    const [filesList, warningsList] = screen.getAllByRole('list');
    expect(Array.from(filesList.children).map((item) => item.textContent)).toEqual(files);
    expect(Array.from(warningsList.children).map((item) => item.textContent)).toEqual(warnings);
  });

  it('shows no warning section when the install returns no warning', async () => {
    invoke.mockResolvedValue({ files: ['/p/.mcp.json'], warnings: [] });
    render(<InstallForm workspace="dev" workflow="tdd-loop" />);
    typeFolder('/p');
    fireEvent.click(screen.getByRole('button', { name: 'Install' }));

    await screen.findByText('/p/.mcp.json');
    expect(screen.getAllByRole('list')).toHaveLength(1);
  });

  it('shows the error of a rejected install_workflow instead of the files', async () => {
    invoke.mockResolvedValueOnce({ files: written, warnings: [] });
    render(<InstallForm workspace="dev" workflow="tdd-loop" />);
    typeFolder('/home/me/project');
    fireEvent.click(screen.getByRole('button', { name: 'Install' }));
    await screen.findByText(written[0]);

    invoke.mockRejectedValueOnce('The state develop declares the unknown tool lint');
    fireEvent.click(screen.getByRole('button', { name: 'Install' }));

    expect(await screen.findByText('The state develop declares the unknown tool lint')).toBeInTheDocument();
    expect(screen.queryByText(written[0])).toBeNull();
  });

  it('shows the message of a rejected Error', async () => {
    invoke.mockRejectedValue(new Error('No such folder'));
    render(<InstallForm workspace="dev" workflow="tdd-loop" />);
    typeFolder('/nowhere');
    fireEvent.click(screen.getByRole('button', { name: 'Install' }));

    expect(await screen.findByText('No such folder')).toBeInTheDocument();
  });
});

describe('McpTab with the install form', () => {
  const config = { mcpServers: { 'tdd-loop': { command: 'python3', args: ['/s.py', '/tdd-loop.json'] } } };
  const formatted = JSON.stringify(config, null, 2);
  const exact = { normalizer: getDefaultNormalizer({ trim: false, collapseWhitespace: false }) };

  it('keeps the JSON and the "Copy" button, and adds the install form', async () => {
    invoke.mockResolvedValue(config);
    render(<McpTab workspace="dev" workflow="tdd-loop" />);

    expect(await screen.findByText(formatted, exact)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Copy' })).toBeInTheDocument();
    expect(screen.getByLabelText('Client')).toBeInTheDocument();
    expect(screen.getByLabelText('Project folder')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Install' })).toBeInTheDocument();
  });

  it('installs the open workflow of the tab', async () => {
    invoke.mockImplementation((command: string) => Promise.resolve(command === 'mcp_config' ? config : { files: ['/p/.mcp.json'], warnings: [] }));
    render(<McpTab workspace="dev" workflow="tdd-loop" />);
    await screen.findByText(formatted, exact);

    typeFolder('/p');
    fireEvent.click(screen.getByRole('button', { name: 'Install' }));

    expect(await screen.findByText('/p/.mcp.json')).toBeInTheDocument();
    expect(invoke).toHaveBeenCalledWith('install_workflow', {
      workspace: 'dev',
      workflow: 'tdd-loop',
      target: 'claude',
      folder: '/p',
    });
  });
});
