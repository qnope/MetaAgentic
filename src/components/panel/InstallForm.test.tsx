import { fireEvent, getDefaultNormalizer, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const { invoke } = vi.hoisted(() => ({ invoke: vi.fn() }));
vi.mock('@tauri-apps/api/core', () => ({ invoke }));

import { InstallForm } from './InstallForm';
import { McpTab } from './McpTab';

const written = [
  '/home/me/project/.metaagentic/tdd-loop/execute_workflow.py',
  '/home/me/project/.metaagentic/tdd-loop/tdd-loop.json',
  '/home/me/project/.metaagentic/tdd-loop/requirements.txt',
];

beforeEach(() => {
  invoke.mockReset();
});

function typeFolder(folder: string) {
  fireEvent.change(screen.getByLabelText('Project folder'), { target: { value: folder } });
}

describe('InstallForm', () => {
  it('asks only the project folder, with no client choice', () => {
    render(<InstallForm workspace="dev" workflow="tdd-loop" />);

    expect(screen.queryByLabelText('Client')).toBeNull();
    expect(screen.queryByRole('combobox')).toBeNull();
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

  it('invokes install_workflow with the workspace, the workflow and the folder, then lists the files and the command', async () => {
    invoke.mockResolvedValue({ files: written, warnings: [] });
    render(<InstallForm workspace="dev" workflow="tdd-loop" />);

    typeFolder('/home/me/project');
    fireEvent.click(screen.getByRole('button', { name: 'Install' }));

    for (const file of written) expect(await screen.findByText(file)).toBeInTheDocument();
    expect(invoke).toHaveBeenCalledWith('install_workflow', {
      workspace: 'dev',
      workflow: 'tdd-loop',
      folder: '/home/me/project',
    });
    expect(screen.getAllByRole('listitem').map((item) => item.textContent)).toEqual(written);
    expect(
      screen.getByText(
        'python3 .metaagentic/tdd-loop/execute_workflow.py .metaagentic/tdd-loop/tdd-loop.json --client claude',
      ),
    ).toBeInTheDocument();
  });

  it('shows no command before the install', () => {
    render(<InstallForm workspace="dev" workflow="tdd-loop" />);

    expect(screen.queryByText(/execute_workflow\.py/)).toBeNull();
  });

  it('shows the error of a rejected install_workflow instead of the files and the command', async () => {
    invoke.mockResolvedValueOnce({ files: written, warnings: [] });
    render(<InstallForm workspace="dev" workflow="tdd-loop" />);
    typeFolder('/home/me/project');
    fireEvent.click(screen.getByRole('button', { name: 'Install' }));
    await screen.findByText(written[0]);

    invoke.mockRejectedValueOnce('The state develop declares the unknown tool lint');
    fireEvent.click(screen.getByRole('button', { name: 'Install' }));

    expect(await screen.findByText('The state develop declares the unknown tool lint')).toBeInTheDocument();
    expect(screen.queryByText(written[0])).toBeNull();
    expect(screen.queryByText(/execute_workflow\.py/)).toBeNull();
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
    expect(screen.queryByLabelText('Client')).toBeNull();
    expect(screen.getByLabelText('Project folder')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Install' })).toBeInTheDocument();
  });

  it('installs the open workflow of the tab', async () => {
    invoke.mockImplementation((command: string) => Promise.resolve(command === 'mcp_config' ? config : { files: ['/p/.metaagentic/tdd-loop/tdd-loop.json'], warnings: [] }));
    render(<McpTab workspace="dev" workflow="tdd-loop" />);
    await screen.findByText(formatted, exact);

    typeFolder('/p');
    fireEvent.click(screen.getByRole('button', { name: 'Install' }));

    expect(await screen.findByText('/p/.metaagentic/tdd-loop/tdd-loop.json')).toBeInTheDocument();
    expect(invoke).toHaveBeenCalledWith('install_workflow', {
      workspace: 'dev',
      workflow: 'tdd-loop',
      folder: '/p',
    });
  });
});
