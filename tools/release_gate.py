#!/usr/bin/env python3
"""Release gate: refuse to release a commit unless the CI checks that ran on that exact commit all succeeded.

    python tools/release_gate.py --repo OWNER/NAME --sha FULL_SHA          # query GitHub (needs GH_TOKEN with checks: read)
    python tools/release_gate.py --from-json check_runs.json               # offline, for tests

Why: the release workflow used to run only the plain Python tests, so a commit whose real-QGIS jobs had never run (or had failed) could be
turned into a release (external audit of 1.20.0, finding P1). The required check names below are the job names of .github/workflows/tests.yml;
tests/test_release_gate.py fails if one of them stops existing there, so renaming a job cannot silently open the gate.

A required check passes only when it exists for the SHA and its latest run concluded `success`. Missing, queued, in-progress, failed, cancelled
and skipped all refuse the release."""
import argparse
import json
import subprocess  # nosec B404 (fixed argv, no shell)
import sys

REQUIRED_CHECKS = (
    "QGIS live tests (4.2.2)",
    "QGIS live tests (4.4.0)",
    "test (ubuntu-24.04, 3.11)",
    "test (ubuntu-24.04, 3.10)",
    "test (windows-latest, 3.11)",
    "QGIS 4 enum check (plugins.qgis.org)",
)


def evaluate(check_runs, required=REQUIRED_CHECKS):
    """Returns a list of problems (empty = the gate is open). `check_runs` is the `check_runs` array of GitHub's
    GET /repos/{repo}/commits/{sha}/check-runs. When a check was re-run, the newest run decides."""
    latest = {}
    for run in check_runs:
        name = run.get("name")
        started = run.get("started_at") or ""
        if name not in latest or started >= (latest[name].get("started_at") or ""):
            latest[name] = run
    problems = []
    for name in required:
        run = latest.get(name)
        if run is None:
            problems.append(f"{name}: no run found for this commit")
        elif run.get("status") != "completed":
            problems.append(f"{name}: not finished (status {run.get('status')})")
        elif run.get("conclusion") != "success":
            problems.append(f"{name}: concluded {run.get('conclusion')}")
    return problems


def fetch_check_runs(repo, sha):
    runs, page = [], 1
    while True:
        out = subprocess.run(  # noqa: S603 -- fixed argv, values passed as separate arguments
            ["gh", "api", "-X", "GET", f"repos/{repo}/commits/{sha}/check-runs", "-f", "per_page=100", "-f", f"page={page}"],  # noqa: S607
            capture_output=True, text=True, check=True)
        batch = json.loads(out.stdout)
        runs.extend(batch.get("check_runs", []))
        if len(batch.get("check_runs", [])) < 100:
            return runs
        page += 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo")
    parser.add_argument("--sha")
    parser.add_argument("--from-json")
    args = parser.parse_args(argv)
    if args.from_json:
        with open(args.from_json, encoding="utf-8") as fh:
            data = json.load(fh)
        runs = data["check_runs"] if isinstance(data, dict) else data
    elif args.repo and args.sha:
        runs = fetch_check_runs(args.repo, args.sha)
    else:
        parser.error("give --repo and --sha, or --from-json")
    problems = evaluate(runs)
    if problems:
        print("Release refused: the required checks did not all pass for this commit.")
        for problem in problems:
            print(" -", problem)
        return 1
    print(f"Release gate open: all {len(REQUIRED_CHECKS)} required checks succeeded for this commit.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
