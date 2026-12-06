"""Promote tested code to production, keep a release history, and roll back safely.

    python ops/release/release.py plan                         # what main would change, and who must approve
    python ops/release/release.py promote --approve restaurant,retail           # dry run
    python ops/release/release.py promote --approve restaurant,retail --execute # pushes; Dokploy then deploys
    python ops/release/release.py history
    python ops/release/release.py rollback --to release-20261205-1200 [--execute]

Nothing is pushed without --execute. Production is never force-pushed.
There is ONE backend and ONE web app: every release redeploys all industries. Approval is per affected
industry so that someone has looked at each one, not because they deploy separately.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ops" / "industry"))
import impact as industry_impact  # noqa: E402

MIGRATIONS = "backend/alembic/versions"
REQUIRED_CHECK = "release-gate"


def git(*args: str, cwd: Path = ROOT) -> str:
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True, encoding="utf-8").stdout.strip()


def ci_passed(sha: str) -> tuple[bool, str]:
    """True only when the release-gate job of a CI run for exactly this commit succeeded."""
    if not shutil.which("gh"):
        return False, "GitHub CLI (gh) is not installed, so CI cannot be checked"
    res = subprocess.run(
        ["gh", "api", f"repos/{{owner}}/{{repo}}/commits/{sha}/check-runs?check_name={REQUIRED_CHECK}&per_page=50"],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
    )
    if res.returncode:
        return False, f"could not read CI results: {res.stderr.strip()[:200]}"
    runs = json.loads(res.stdout).get("check_runs", [])
    if not runs:
        return False, f"no {REQUIRED_CHECK} result for {sha[:10]}"
    bad = [r for r in runs if r.get("conclusion") != "success"]
    if bad:
        return False, f"{REQUIRED_CHECK} is {bad[0].get('conclusion') or bad[0].get('status')} for {sha[:10]}"
    return True, f"{REQUIRED_CHECK} passed for {sha[:10]}"


def describe(base: str, target: str) -> dict:
    files = industry_impact.changed_files(base, target)
    report = industry_impact.impact(files)
    report.update(
        commits=git("log", "--oneline", f"{base}..{target}").splitlines(),
        migrations=[f for f in files if f.startswith(MIGRATIONS)],
        files=len(files),
    )
    return report


def show(report: dict) -> None:
    print(f"Commits to release: {len(report['commits'])}   files changed: {report['files']}")
    for line in report["commits"][:30]:
        print("  " + line)
    print("Industries affected: " + (", ".join(report["industries"]) or "none (documentation only)"))
    for reason in report["reasons"][:12]:
        print("  because " + reason)
    if len(report["reasons"]) > 12:
        print(f"  … and {len(report['reasons']) - 12} more shared files")
    print("Migrations in this release: " + (", ".join(Path(m).name for m in report["migrations"]) or "none"))
    if report["migrations"]:
        print("  Take and verify a backup before promoting.")


def in_temp_worktree(start: str):
    path = Path(tempfile.mkdtemp(prefix="ribdigi-release-"))
    git("worktree", "add", "--detach", str(path), start)
    return path


def remove_worktree(path: Path) -> None:
    subprocess.run(["git", "-C", str(ROOT), "worktree", "remove", "--force", str(path)], capture_output=True)


def stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M")


def cmd_plan(args) -> int:
    target = git("rev-parse", args.target)
    show(describe(args.production, target))
    ok, why = ci_passed(target)
    print(("CI: " if ok else "CI NOT READY: ") + why)
    return 0


def cmd_promote(args) -> int:
    target = git("rev-parse", args.target)
    report = describe(args.production, target)
    show(report)
    if not report["commits"]:
        print("Nothing to release.")
        return 0
    approved = {a.strip() for a in (args.approve or "").split(",") if a.strip()}
    missing = sorted(set(report["industries"]) - approved)
    if missing:
        print("REFUSED: approval missing for " + ", ".join(missing) + " (use --approve)")
        return 2
    ok, why = ci_passed(target)
    if not ok:
        print("REFUSED: " + why)
        return 2
    tree = in_temp_worktree(args.production)
    try:
        previous = git("rev-parse", "HEAD", cwd=tree)
        git("merge", "--no-ff", "--no-edit", "-m", f"Release {target[:10]} to production", target, cwd=tree)
        if git("rev-parse", "HEAD^{tree}", cwd=tree) != git("rev-parse", f"{target}^{{tree}}"):
            print("REFUSED: the merged tree differs from the tested commit. Merge production into main, let CI pass, then retry.")
            return 2
        tag = f"release-{stamp()}"
        note = f"tested={target}\nprevious={previous}\nindustries={','.join(report['industries'])}\napproved={','.join(sorted(approved))}"
        if not args.execute:
            print(f"Dry run OK. With --execute this pushes {tag} to production (previous {previous[:10]}).")
            return 0
        git("tag", "-a", tag, "-m", note, cwd=tree)
        git("push", "--atomic", "origin", "HEAD:production", f"refs/tags/{tag}", cwd=tree)
        print(f"Pushed {tag}. Watch the Dokploy deploy, then check /api/v1/health/ready.")
        print(f"If it is bad: python ops/release/release.py rollback --to {previous} --execute")
        return 0
    finally:
        remove_worktree(tree)


def cmd_history(_args) -> int:
    out = git("tag", "--list", "release-*", "rollback-*", "--sort=-creatordate", "--format=%(refname:short)%0a%(contents)")
    print(out or "No releases recorded yet.")
    return 0


def cmd_rollback(args) -> int:
    """New commit on production holding the old code but every newer migration file.

    Start-up runs `alembic upgrade head` and exits in production if the database is at a revision the
    code does not know. Keeping the migration files lets old code start on the newer (additive) schema.
    """
    goal = git("rev-parse", f"{args.to}^{{commit}}")
    tree = in_temp_worktree(args.production)
    try:
        previous = git("rev-parse", "HEAD", cwd=tree)
        git("rm", "-rq", ".", cwd=tree)
        git("checkout", goal, "--", ".", cwd=tree)
        newer = git("diff", "--name-only", "--diff-filter=A", goal, previous, "--", MIGRATIONS).splitlines()
        if newer:
            git("checkout", previous, "--", *newer, cwd=tree)
        heads = subprocess.run([sys.executable, "-m", "alembic", "heads"], cwd=tree / "backend", capture_output=True, text=True)
        if heads.returncode or len([h for h in heads.stdout.splitlines() if h.strip()]) != 1:
            print("REFUSED: the old code cannot load the newer migrations:\n" + (heads.stderr or heads.stdout)[-1500:])
            return 2
        git("add", "-A", cwd=tree)
        git("commit", "-q", "-m", f"Roll back production to {goal[:10]} (keeping {len(newer)} newer migration files)", cwd=tree)
        print(f"Rollback commit ready. Code of {goal[:10]}; migrations kept: {len(newer)}; alembic head: {heads.stdout.strip()}")
        print("The database is not downgraded and no data is removed.")
        if not args.execute:
            print("Dry run. Add --execute to push it; Dokploy then redeploys.")
            return 0
        tag = f"rollback-{stamp()}"
        git("tag", "-a", tag, "-m", f"to={goal}\nfrom={previous}", cwd=tree)
        git("push", "--atomic", "origin", "HEAD:production", f"refs/tags/{tag}", cwd=tree)
        print(f"Pushed {tag}.")
        return 0
    finally:
        remove_worktree(tree)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--production", default="origin/production")
    sub = parser.add_subparsers(dest="command", required=True)
    for name, func in (("plan", cmd_plan), ("promote", cmd_promote)):
        p = sub.add_parser(name)
        p.add_argument("--target", default="origin/main")
        p.set_defaults(func=func)
    sub.choices["promote"].add_argument("--approve", default="")
    sub.choices["promote"].add_argument("--execute", action="store_true")
    sub.add_parser("history").set_defaults(func=cmd_history)
    p = sub.add_parser("rollback")
    p.add_argument("--to", required=True)
    p.add_argument("--execute", action="store_true")
    p.set_defaults(func=cmd_rollback)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
