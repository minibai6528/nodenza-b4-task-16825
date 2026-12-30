"""Replay milestone checkpoints and validate the dependency DAG.

Beyond DAG shape and deliverable existence, every checkpoint
verify.sh script (m1 to m4) is executed for real and must exit 0.
The report is deterministic, with no duration field, so replaying
never invalidates audit/SHA256SUMS by itself.
"""

import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main():
    with open(os.path.join(ROOT, "milestones", "DAG.json"),
              encoding="utf-8") as handle:
        dag = json.load(handle)
    milestones = dag["milestones"]
    ids = [entry["id"] for entry in milestones]
    assert ids == ["M1", "M2", "M3", "M4"], ids
    seen = set()
    env = {key: value for key, value in os.environ.items()
           if key not in ("PGHOST", "REDIS_HOST", "REQUIRE_LIVE_INFRA",
                          "API_BASE_URL")}
    for entry in milestones:
        for dep in entry["depends_on"]:
            assert dep in seen, "dependency %s of %s is not earlier" % (
                dep, entry["id"])
        seen.add(entry["id"])
        checkpoint = os.path.join(ROOT, entry["checkpoint"])
        assert os.path.isdir(checkpoint), checkpoint
        with open(os.path.join(checkpoint, "state.json"),
                  encoding="utf-8") as handle:
            state = json.load(handle)
        assert state["milestone"] == entry["id"]
        assert state["status"] == "complete"
        for deliverable in entry["deliverables"]:
            if "/" in deliverable and " " not in deliverable:
                assert os.path.exists(
                    os.path.join(ROOT, deliverable)), deliverable
        script = os.path.join(checkpoint, "verify.sh")
        assert os.path.isfile(script), script
        assert os.access(script, os.X_OK), script + " not executable"
        proc = subprocess.run(
            ["sh", script], cwd=ROOT, capture_output=True, text=True,
            timeout=600, env=env)
        tail = (proc.stdout or "").strip().splitlines()
        print("MILESTONE %s verify.sh exit %d: %s"
              % (entry["id"], proc.returncode,
                 tail[-1] if tail else ""))
        if proc.returncode != 0:
            print(proc.stdout)
            print(proc.stderr, file=sys.stderr)
            return 1
        print("MILESTONE %s checkpoint replay ok: %s"
              % (entry["id"], entry["title"]))
    report = {
        "milestones": ids,
        "dag_acyclic": True,
        "checkpoints_replayed": len(milestones),
        "verify_scripts_executed": len(milestones),
        "status": "pass",
    }
    with open(os.path.join(ROOT, "audit", "milestones_report.json"), "w",
              encoding="utf-8") as handle:
        json.dump(report, handle, indent=2, sort_keys=True)
        handle.write("\n")
    print("milestones replay: 4/4 checkpoints ok, DAG acyclic, "
          "verify scripts exit 0")
    return 0


if __name__ == "__main__":
    sys.exit(main())
