"""Tests of web.py: the live web view of the runs of every project of `<home>/workflow-runs`."""
import json
import re
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.request import urlopen

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import web  # noqa: E402
from runs import Runs  # noqa: E402

HERE = Path(__file__).resolve().parent
JSDOM = HERE.parent.parent / "node_modules" / "jsdom"

# Runs the script of web.html in jsdom on the JSON given, then prints, by run, the classes of each `g` of a state
# and the path and the label box of each arrow.
RENDER = r"""
const fs = require('fs');
const { JSDOM } = require(process.argv[2]);
const html = fs.readFileSync(process.argv[3], 'utf8');
const json = fs.readFileSync(process.argv[4], 'utf8');
const dom = new JSDOM(html, {
  runScripts: 'dangerously',
  beforeParse(window) {
    window.fetch = async () => ({ ok: true, status: 200, text: async () => json });
    window.setInterval = () => 0;
  },
});
setTimeout(() => {
  const out = {};
  for (const card of dom.window.document.querySelectorAll('article.run')) {
    const states = {};
    for (const group of card.querySelectorAll('g[data-state]')) {
      states[group.getAttribute('data-state')] = group.getAttribute('class').split(' ');
    }
    const edges = [];
    for (const group of card.querySelectorAll('g.edge')) {
      const path = group.querySelector('path');
      const box = group.querySelector('rect');
      const text = group.querySelector('text');
      edges.push({
        d: path && path.getAttribute('d'),
        label: text && text.textContent,
        text: text && { x: Number(text.getAttribute('x')), y: Number(text.getAttribute('y')) },
        box: box && ['x', 'y', 'width', 'height'].reduce(
          (rect, key) => ({ ...rect, [key]: Number(box.getAttribute(key)) }), {}),
      });
    }
    out[card.getAttribute('data-run')] = { states, edges };
  }
  process.stdout.write(JSON.stringify(out));
}, 200);
"""


def state(id, kind="agent", x=0, y=0, transitions=(), children=(), collapsed=False):
    return {
        "id": id, "name": id.title(), "kind": kind, "position": {"x": x, "y": y},
        "model": None, "temperature": None, "tools": [], "max_turns": None, "prompt": "",
        "subworkflow": None, "collapsed": collapsed,
        "transitions": [{"event": event, "target": target, "cond": ""} for event, target in transitions],
        "children": list(children),
    }


def plan_workflow():
    """Initial -> Plan (a box: Initial -> Draft -> Edit) -> Review -> Final."""
    return {
        "id": "plan", "name": "Plan", "updated": 0,
        "settings": {"default_model": "m", "max_iterations": 10, "mode": "sequential"},
        "messages": [],
        "states": [
            state("init", "initial", 65, 0, [("", "plan")]),
            state("plan", x=0, y=60, transitions=[("done", "review")], children=[
                state("plan_init", "initial", 20, 40, [("", "draft")]),
                state("draft", x=10, y=80, transitions=[("edit", "edit")]),
                state("edit", x=10, y=180),
            ]),
            state("review", x=0, y=400, transitions=[("ok", "final")]),
            state("final", "final", x=0, y=500),
        ],
    }


def other_workflow():
    return {
        "id": "other", "name": "Other", "updated": 0, "settings": {}, "messages": [],
        "states": [
            state("start", "initial", 0, 0, [("", "work")]),
            state("work", x=0, y=50, transitions=[("ok", "end")]),
            state("end", "final", x=0, y=150),
        ],
    }


class WebTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.home = self.base / "home"
        self.home.mkdir()
        self.folder = self.home / "workflow-runs"

    def tearDown(self):
        self.tmp.cleanup()

    def runs_of(self, workflow, project):
        path = self.base / f"{workflow['id']}-{project}.json"
        path.write_text(json.dumps(workflow))
        root = self.base / project
        root.mkdir(exist_ok=True)
        return Runs(path, project_root=root, home=self.home), path

    def two_projects(self):
        alpha, _ = self.runs_of(plan_workflow(), "alpha")
        alpha.start("first")
        alpha.start("done")
        alpha.event("done", "done")
        alpha.event("done", "ok")  # finished
        beta, beta_file = self.runs_of(other_workflow(), "beta")
        beta.start("second")
        return alpha, beta, beta_file

    def by_project(self, data):
        return {project["project"]: [run["run"] for run in project["runs"]] for project in data["projects"]}

    def find(self, states, state_id):
        for item in states:
            if item["id"] == state_id:
                return item
            found = self.find(item["children"], state_id)
            if found:
                return found
        return None

    # B31
    def test_snapshot_lists_each_project_with_its_runs_not_finished(self):
        self.two_projects()
        data = web.snapshot(self.home)
        self.assertTrue(data["running"])
        self.assertEqual(self.by_project(data), {"alpha": ["first"], "beta": ["second"]})

    # B31
    def test_a_run_gives_the_graph_with_positions_sizes_transitions_current_and_boxes(self):
        alpha, _, _ = self.two_projects()
        run = web.snapshot(self.home)["projects"][0]["runs"][0]
        self.assertEqual(run["workflow"], "plan")
        self.assertEqual(run["current"], "draft")
        self.assertEqual(run["boxes"], ["plan"])
        self.assertEqual([item["id"] for item in run["states"]], ["init", "plan", "review", "final"])
        initial = self.find(run["states"], "init")
        self.assertEqual((initial["x"], initial["y"], initial["width"], initial["height"]), (65, 0, 20, 20))
        self.assertEqual(initial["kind"], "initial")
        review = self.find(run["states"], "review")
        self.assertEqual((review["x"], review["y"], review["width"], review["height"]), (0, 400, 150, 54))
        self.assertEqual(review["name"], "Review")
        self.assertEqual(review["transitions"], [{"event": "ok", "target": "final"}])
        draft = self.find(run["states"], "draft")
        self.assertEqual((draft["x"], draft["y"]), (10, 80))
        plan = self.find(run["states"], "plan")
        self.assertTrue(plan["box"])
        self.assertFalse(review["box"])
        # The box fits its children: right = 10 + 150 + 24, bottom = 180 + 54 + 24.
        self.assertEqual((plan["width"], plan["height"]), (184, 258))
        alpha.event("first", "edit")
        run = web.snapshot(self.home)["projects"][0]["runs"][0]
        self.assertEqual((run["current"], run["boxes"]), ("edit", ["plan"]))

    # B31
    def test_a_collapsed_box_is_drawn_as_a_node(self):
        workflow = plan_workflow()
        workflow["states"][1]["collapsed"] = True
        alpha, _ = self.runs_of(workflow, "alpha")
        alpha.start("first")
        plan = self.find(web.snapshot(self.home)["projects"][0]["runs"][0]["states"], "plan")
        self.assertEqual((plan["width"], plan["height"], plan["box"]), (150, 54, False))

    # B33
    def test_no_runs_folder_says_no_workflow_is_running_with_the_full_path(self):
        data = web.snapshot(self.home)
        self.assertFalse(data["running"])
        self.assertEqual(data["projects"], [])
        self.assertEqual(data["folder"], str(self.folder.resolve()))
        self.assertIn("No workflow is running", data["message"])
        self.assertIn(str(self.folder.resolve()), data["message"])

    # B33
    def test_an_empty_runs_folder_or_only_finished_runs_says_no_workflow_is_running(self):
        self.folder.mkdir()
        self.assertFalse(web.snapshot(self.home)["running"])
        alpha, _ = self.runs_of(other_workflow(), "alpha")
        alpha.start("first")
        alpha.event("first", "ok")
        data = web.snapshot(self.home)
        self.assertFalse(data["running"])
        self.assertIn(str(self.folder.resolve()), data["message"])

    # B31
    def test_a_run_whose_workflow_file_is_gone_is_listed_with_an_error(self):
        _, _, beta_file = self.two_projects()
        beta_file.unlink()
        data = web.snapshot(self.home)
        self.assertEqual(self.by_project(data), {"alpha": ["first"], "beta": ["second"]})
        beta = data["projects"][1]["runs"][0]
        self.assertIn(str(beta_file), beta["error"])
        self.assertEqual(beta["states"], [])
        self.assertNotIn("error", data["projects"][0]["runs"][0])

    # B31
    def test_a_run_file_that_cannot_be_read_is_listed_with_an_error(self):
        self.two_projects()
        broken = self.folder / "beta" / "other" / "broken.json"
        broken.write_text("{not json")
        runs = web.snapshot(self.home)["projects"][1]["runs"]
        self.assertEqual([run["run"] for run in runs], ["broken", "second"])
        self.assertIn("error", runs[0])

    # B31, B32
    def test_the_server_serves_the_page_and_the_json_of_the_runs(self):
        self.two_projects()
        http = web.server(self.home, "127.0.0.1", 0)
        thread = threading.Thread(target=http.serve_forever, daemon=True)
        thread.start()
        try:
            address = f"http://127.0.0.1:{http.server_address[1]}"
            with urlopen(address + "/api/runs") as answer:
                data = json.loads(answer.read())
            self.assertEqual(self.by_project(data), {"alpha": ["first"], "beta": ["second"]})
            with urlopen(address + "/") as answer:
                page = answer.read().decode()
        finally:
            http.shutdown()
            http.server_close()
        self.assertIn("/api/runs", page)
        # It asks the JSON again at least every 2 seconds, with no reload.
        delays = [int(delay) for delay in re.findall(r"setInterval\([^,]+,\s*(\d+)\s*\)", page)]
        self.assertTrue(delays and min(delays) <= 2000, delays)

    def render(self):
        """The drawing of each run by the script of web.html in jsdom: {run: {"states": ..., "edges": ...}}."""
        snapshot = self.base / "snapshot.json"
        snapshot.write_text(json.dumps(web.snapshot(self.home)))
        render = self.base / "render.js"
        render.write_text(RENDER)
        drawn = subprocess.run(
            ["node", str(render), str(JSDOM), str(HERE / "web.html"), str(snapshot)],
            capture_output=True, text=True, timeout=60, check=True,
        )
        return json.loads(drawn.stdout)

    def edges_of_loop(self):
        """The drawn arrows of a run of Initial -> Write -> Run, with "written" Write -> Run and "fail" Run -> Write."""
        workflow = {
            "id": "loop", "name": "Loop", "updated": 0, "settings": {}, "messages": [],
            "states": [
                state("start", "initial", 65, 0, [("", "write")]),
                state("write", x=0, y=60, transitions=[("written", "run")]),
                state("run", x=0, y=200, transitions=[("fail", "write"), ("pass", "end")]),
                state("end", "final", x=0, y=340),
            ],
        }
        runs, _ = self.runs_of(workflow, "alpha")
        runs.start("first")
        return {edge["label"]: edge for edge in self.render()["first"]["edges"] if edge["label"]}

    # B31
    def test_two_reverse_transitions_are_two_separate_curves(self):
        edges = self.edges_of_loop()
        written, fail = edges["written"], edges["fail"]
        self.assertIn("Q", written["d"])
        self.assertIn("Q", fail["d"])
        self.assertNotEqual(written["d"], fail["d"])
        # The two curves do not have the same points in reverse order: they bend to two sides.
        points = lambda d: re.findall(r"-?[\d.]+,-?[\d.]+", d)
        self.assertNotEqual(points(written["d"]), list(reversed(points(fail["d"]))))
        # A transition with no reverse one is a straight line, with no curve.
        self.assertNotIn("Q", edges["pass"]["d"])

    # B31
    def test_the_labels_of_two_reverse_transitions_do_not_overlap(self):
        edges = self.edges_of_loop()
        written, fail = edges["written"]["box"], edges["fail"]["box"]
        self.assertNotEqual((written["x"], written["y"]), (fail["x"], fail["y"]))
        apart = (written["x"] + written["width"] <= fail["x"] or fail["x"] + fail["width"] <= written["x"]
                 or written["y"] + written["height"] <= fail["y"] or fail["y"] + fail["height"] <= written["y"])
        self.assertTrue(apart, (written, fail))
        # Each label text is inside its own box.
        for name in ("written", "fail"):
            box, text = edges[name]["box"], edges[name]["text"]
            self.assertTrue(box["x"] <= text["x"] <= box["x"] + box["width"], name)
            self.assertTrue(box["y"] <= text["y"] <= box["y"] + box["height"], name)

    # B31
    def test_the_label_is_on_the_middle_of_its_own_curve(self):
        edges = self.edges_of_loop()
        for name in ("written", "fail"):
            numbers = [float(n) for n in re.findall(r"-?[\d.]+", edges[name]["d"])]
            (x0, y0, cx, cy, x2, y2) = numbers
            middle = (0.25 * x0 + 0.5 * cx + 0.25 * x2, 0.25 * y0 + 0.5 * cy + 0.25 * y2)
            box = edges[name]["box"]
            # The middle of the curve is on the border of the label box, or inside it.
            self.assertTrue(box["x"] - 0.5 <= middle[0] <= box["x"] + box["width"] + 0.5, (name, middle, box))
            self.assertTrue(box["y"] - 0.5 <= middle[1] <= box["y"] + box["height"] + 0.5, (name, middle, box))

    # B31
    def test_a_back_transition_goes_around_the_box_between_its_two_states(self):
        # The remark: Research above the box Implement above Approve, and "no" from Approve back to Research.
        workflow = {
            "id": "big", "name": "Big", "updated": 0, "settings": {}, "messages": [],
            "states": [
                state("start", "initial", 165, 0, [("", "research")]),
                state("research", x=100, y=40, transitions=[("planned", "implement")]),
                state("implement", x=0, y=120, transitions=[("done", "approve")], children=[
                    state("i_init", "initial", 20, 50, [("", "write_tests")]),
                    state("write_tests", x=70, y=44, transitions=[("written", "write_code")]),
                    state("write_code", x=300, y=44),
                    state("i_end", "final", 300, 200),
                ]),
                state("approve", "human", x=100, y=480, transitions=[("no", "research"), ("yes", "end")]),
                state("end", "final", x=100, y=600),
            ],
        }
        runs, _ = self.runs_of(workflow, "blog")
        runs.start("post")
        top = web.snapshot(self.home)["projects"][0]["runs"][0]["states"]
        pad = 16
        rects = {item["id"]: (pad + item["x"], pad + item["y"], item["width"], item["height"]) for item in top}
        edges = {edge["label"]: edge for edge in self.render()["post"]["edges"] if edge["label"]}
        no = edges["no"]
        numbers = [float(n) for n in re.findall(r"-?[\d.]+", no["d"])]
        self.assertEqual(len(numbers), 6, no["d"])
        x0, y0, cx, cy, x2, y2 = numbers
        inside = lambda px, py, r: r[0] < px < r[0] + r[2] and r[1] < py < r[1] + r[3]
        for i in range(1, 200):
            t = i / 200
            u = 1 - t
            point = (u * u * x0 + 2 * u * t * cx + t * t * x2, u * u * y0 + 2 * u * t * cy + t * t * y2)
            for name, rect in rects.items():
                self.assertFalse(inside(*point, rect), (name, point))
            for label, other in edges.items():
                if label != "no":
                    box = other["box"]
                    self.assertFalse(inside(*point, (box["x"], box["y"], box["width"], box["height"])), (label, point))
        box = no["box"]
        middle = (0.25 * x0 + 0.5 * cx + 0.25 * x2, 0.25 * y0 + 0.5 * cy + 0.25 * y2)
        self.assertTrue(box["x"] - 0.5 <= middle[0] <= box["x"] + box["width"] + 0.5, (middle, box))
        self.assertTrue(box["y"] - 0.5 <= middle[1] <= box["y"] + box["height"] + 0.5, (middle, box))
        for name, (x, y, width, height) in rects.items():
            apart = (box["x"] + box["width"] <= x or x + width <= box["x"]
                     or box["y"] + box["height"] <= y or y + height <= box["y"])
            self.assertTrue(apart, (name, box))

    # B31
    def test_the_page_highlights_the_current_state_and_its_boxes(self):
        self.two_projects()
        classes = {run: drawing["states"] for run, drawing in self.render().items()}
        self.assertEqual(set(classes), {"first", "second"})
        first = classes["first"]
        self.assertEqual(set(first), {"init", "plan", "plan_init", "draft", "edit", "review", "final"})
        self.assertIn("highlight", first["draft"])
        self.assertIn("current", first["draft"])
        self.assertIn("highlight", first["plan"])
        self.assertNotIn("current", first["plan"])
        for other in ("init", "plan_init", "edit", "review", "final"):
            self.assertNotIn("highlight", first[other], other)
            self.assertNotIn("current", first[other], other)
        second = classes["second"]
        self.assertIn("highlight", second["work"])
        self.assertIn("current", second["work"])
        for other in ("start", "end"):
            self.assertNotIn("highlight", second[other], other)


if __name__ == "__main__":
    unittest.main()
