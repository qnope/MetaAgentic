/** The view of the graph column: the open workflow, or the references between every workflow. */
export type GraphView = 'workflow' | 'dependencies';

const VIEWS: { view: GraphView; label: string }[] = [
  { view: 'workflow', label: 'Workflow' },
  { view: 'dependencies', label: 'Dependencies' },
];

interface Props {
  view: GraphView;
  onChange: (view: GraphView) => void;
}

/** The "Workflow | Dependencies" toggle of the toolbar of the graph column. */
export default function GraphViewToggle({ view, onChange }: Props) {
  return (
    <span className="view-toggle" role="group" aria-label="Graph view">
      {VIEWS.map((v) => (
        <button
          key={v.view}
          type="button"
          className={`btn${v.view === view ? ' on' : ''}`}
          aria-pressed={v.view === view}
          onClick={() => onChange(v.view)}
        >
          {v.label}
        </button>
      ))}
    </span>
  );
}
