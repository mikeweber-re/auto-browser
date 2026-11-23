#!/usr/bin/env python3
"""Commit pinning for a pr-proof run manifest (run.json). Standard library only;
needs nothing but Python 3 and git, so it runs anywhere the checkout does.

  run.py start <run.json> <criterion id>
      Records the commit the checkout is on as the criterion's started_sha,
      and refuses unless that commit is the head of the run's ref.
  run.py mark <run.json> <criterion id> PASS|FAIL|BLOCKED "<observed>" [--shot <file>]...
      Records the result. PASS and FAIL refuse when the checkout moved off
      started_sha (the code changed during the test, so run it again). PASS
      refuses with no shot. BLOCKED needs no start and checks no commit.
  run.py affected <old run.json> <new sha> [--repo <path>] [--json]
      Lists the old run's criteria whose area files changed between the commit
      each was tested on and <new sha>, so a re-test run can carry only those.

The checkout is the manifest's "repo". The ref it must match is the manifest's
"ref" when set; otherwise origin/<branch> when that exists (fetched first),
else the local <branch> (a pre-push run). To test a local branch without
fetching origin, set "ref" to the local branch name. Area "files" are paths or globs
relative to the repo root. Every field this script adds or reads beyond the
original manifest (ref, areas, proves, started_sha, local_config) is optional,
so a run.json written before them still loads.
"""
import fnmatch
import json
import os
import subprocess
import sys

RESULTS = ("PASS", "FAIL", "BLOCKED")


class Refused(Exception):
    pass


def die(msg):
    raise Refused(msg)


def load(path):
    try:
        with open(os.path.expanduser(path)) as f:
            return json.load(f)
    except FileNotFoundError:
        die(f"no file at {path}")
    except json.JSONDecodeError as e:
        die(f"{path} is not valid JSON: {e}")


def save(path, run):
    # Write beside it, then swap, so a cut-off write can't leave half a manifest.
    path = os.path.expanduser(path)
    tmp = f"{path}.tmp"
    with open(tmp, "w") as f:
        json.dump(run, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, path)


def repo_path(run, override=None):
    path = override or run.get("repo")
    if not path:
        die("the manifest has no 'repo' (the checkout under test)")
    return os.path.expanduser(path)


def git_ok(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True)


def git(repo, *args):
    r = git_ok(repo, *args)
    if r.returncode:
        die(f"git {' '.join(args)} in {repo}: {r.stderr.strip()}")
    return r.stdout.strip()


def has_ref(repo, ref):
    return git_ok(repo, "rev-parse", "--verify", "-q", f"{ref}^{{commit}}").returncode == 0


def is_ancestor(repo, a, b):
    """False too when either commit is gone (a force-push)."""
    return git_ok(repo, "merge-base", "--is-ancestor", a, b).returncode == 0


def has_origin(repo):
    return git_ok(repo, "remote", "get-url", "origin").returncode == 0


def fetch(repo):
    r = git_ok(repo, "fetch", "-q", "origin")
    if r.returncode:
        die(f"git fetch in {repo} failed, so the branch may have moved without it showing here; "
            f"fix the fetch and run again: {r.stderr.strip()}")


def target_ref(run, repo):
    """The ref whose head the test must run on, fetched when it is remote."""
    ref = run.get("ref")
    branch = run.get("branch")
    if not ref:
        if not branch:
            die("the manifest has neither 'ref' nor 'branch', so nothing says which head to test")
        if has_origin(repo):
            fetch(repo)
        ref = f"origin/{branch}" if has_ref(repo, f"origin/{branch}") else branch
    elif ref.startswith("origin/") and has_origin(repo):
        fetch(repo)
    if not has_ref(repo, ref):
        die(f"ref {ref} doesn't exist in {repo}")
    return ref


def checked_head(run, repo):
    """The commit the checkout is on. Refuses unless it is the ref's head and clean."""
    ref = target_ref(run, repo)
    head = git(repo, "rev-parse", "HEAD")
    tip = git(repo, "rev-parse", ref)
    if head != tip and is_ancestor(repo, tip, head):
        die(f"the checkout is on {head[:10]}, ahead of {ref} ({tip[:10]}), so it has commits that "
            "aren't pushed. For a pre-push run set the manifest's \"ref\" to the local branch name.")
    if head != tip:
        die(f"the checkout is on {head[:10]} but {ref} is at {tip[:10]}, so a test here runs on other "
            f"code. Bring the checkout to {ref}, restart the dev server, then start again.")
    excludes = [f":(exclude){p}" for p in run.get("local_config", [])]
    dirty = git(repo, "status", "--porcelain", "--untracked-files=all", "--", ".", *excludes)
    if dirty:
        die(f"the checkout has uncommitted changes, so a test wouldn't run on {head[:10]} alone. "
            "Commit or drop them (or list a known local-only file under \"local_config\").")
    return head


def find(run, cid):
    for c in run.get("criteria", []):
        if str(c.get("id")) == str(cid):
            return c
    die(f"no criterion with id {cid!r}")


def update_verdict(run):
    results = [c.get("result", "PENDING") for c in run.get("criteria", [])]
    if not results or "PENDING" in results:
        run["verdict"] = "PENDING"
    else:
        run["verdict"] = "PASS" if all(r == "PASS" for r in results) else "FAIL"


def start(path, cid):
    run = load(path)
    crit = find(run, cid)
    repo = repo_path(run)
    head = checked_head(run, repo)
    crit["started_sha"] = head
    # A criterion in progress has no result and no shots, so a re-run can't keep an old
    # pass or pass on a shot taken at an earlier commit.
    crit["result"], crit["observed"], crit["shots"] = "PENDING", None, []
    if not run.get("sha"):
        run["sha"] = head
    update_verdict(run)
    save(path, run)
    return f"criterion {cid} started on {head[:10]}"


def mark(path, cid, result, observed, shots=()):
    result = result.upper()
    if result not in RESULTS:
        die("result must be PASS, FAIL or BLOCKED")
    run = load(path)
    crit = find(run, cid)
    if result != "BLOCKED":
        started = crit.get("started_sha")
        if not started:
            die(f"criterion {cid} has no started_sha; run `run.py start` before its steps")
        head = checked_head(run, repo_path(run))
        if head != started:
            die(f"the code moved during criterion {cid} ({started[:10]} -> {head[:10]}): run it again")
    all_shots = list(crit.get("shots") or [])
    all_shots += [s for s in shots if s not in all_shots]
    if result == "PASS" and not all_shots:
        die(f"criterion {cid}: PASS needs a screenshot of it passing (--shot <file>); "
            "with no shot, mark it BLOCKED and say why")
    crit["shots"] = all_shots
    crit["result"] = result
    crit["observed"] = observed
    update_verdict(run)
    save(path, run)
    at = f" on {crit['started_sha'][:10]}" if crit.get("started_sha") and result != "BLOCKED" else ""
    return f"criterion {cid}: {result}{at}"


def own_changes(repo, base, since, until):
    """Files the PR itself changed from since to until, or None when since is no
    longer in until's history (a force-push). Merging main into the branch makes
    since..until list main's files too; keeping only files that differ from the
    base on either side drops those."""
    if not is_ancestor(repo, since, until):
        return None
    changed = git(repo, "diff", "--name-only", f"{since}..{until}").splitlines()
    if not base or not has_ref(repo, base):
        return changed
    own = set(git(repo, "diff", "--name-only", f"{base}...{since}").splitlines())
    own |= set(git(repo, "diff", "--name-only", f"{base}...{until}").splitlines())
    return [f for f in changed if f in own]


def affected(path, new_sha, repo_override=None):
    run = load(path)
    repo = repo_path(run, repo_override)
    if not has_ref(repo, new_sha):
        die(f"commit {new_sha} isn't in {repo}; fetch it first")
    new = git(repo, "rev-parse", new_sha)
    base = run.get("base", "origin/main")
    areas = {a.get("id"): a for a in run.get("areas") or []}
    cache = {}

    def changes(since):
        if since not in cache:
            cache[since] = own_changes(repo, base, since, new)
        return cache[since]

    out = {"new_sha": new, "affected": [], "rerun": [], "unmapped": [], "uncovered": []}
    baselines = set()
    for c in run.get("criteria", []):
        since = c.get("started_sha") or run.get("sha")
        cid = str(c.get("id"))
        proves = c.get("proves") or []
        if not since or not has_ref(repo, since):
            out["rerun"].append({"id": cid, "why": "no commit recorded, or it is gone (force-push?)"})
            continue
        baselines.add(since)
        changed = changes(since)
        if changed is None:
            out["rerun"].append({"id": cid, "why": f"tested on {since[:10]}, which {new[:10]} no longer contains"})
            continue
        if not proves:
            out["unmapped"].append({"id": cid, "why": "proves no area, so its files are unknown"})
            continue
        files, visible = set(), False
        for aid in proves:
            area = areas.get(aid)
            if area is None:
                out["unmapped"].append({"id": cid, "why": f"proves unknown area {aid!r}"})
                files = None
                break
            hit = {f for f in changed for p in area.get("files", []) if fnmatch.fnmatch(f, p)}
            files |= hit
            visible = visible or (bool(hit) and bool(area.get("visible")))
        if files:
            out["affected"].append({"id": cid, "files": sorted(files), "visible": visible})
    patterns = [p for a in areas.values() for p in a.get("files", [])]
    loose = set()
    for since in baselines:
        for f in changes(since) or []:
            if not any(fnmatch.fnmatch(f, p) for p in patterns):
                loose.add(f)
    out["uncovered"] = sorted(loose)
    return out


def describe(out):
    lines = []
    for a in out["affected"]:
        kind = "on screen" if a["visible"] else "behavior only, nothing visible"
        lines.append(f"criterion {a['id']}: {kind}; changed since it ran:")
        lines += [f"    {f}" for f in a["files"]]
    for r in out["rerun"] + out["unmapped"]:
        lines.append(f"criterion {r['id']}: re-run it ({r['why']})")
    if not (out["affected"] or out["rerun"] or out["unmapped"]):
        lines.append(f"no tested files changed up to {out['new_sha'][:10]}")
    if out["uncovered"]:
        lines.append("changed files no area covers (new behavior? add an area and a criterion):")
        lines += [f"    {f}" for f in out["uncovered"]]
    return "\n".join(lines)


def main(argv):
    args = argv[1:]
    if len(args) < 2 or args[0] not in ("start", "mark", "affected"):
        die(__doc__.split("\n\n")[1].strip())
    cmd, path = args[0], args[1]
    if cmd == "start":
        if len(args) != 3:
            die("usage: run.py start <run.json> <criterion id>")
        print(start(path, args[2]))
    elif cmd == "mark":
        rest = args[2:]
        shots = []
        while "--shot" in rest:
            i = rest.index("--shot")
            if i + 1 >= len(rest):
                die("--shot needs a file name")
            shots.append(rest[i + 1])
            rest = rest[:i] + rest[i + 2:]
        if len(rest) != 3:
            die('usage: run.py mark <run.json> <id> PASS|FAIL|BLOCKED "<observed>" [--shot <file>]...')
        print(mark(path, rest[0], rest[1], rest[2], shots))
    else:
        rest = args[2:]
        as_json = "--json" in rest
        rest = [a for a in rest if a != "--json"]
        repo = None
        if "--repo" in rest:
            i = rest.index("--repo")
            if i + 1 >= len(rest):
                die("--repo needs a path")
            repo = rest[i + 1]
            rest = rest[:i] + rest[i + 2:]
        if len(rest) != 1:
            die("usage: run.py affected <old run.json> <new sha> [--repo <path>] [--json]")
        out = affected(path, rest[0], repo)
        print(json.dumps(out, indent=2) if as_json else describe(out))


if __name__ == "__main__":
    try:
        main(sys.argv)
    except Refused as e:
        sys.exit(f"run.py: {e}")
