// Column 1: the workspaces and their workflows. Every change goes through `callTool`;
// the list itself is reloaded by the app on the event `workflow-changed`.
import { useEffect, useState, type KeyboardEvent, type MouseEvent } from 'react';
import { callTool } from '../api';
import { countStates } from '../tree';
import type { Workflow } from '../types';

/** A workspace as listed by the tool `list_workspaces`. */
export interface WorkspaceEntry {
  id: string;
  name: string;
  workflows: Workflow[];
}

export interface SidebarProps {
  workspaces: WorkspaceEntry[];
  /** The open workflow, or null. */
  active: { workspace: string; workflow: string } | null;
  onOpen: (workspace: string, workflow: string) => void;
  /** Gives the focus to the chat input. */
  onFocusChat: () => void;
}

/** The row a right click or a rename acts on: a workspace, or a workflow of a workspace. */
type Row = { workspace: string; workflow?: string };

const sameRow = (a: Row | null, b: Row) => a !== null && a.workspace === b.workspace && a.workflow === b.workflow;

/** The candidate name with the smallest n from 1 that no name uses (case-insensitive). */
function firstFreeName(names: string[], candidate: (n: number) => string): string {
  const used = new Set(names.map((name) => name.toLowerCase()));
  let n = 1;
  while (used.has(candidate(n).toLowerCase())) n++;
  return candidate(n);
}

const workspaceName = (n: number) => `Workspace ${n}`;
const workflowName = (n: number) => (n === 1 ? 'New workflow' : `New workflow ${n}`);

const MINUTE = 60 * 1000;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;

/** The time since `updated` (milliseconds since the epoch), in short words. */
export function formatUpdated(updated: number, now = Date.now()): string {
  const elapsed = now - updated;
  if (elapsed < MINUTE) return 'just now';
  if (elapsed < HOUR) return `${Math.floor(elapsed / MINUTE)} min ago`;
  if (elapsed < DAY) return `${Math.floor(elapsed / HOUR)} h ago`;
  if (elapsed < 7 * DAY) return `${Math.floor(elapsed / DAY)} d ago`;
  return new Date(updated).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
}

export function Sidebar({ workspaces, active, onOpen, onFocusChat }: SidebarProps) {
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
  const [menu, setMenu] = useState<{ row: Row; x: number; y: number } | null>(null);
  const [renaming, setRenaming] = useState<Row | null>(null);
  const [banner, setBanner] = useState('');

  useEffect(() => {
    if (!menu) return;
    const close = () => setMenu(null);
    window.addEventListener('click', close);
    return () => window.removeEventListener('click', close);
  }, [menu]);

  /** Runs a tool; shows its error as the banner. Resolves with its result, or null on an error. */
  async function run<T>(name: string, args: Record<string, unknown>): Promise<T | null> {
    try {
      const result = await callTool<T>(name, args);
      setBanner('');
      return result;
    } catch (error) {
      setBanner(error instanceof Error ? error.message : String(error));
      return null;
    }
  }

  function setOpen(workspace: string, open: boolean) {
    setCollapsed((current) => {
      const next = new Set(current);
      if (open) next.delete(workspace);
      else next.add(workspace);
      return next;
    });
  }

  function createWorkspace() {
    const name = firstFreeName(workspaces.map((ws) => ws.name), workspaceName);
    void run('create_workspace', { name });
  }

  async function createWorkflow(event: MouseEvent, ws: WorkspaceEntry) {
    event.stopPropagation();
    const name = firstFreeName(ws.workflows.map((wf) => wf.name), workflowName);
    const created = await run<Workflow>('create_workflow', { workspace: ws.id, name });
    if (!created) return;
    setOpen(ws.id, true);
    onOpen(ws.id, created.id);
    onFocusChat();
  }

  function openMenu(event: MouseEvent, row: Row) {
    event.preventDefault();
    event.stopPropagation();
    setMenu({ row, x: event.clientX, y: event.clientY });
  }

  function startRename() {
    setRenaming(menu?.row ?? null);
    setMenu(null);
  }

  function remove() {
    if (!menu) return;
    const { workspace, workflow } = menu.row;
    setMenu(null);
    if (workflow === undefined) void run('delete_workspace', { workspace });
    else void run('delete_workflow', { workspace, workflow });
  }

  function onRenameKey(event: KeyboardEvent<HTMLInputElement>, row: Row) {
    if (event.key === 'Escape') setRenaming(null);
    if (event.key !== 'Enter') return;
    const name = event.currentTarget.value;
    setRenaming(null);
    if (row.workflow === undefined) void run('rename_workspace', { workspace: row.workspace, name });
    else void run('rename_workflow', { workspace: row.workspace, workflow: row.workflow, name });
  }

  function nameOrInput(row: Row, name: string) {
    if (!sameRow(renaming, row)) return name;
    return (
      <input
        className="rename"
        autoFocus
        defaultValue={name}
        aria-label="Name"
        onClick={(event) => event.stopPropagation()}
        onKeyDown={(event) => onRenameKey(event, row)}
        onBlur={() => setRenaming(null)}
      />
    );
  }

  const workflowCount = workspaces.reduce((count, ws) => count + ws.workflows.length, 0);

  return (
    <aside className="side">
      <h2>
        Workspaces{' '}
        <button
          type="button"
          className="btn"
          style={{ padding: '1px 7px', textTransform: 'none', letterSpacing: 0 }}
          onClick={createWorkspace}
        >
          + Workspace
        </button>
      </h2>
      {banner && <div className="banner">{banner}</div>}
      <div className="side-list">
        {workspaces.map((ws) => {
          const open = !collapsed.has(ws.id);
          const wsRow: Row = { workspace: ws.id };
          return (
            <div className="proj" key={ws.id}>
              <div className="proj-h" onClick={() => setOpen(ws.id, !open)} onContextMenu={(e) => openMenu(e, wsRow)}>
                <span className="caret">{open ? '▾' : '▸'}</span>📁 {nameOrInput(wsRow, ws.name)}
                <span className="add" title="New workflow" onClick={(e) => void createWorkflow(e, ws)}>
                  +
                </span>
              </div>
              {open &&
                ws.workflows.map((wf) => {
                  const wfRow: Row = { workspace: ws.id, workflow: wf.id };
                  const isActive = active?.workspace === ws.id && active.workflow === wf.id;
                  return (
                    <div
                      key={wf.id}
                      className={`conv${isActive ? ' active' : ''}`}
                      onClick={() => onOpen(ws.id, wf.id)}
                      onContextMenu={(e) => openMenu(e, wfRow)}
                    >
                      {nameOrInput(wfRow, wf.name)}
                      <small>
                        {countStates(wf.states)} states · {formatUpdated(wf.updated)}
                      </small>
                    </div>
                  );
                })}
            </div>
          );
        })}
      </div>
      <div className="side-foot muted">{workflowCount} workflows · local</div>
      {menu && (
        <div className="menu" role="menu" style={{ position: 'fixed', left: menu.x, top: menu.y }}>
          <button type="button" role="menuitem" onClick={startRename}>
            Rename
          </button>
          <button type="button" role="menuitem" onClick={remove}>
            Delete
          </button>
        </div>
      )}
    </aside>
  );
}
