// The window of the app: the title bar (in a plain browser) and the four columns of the prototype (sidebar, chat,
// graph, panel), with the selection they share. Everything is loaded again on the event `workflow-changed`.
import { useEffect, useRef, useState } from 'react';
import { callTool, modelSuggestions, onWorkflowChanged } from './api';
import Chat from './components/Chat';
import DependencyGraph, { type DependencyGraphResult } from './components/DependencyGraph';
import GraphViewToggle, { type GraphView } from './components/GraphViewToggle';
import { Panel, type PanelTab } from './components/Panel';
import { Sidebar, type WorkspaceEntry } from './components/Sidebar';
import StatusBar from './components/StatusBar';
import Toolbar from './components/Toolbar';
import { WorkflowGraph } from './components/WorkflowGraph';
import { useWorkflowError } from './components/useWorkflowError';
import { parentOf } from './tree';
import type { Selection, State, Workflow, WorkflowRef } from './types';
import { useAutoLayout } from './useAutoLayout';

const EMPTY_GRAPH: DependencyGraphResult = { nodes: [], edges: [] };

const sameRef = (a: WorkflowRef | null, b: WorkflowRef | null) =>
  a !== null && b !== null && a.workspace === b.workspace && a.workflow === b.workflow;

/** The ids of the states that hold the state `id`, from its parent up to the top level. */
function ancestorsOf(states: State[], id: string): string[] {
  const ids: string[] = [];
  for (let parent = parentOf(states, id); parent; parent = parentOf(states, parent.id)) ids.push(parent.id);
  return ids;
}

/**
 * Whether the app runs in the window of Tauri, whose native frame already shows the title "MetaAgentic" and the
 * window buttons: the title bar of the prototype stands for that frame and is drawn only in a plain browser.
 */
const inNativeWindow = () => '__TAURI_INTERNALS__' in window;

/** The state whose boxes must be drawn expanded: the selected state, or the source of the selected transition. */
const selectedStateId = (selection: Selection) =>
  selection === null ? null : selection.type === 'state' ? selection.id : selection.from;

export default function App() {
  const [workspaces, setWorkspaces] = useState<WorkspaceEntry[]>([]);
  const [graph, setGraph] = useState<DependencyGraphResult>(EMPTY_GRAPH);
  const [models, setModels] = useState<string[]>([]);
  const [open, setOpen] = useState<WorkflowRef | null>(null);
  const [workflow, setWorkflow] = useState<Workflow | null>(null);
  const [selection, setSelection] = useState<Selection>(null);
  const [tab, setTab] = useState<PanelTab>('settings');
  const [view, setView] = useState<GraphView>('workflow');
  /** The id of the element to focus as soon as it is drawn. */
  const [focusId, setFocusId] = useState<string | null>(null);
  const openRef = useRef<WorkflowRef | null>(null);
  const [graphBanner, setGraphBanner] = useWorkflowError(workflow);
  useAutoLayout(open, workflow);

  /** Loads the open workflow; closes it when it can no longer be loaded (e.g. deleted). */
  async function loadWorkflow() {
    const ref = openRef.current;
    if (!ref) return;
    try {
      const loaded = await callTool<Workflow>('get_workflow', { ...ref });
      if (sameRef(openRef.current, ref)) setWorkflow(loaded);
    } catch {
      if (sameRef(openRef.current, ref)) showWorkflow(null);
    }
  }

  function reload() {
    callTool<WorkspaceEntry[]>('list_workspaces', {}).then(setWorkspaces, () => {});
    callTool<DependencyGraphResult>('dependency_graph', {}).then(setGraph, () => {});
    void loadWorkflow();
  }

  // Loads once and listens for the whole life of the window; `reload` reads the open workflow from a ref.
  useEffect(() => {
    reload();
    modelSuggestions().then(setModels, () => {});
    let unlisten: (() => void) | null = null;
    let stopped = false;
    void onWorkflowChanged(() => reload()).then((stop) => {
      if (stopped) stop();
      else unlisten = stop;
    });
    return () => {
      stopped = true;
      unlisten?.();
    };
  }, []);

  useEffect(() => {
    if (!focusId) return;
    const element = document.getElementById(focusId);
    if (element) {
      element.focus();
      setFocusId(null);
    }
  });

  /** Shows a workflow, or none, with no selection, the "Settings" tab and the "Workflow" view. */
  function showWorkflow(ref: WorkflowRef | null) {
    openRef.current = ref;
    setOpen(ref);
    setWorkflow(null);
    setSelection(null);
    setTab('settings');
    setView('workflow');
  }

  function openWorkflow(workspace: string, id: string) {
    showWorkflow({ workspace, workflow: id });
    void loadWorkflow();
  }

  function select(next: Selection) {
    setSelection(next);
    if (next?.type === 'transition' && tab === 'prompt') setTab('settings');
  }

  function onAdded(id: string) {
    setGraphBanner('');
    setSelection({ type: 'state', id });
    setTab('settings');
    setFocusId('f-name');
    void loadWorkflow();
  }

  /** "Workspace / Workflow" by names, or by ids when the workflow is unknown. */
  function workflowLabel(ref: WorkflowRef): string {
    const ws = workspaces.find((w) => w.id === ref.workspace);
    const wf = ws?.workflows.find((w) => w.id === ref.workflow);
    return `${ws?.name ?? ref.workspace} / ${wf?.name ?? ref.workflow}`;
  }

  const shown = open && workflow ? { ref: open, workflow } : null;
  const selectedId = selectedStateId(selection);
  const expanded = shown && selectedId ? ancestorsOf(shown.workflow.states, selectedId) : [];
  const toggle = <GraphViewToggle view={view} onChange={setView} />;

  return (
    <div className="app">
      {!inNativeWindow() && (
        <div className="titlebar">
          <span className="dot" style={{ background: '#ff5f57' }} />
          <span className="dot" style={{ background: '#febc2e' }} />
          <span className="dot" style={{ background: '#28c840' }} />
          <div className="t">MetaAgentic</div>
        </div>
      )}
      <div className="cols">
        <Sidebar
          workspaces={workspaces}
          active={open}
          onOpen={openWorkflow}
          onFocusChat={() => setFocusId('prompt')}
        />
        {shown ? (
          <Chat
            key={`${shown.ref.workspace}/${shown.ref.workflow}`}
            workspace={shown.ref.workspace}
            workflow={shown.workflow}
            selection={selection}
            onSelect={select}
            onReload={reload}
          />
        ) : (
          <section className="chat">
            <div className="empty">Open a workflow or create one in the sidebar.</div>
          </section>
        )}
        <section className="right">
          {shown ? (
            <Toolbar
              workspace={shown.ref.workspace}
              workflow={shown.workflow.id}
              states={shown.workflow.states}
              onAdded={onAdded}
              onError={setGraphBanner}
            >
              <span className="sep" />
              {toggle}
              <StatusBar workflow={shown.workflow} />
            </Toolbar>
          ) : (
            <div className="toolbar">{toggle}</div>
          )}
          {view === 'dependencies' ? (
            <DependencyGraph graph={graph} open={open} onOpen={openWorkflow} />
          ) : (
            <div className="graph-view">
              {graphBanner && <div className="banner">{graphBanner}</div>}
              {shown ? (
                <WorkflowGraph
                  workspace={shown.ref.workspace}
                  workflow={shown.workflow}
                  workflowLabel={workflowLabel}
                  selection={selection}
                  onSelect={select}
                  onOpen={(ref) => openWorkflow(ref.workspace, ref.workflow)}
                  expanded={expanded}
                />
              ) : (
                <div className="graph">
                  <div className="empty-g">No workflow open.</div>
                </div>
              )}
            </div>
          )}
          {shown && (
            <Panel
              workspace={shown.ref.workspace}
              workflow={shown.workflow}
              selection={selection}
              onSelect={select}
              tab={tab}
              onTab={setTab}
              workspaces={workspaces}
              models={models}
              graph={graph}
              onOpen={openWorkflow}
            />
          )}
        </section>
      </div>
    </div>
  );
}
