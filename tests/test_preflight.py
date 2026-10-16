"""Tests for scripts/preflight.py. Sub-skills are replaced by stub scripts that print a
chosen verdict line, so these tests do not depend on the real skills being installed."""

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import preflight  # noqa: E402

MIT = "MIT License\n\nPermission is hereby granted, free of charge, to any person obtaining a copy\n"
README = "# Tool\n\n" + "A small tool that does one thing well and is documented here. " * 5 + "\n"

STUB = "import sys\nprint('some output')\n{body}\n"


def run(repo, skills, *extra):
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = preflight.main([repo, "--json", "--skills-dir", skills, "--only-skills-dir"] + list(extra))
    return code, json.loads(buf.getvalue())


def step(report, name):
    return next(s for s in report["steps"] if s["step"] == name)


def check(report, name):
    return [c for c in report["checks"] if c["check"] == name]


class Env:
    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = os.path.join(self.tmp.name, "repo")
        self.skills = os.path.join(self.tmp.name, "skills")
        os.makedirs(self.repo)
        os.makedirs(self.skills)
        self.git("init", "-q")
        self.git("config", "user.email", "dev@users.noreply.github.com")
        self.git("config", "user.name", "dev")
        self.write("LICENSE", MIT)
        self.write("README.md", README)
        self.write(".gitignore", "*.pyc\n")
        self.commit()
        self.stub("dircleaner", "scripts/clean.py", "print('DIRCLEANER: CLEAN items=0 size=0.0 tracked_junk=0')")
        self.stub("leakscan", "scripts/scan.py", "print('LEAKSCAN: CLEAN high=0 medium=0 low=0')")
        self.stub("readmegen", "scripts/readme_facts.py", "print('READMEGEN: CLEAN missing=0 wrong=0 unverified=0')")
        for name in ("crev", "uhptest"):
            self.write_skill(name, "SKILL.md", "---\nname: {}\n---\n".format(name))

    def git(self, *args):
        subprocess.run(["git", "-C", self.repo] + list(args), check=True, capture_output=True)

    def write(self, rel, text):
        path = os.path.join(self.repo, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)

    def write_skill(self, name, rel, text):
        path = os.path.join(self.skills, name, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)

    def stub(self, name, rel, body):
        self.write_skill(name, rel, STUB.format(body=body))

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "c")

    def close(self):
        self.tmp.cleanup()


class PreflightTests(unittest.TestCase):
    def setUp(self):
        self.env = Env()

    def tearDown(self):
        self.env.close()

    def test_baseline_all_clean(self):
        code, report = run(self.env.repo, self.env.skills)
        self.assertEqual((code, report["verdict"]), (0, "CLEAN"), report)
        self.assertEqual(report["agent_steps_pending"], ["crev", "uhptest"])

    def test_one_block_makes_the_whole_run_block(self):
        self.env.stub("leakscan", "scripts/scan.py", "print('LEAKSCAN: BLOCK high=1 medium=0 low=0'); sys.exit(2)")
        code, report = run(self.env.repo, self.env.skills)
        self.assertEqual((code, report["verdict"]), (2, "BLOCK"))
        self.assertEqual(step(report, "leakscan")["status"], "BLOCK")

    def test_warn_without_block_is_warn(self):
        self.env.stub("readmegen", "scripts/readme_facts.py", "print('READMEGEN: WARN missing=1 wrong=0 unverified=0'); sys.exit(1)")
        code, report = run(self.env.repo, self.env.skills)
        self.assertEqual((code, report["verdict"]), (1, "WARN"))

    def test_missing_verdict_line_is_an_error_not_clean(self):
        self.env.stub("dircleaner", "scripts/clean.py", "print('all good, trust me')")
        code, report = run(self.env.repo, self.env.skills)
        self.assertEqual(step(report, "dircleaner")["status"], "ERROR")
        self.assertEqual(code, 2)

    def test_crashing_sub_skill_is_an_error(self):
        self.env.stub("readmegen", "scripts/readme_facts.py", "raise RuntimeError('boom')")
        code, report = run(self.env.repo, self.env.skills)
        self.assertEqual(step(report, "readmegen")["status"], "ERROR")
        self.assertIn("boom", step(report, "readmegen")["detail"])
        self.assertEqual(code, 2)

    def test_exit_code_3_with_a_verdict_line_is_still_an_error(self):
        self.env.stub("leakscan", "scripts/scan.py", "print('LEAKSCAN: CLEAN high=0 medium=0 low=0'); sys.exit(3)")
        _, report = run(self.env.repo, self.env.skills)
        self.assertEqual(step(report, "leakscan")["status"], "ERROR")

    def test_last_verdict_line_wins(self):
        self.env.stub("dircleaner", "scripts/clean.py",
                      "print('example: DIRCLEANER: BLOCK in docs'); print('DIRCLEANER: WARN items=1 size=0.1 tracked_junk=0'); "
                      "print('DIRCLEANER: CLEAN items=0 size=0.0 tracked_junk=0')")
        _, report = run(self.env.repo, self.env.skills)
        self.assertEqual(step(report, "dircleaner")["status"], "CLEAN")

    def test_missing_leakscan_blocks_missing_dircleaner_warns(self):
        import shutil
        shutil.rmtree(os.path.join(self.env.skills, "leakscan"))
        shutil.rmtree(os.path.join(self.env.skills, "dircleaner"))
        code, report = run(self.env.repo, self.env.skills)
        self.assertEqual(step(report, "leakscan")["counts_as"], "BLOCK")
        self.assertEqual(step(report, "dircleaner")["counts_as"], "WARN")
        self.assertEqual(code, 2)

    def test_missing_agent_skill_is_listed(self):
        import shutil
        shutil.rmtree(os.path.join(self.env.skills, "uhptest"))
        _, report = run(self.env.repo, self.env.skills)
        self.assertEqual(report["agent_steps_missing"], ["uhptest"])

    def test_no_license_blocks(self):
        os.remove(os.path.join(self.env.repo, "LICENSE"))
        code, report = run(self.env.repo, self.env.skills)
        self.assertEqual(check(report, "license")[0]["severity"], "BLOCK")
        self.assertEqual(code, 2)

    def test_unknown_license_warns(self):
        self.env.write("LICENSE", "All rights reserved, ask me first.\n")
        _, report = run(self.env.repo, self.env.skills)
        self.assertEqual(check(report, "license")[0]["severity"], "WARN")

    def test_no_readme_blocks_and_tiny_readme_warns(self):
        os.remove(os.path.join(self.env.repo, "README.md"))
        code, report = run(self.env.repo, self.env.skills)
        self.assertEqual(check(report, "readme")[0]["severity"], "BLOCK")
        self.env.write("README.md", "# x\n")
        _, report = run(self.env.repo, self.env.skills)
        self.assertEqual(check(report, "readme")[0]["severity"], "WARN")

    def test_uncommitted_and_untracked_files_warn(self):
        self.env.write("README.md", README + "changed\n")
        self.env.write("new.py", "x = 1\n")
        _, report = run(self.env.repo, self.env.skills)
        self.assertEqual(check(report, "working-tree")[0]["severity"], "WARN")
        self.assertEqual(check(report, "untracked")[0]["severity"], "WARN")

    def test_repo_without_commits_blocks(self):
        env = Env.__new__(Env)
        env.tmp = tempfile.TemporaryDirectory()
        try:
            repo = os.path.join(env.tmp.name, "empty")
            os.makedirs(repo)
            subprocess.run(["git", "-C", repo, "init", "-q"], check=True)
            code, report = run(repo, self.env.skills)
            self.assertEqual(check(report, "commits")[0]["severity"], "BLOCK")
            self.assertEqual(code, 2)
        finally:
            env.tmp.cleanup()

    def test_branch_without_upstream_warns_when_a_remote_exists(self):
        self.env.git("remote", "add", "origin", "https://example.com/x.git")
        _, report = run(self.env.repo, self.env.skills)
        self.assertEqual(check(report, "sync")[0]["severity"], "WARN")

    def test_remote_credentials_are_not_printed(self):
        self.env.git("remote", "add", "origin", "https://user:tok3n@example.com/x.git")
        _, report = run(self.env.repo, self.env.skills)
        self.assertNotIn("tok3n", json.dumps(report))

    def test_verdict_followed_by_a_crash_is_an_error(self):
        self.env.stub("leakscan", "scripts/scan.py", "print('LEAKSCAN: CLEAN high=0 medium=0 low=0'); sys.exit(1)")
        code, report = run(self.env.repo, self.env.skills)
        self.assertEqual(step(report, "leakscan")["status"], "ERROR")
        self.assertEqual(code, 2)

    def test_skipping_leakscan_blocks(self):
        code, report = run(self.env.repo, self.env.skills, "--skip", "leakscan")
        self.assertEqual(step(report, "leakscan")["counts_as"], "BLOCK")
        self.assertEqual(code, 2)

    def test_license_and_readme_directories_do_not_count(self):
        os.remove(os.path.join(self.env.repo, "LICENSE"))
        os.makedirs(os.path.join(self.env.repo, "LICENSE"))
        code, report = run(self.env.repo, self.env.skills)
        self.assertEqual(check(report, "license")[0]["severity"], "BLOCK")
        self.assertEqual(code, 2)

    def test_lgpl_and_agpl_are_not_reported_as_gpl(self):
        self.env.write("LICENSE", "GNU LESSER GENERAL PUBLIC LICENSE\nVersion 3\n... version 3 of the GNU General Public License\n"
                                  "GNU GENERAL PUBLIC LICENSE Version 3\n")
        _, report = run(self.env.repo, self.env.skills)
        self.assertIn("LGPL", check(report, "license")[0]["detail"])

    def test_skip_marks_step_as_warn(self):
        code, report = run(self.env.repo, self.env.skills, "--skip", "readmegen")
        self.assertEqual(step(report, "readmegen")["status"], "SKIPPED")
        self.assertEqual(code, 1)

    def test_unknown_skip_and_bad_path_are_usage_errors(self):
        with open(os.devnull, "w") as devnull:
            stderr, sys.stderr = sys.stderr, devnull
            try:
                self.assertEqual(preflight.main([self.env.repo, "--skip", "nope"]), 3)
                self.assertEqual(preflight.main([os.path.join(self.env.repo, "missing")]), 3)
                self.assertEqual(preflight.main([self.env.repo, "--bogus"]), 3)
                self.assertEqual(preflight.main([self.env.repo, "--only-skills-dir"]), 3)
            finally:
                sys.stderr = stderr

    def test_owner_is_forwarded_to_leakscan_only(self):
        self.env.stub("leakscan", "scripts/scan.py",
                      "ok = '--owner' in sys.argv and 'Jane Doe' in sys.argv\n"
                      "print('LEAKSCAN: ' + ('CLEAN' if ok else 'BLOCK') + ' high=0 medium=0 low=0')")
        self.env.stub("dircleaner", "scripts/clean.py",
                      "print('DIRCLEANER: ' + ('BLOCK' if '--owner' in sys.argv else 'CLEAN') + ' items=0 size=0 tracked_junk=0')")
        code, report = run(self.env.repo, self.env.skills, "--owner", "Jane Doe")
        self.assertEqual(code, 0, report["steps"])

    def test_non_git_directory(self):
        tmp = tempfile.TemporaryDirectory()
        try:
            with open(os.path.join(tmp.name, "README.md"), "w") as fh:
                fh.write(README)
            _, report = run(tmp.name, self.env.skills)
            self.assertEqual(check(report, "git")[0]["severity"], "WARN")
        finally:
            tmp.cleanup()

    def test_text_output_ends_with_auto_verdict_line(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            preflight.main([self.env.repo, "--skills-dir", self.env.skills, "--only-skills-dir"])
        self.assertTrue(buf.getvalue().strip().splitlines()[-1].startswith("PREFLIGHT-AUTO: CLEAN"))


if __name__ == "__main__":
    unittest.main()
