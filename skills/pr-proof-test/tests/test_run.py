#!/usr/bin/env python3
"""Tests for run.py. Each test builds throwaway git repos in a temp dir.

    python3 skills/pr-proof-test/tests/test_run.py
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
RUN_PY = os.path.join(os.path.dirname(HERE), "run.py")
ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
       "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com", "GIT_CONFIG_GLOBAL": os.devnull}


def sh(cwd, *args):
    r = subprocess.run(args, cwd=cwd, capture_output=True, text=True, env=ENV)
    if r.returncode:
        raise AssertionError(f"{args} failed: {r.stderr}")
    return r.stdout.strip()


def write(repo, rel, text):
    full = os.path.join(repo, rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w") as f:
        f.write(text)


def commit(repo, msg, **files):
    for rel, text in files.items():
        stem, ext = rel.replace("__", "/").rsplit("_", 1)
        write(repo, f"{stem}.{ext}", text)
    sh(repo, "git", "add", "-A")
    sh(repo, "git", "commit", "-qm", msg)
    return sh(repo, "git", "rev-parse", "HEAD")


def run_py(*args):
    return subprocess.run([sys.executable, RUN_PY, *args], capture_output=True, text=True, env=ENV)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.repo = os.path.join(self.root, "repo")
        os.makedirs(self.repo)
        sh(self.repo, "git", "init", "-q", "-b", "main")
        self.main_sha = commit(self.repo, "base", src__app__page_tsx="page v1\n", src__lib__util_ts="util v1\n")
        sh(self.repo, "git", "checkout", "-qb", "feature/thing")
        self.head = commit(self.repo, "feature", src__app__page_tsx="page v2\n")
        self.manifest = os.path.join(self.root, "run.json")

    def tearDown(self):
        self.tmp.cleanup()

    def write_run(self, **extra):
        run = {
            "key": "feature-thing", "date": "2026-11-18", "repo": self.repo,
            "branch": "feature/thing", "base": "main", "sha": None,
            "criteria": [
                {"id": "01", "slug": "page", "description": "page shows v2", "steps": [], "expected": "v2",
                 "result": "PENDING", "observed": None, "shots": [], "proves": ["A1"], "chip": "NEW"},
                {"id": "02", "slug": "util", "description": "util unchanged", "steps": [], "expected": "v1",
                 "result": "PENDING", "observed": None, "shots": [], "proves": ["A2"], "chip": "UNCHANGED"},
            ],
            "areas": [
                {"id": "A1", "files": ["src/app/*"], "what_changed": "page", "ticket_line": "x", "visible": True},
                {"id": "A2", "files": ["src/lib/**"], "what_changed": "util", "ticket_line": "y", "visible": False},
            ],
            "findings": [], "verdict": "PENDING", "published": None,
        }
        run.update(extra)
        with open(self.manifest, "w") as f:
            json.dump(run, f)
        return run

    def read_run(self):
        with open(self.manifest) as f:
            return json.load(f)


class StartTests(Base):
    def test_start_records_head(self):
        self.write_run()
        r = run_py("start", self.manifest, "01")
        self.assertEqual(r.returncode, 0, r.stderr)
        run = self.read_run()
        self.assertEqual(run["criteria"][0]["started_sha"], self.head)
        self.assertEqual(run["sha"], self.head)

    def test_start_refuses_off_head(self):
        self.write_run()
        sh(self.repo, "git", "checkout", "-q", "--detach", self.main_sha)
        r = run_py("start", self.manifest, "01")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("other code", r.stderr)
        self.assertNotIn("started_sha", self.read_run()["criteria"][0])

    def test_start_refuses_unpushed_commits_against_origin_ref(self):
        origin = os.path.join(self.root, "origin.git")
        sh(self.root, "git", "clone", "-q", "--bare", self.repo, origin)
        sh(self.repo, "git", "remote", "add", "origin", origin)
        sh(self.repo, "git", "fetch", "-q", "origin")
        commit(self.repo, "local only", src__app__page_tsx="page v3\n")
        self.write_run()
        r = run_py("start", self.manifest, "01")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("pre-push", r.stderr)
        # Pre-push run: point ref at the local branch and it is allowed.
        self.write_run(ref="feature/thing")
        self.assertEqual(run_py("start", self.manifest, "01").returncode, 0)

    def test_start_refuses_dirty_checkout(self):
        self.write_run()
        write(self.repo, "src/app/new.tsx", "untracked\n")
        r = run_py("start", self.manifest, "01")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("uncommitted", r.stderr)
        self.write_run(local_config=["src/app/new.tsx"])
        self.assertEqual(run_py("start", self.manifest, "01").returncode, 0)


class MarkTests(Base):
    def test_mark_pass_with_shot(self):
        self.write_run()
        run_py("start", self.manifest, "01")
        r = run_py("mark", self.manifest, "01", "PASS", "page says v2", "--shot", "01-page.png")
        self.assertEqual(r.returncode, 0, r.stderr)
        c = self.read_run()["criteria"][0]
        self.assertEqual((c["result"], c["observed"], c["shots"]), ("PASS", "page says v2", ["01-page.png"]))

    def test_mark_refuses_after_head_moved(self):
        self.write_run()
        run_py("start", self.manifest, "01")
        commit(self.repo, "moved", src__app__page_tsx="page v3\n")
        r = run_py("mark", self.manifest, "01", "PASS", "x", "--shot", "a.png")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("code moved", r.stderr)
        self.assertEqual(self.read_run()["criteria"][0]["result"], "PENDING")

    def test_restart_clears_old_shots(self):
        self.write_run()
        run_py("start", self.manifest, "01")
        self.assertEqual(run_py("mark", self.manifest, "01", "PASS", "v2", "--shot", "old.png").returncode, 0)
        commit(self.repo, "new commit", src__app__page_tsx="page v3\n")
        self.assertEqual(run_py("start", self.manifest, "01").returncode, 0)
        self.assertEqual(self.read_run()["criteria"][0]["shots"], [])
        r = run_py("mark", self.manifest, "01", "PASS", "v3")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("screenshot", r.stderr)
        c = self.read_run()["criteria"][0]
        self.assertEqual((c["result"], c["shots"]), ("PENDING", []))

    def test_mark_refuses_without_start(self):
        self.write_run()
        r = run_py("mark", self.manifest, "01", "FAIL", "x")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("start", r.stderr)

    def test_mark_pass_needs_a_shot(self):
        self.write_run()
        run_py("start", self.manifest, "01")
        r = run_py("mark", self.manifest, "01", "PASS", "x")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("screenshot", r.stderr)

    def test_blocked_needs_no_start_and_verdict_updates(self):
        self.write_run()
        run_py("start", self.manifest, "01")
        run_py("mark", self.manifest, "01", "PASS", "ok", "--shot", "a.png")
        self.assertEqual(self.read_run()["verdict"], "PENDING")
        r = run_py("mark", self.manifest, "02", "BLOCKED", "app state changed under the test")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.read_run()["verdict"], "FAIL")


class AffectedTests(Base):
    def tested_run(self):
        self.write_run()
        for cid in ("01", "02"):
            run_py("start", self.manifest, cid)
            run_py("mark", self.manifest, cid, "PASS", "ok", "--shot", f"{cid}.png")

    def affected(self, sha):
        r = run_py("affected", self.manifest, sha, "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_maps_changed_files_to_criteria_by_area_globs(self):
        self.tested_run()
        new = commit(self.repo, "util fix", src__lib__deep__util2_ts="new\n", README_md="docs\n")
        out = self.affected(new)
        self.assertEqual([a["id"] for a in out["affected"]], ["02"])
        self.assertEqual(out["affected"][0]["files"], ["src/lib/deep/util2.ts"])
        self.assertFalse(out["affected"][0]["visible"])
        self.assertEqual(out["uncovered"], ["README.md"])

    def test_visible_area_and_no_changes(self):
        self.tested_run()
        self.assertEqual(self.affected(self.head)["affected"], [])
        new = commit(self.repo, "page fix", src__app__page_tsx="page v3\n")
        out = self.affected(new)
        self.assertEqual([(a["id"], a["visible"]) for a in out["affected"]], [("01", True)])

    def test_main_merge_files_are_not_counted(self):
        self.tested_run()
        sh(self.repo, "git", "checkout", "-q", "main")
        commit(self.repo, "main work", other__thing_ts="main only\n")
        sh(self.repo, "git", "checkout", "-q", "feature/thing")
        sh(self.repo, "git", "merge", "-q", "--no-edit", "main")
        out = self.affected(sh(self.repo, "git", "rev-parse", "HEAD"))
        self.assertEqual(out["affected"], [])
        self.assertEqual(out["uncovered"], [])

    def test_force_push_asks_for_rerun(self):
        self.tested_run()
        sh(self.repo, "git", "checkout", "-q", "--detach", self.main_sha)
        other = commit(self.repo, "rewritten", src__app__page_tsx="page v9\n")
        out = self.affected(other)
        self.assertEqual(sorted(r["id"] for r in out["rerun"]), ["01", "02"])

    def test_human_output(self):
        self.tested_run()
        new = commit(self.repo, "page fix", src__app__page_tsx="page v3\n")
        r = run_py("affected", self.manifest, new)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("criterion 01: on screen", r.stdout)


class OldManifestTests(Base):
    """A run.json written before areas, proves, chip and started_sha existed."""

    def write_old(self):
        run = {
            "key": "feature-thing", "date": "2026-09-09", "repo": self.repo, "branch": "feature/thing",
            "sha": "a1b2c3d", "base": "origin/main", "env": "local",
            "url": "http://localhost:3000", "viewport": "1440x900", "user": "user1@example.com",
            "criteria": [{"id": "01", "slug": "synced-email-visible", "description": "d", "steps": ["s"],
                          "expected": "e", "result": "PENDING", "observed": None, "shots": []}],
            "findings": [], "verdict": "PENDING", "published": None,
        }
        with open(self.manifest, "w") as f:
            json.dump(run, f)

    def test_start_and_mark_work(self):
        self.write_old()
        self.assertEqual(run_py("start", self.manifest, "01").returncode, 0)
        r = run_py("mark", self.manifest, "01", "PASS", "ok", "--shot", "01-synced-email-visible.png")
        self.assertEqual(r.returncode, 0, r.stderr)
        run = self.read_run()
        self.assertEqual(run["verdict"], "PASS")
        self.assertEqual(run["sha"], "a1b2c3d")  # an existing sha is kept

    def test_affected_reports_unmapped(self):
        self.write_old()
        run_py("start", self.manifest, "01")
        run_py("mark", self.manifest, "01", "PASS", "ok", "--shot", "a.png")
        new = commit(self.repo, "more", src__app__page_tsx="page v3\n")
        r = run_py("affected", self.manifest, new, "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual([u["id"] for u in out["unmapped"]], ["01"])
        self.assertEqual(out["uncovered"], ["src/app/page.tsx"])


if __name__ == "__main__":
    unittest.main(verbosity=1)
