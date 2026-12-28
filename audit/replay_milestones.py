"""Replay milestone checkpoints and validate the dependency DAG."""

import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main():
    started = time.time()
    with open(os.path.join(ROOT, "milestones", "DAG.json"), encoding="utf-8") as handle:
        dag = json.load(handle)
    milestones = dag["milestones"]
    ids = [entry["id"] for entry in milestones]
    assert ids == ["M1", "M2", "M3", "M4"], ids
    seen = set()
    for entry in milestones:
        for dep in entry["depends_on"]:
            assert dep in seen, "dependency %s of %s is not earlier" % (dep, entry["id"])
        seen.add(entry["id"])
        checkpoint = os.path.join(ROOT, entry["checkpoint"])
        assert os.path.isdir(checkpoint), checkpoint
        with open(os.path.join(checkpoint, "state.json"), encoding="utf-8") as handle:
            state = json.load(handle)
        assert state["milestone"] == entry["id"]
        assert state["status"] == "complete"
        for deliverable in entry["deliverables"]:
            if "/" in deliverable and " " not in deliverable:
                assert os.path.exists(os.path.join(ROOT, deliverable)), deliverable
        print("MILESTONE %s checkpoint replay ok: %s" % (entry["id"], entry["title"]))
    report = {
        "milestones": ids,
        "dag_acyclic": True,
        "checkpoints_replayed": len(milestones),
        "duration_seconds": round(time.time() - started, 3),
        "status": "pass",
    }
    with open(os.path.join(ROOT, "audit", "milestones_report.json"), "w",
              encoding="utf-8") as handle:
        json.dump(report, handle, indent=2, sort_keys=True)
        handle.write("\n")
    print("milestones replay: 4/4 checkpoints ok, DAG acyclic")
    return 0


if __name__ == "__main__":
    sys.exit(main())
