#!/usr/bin/env python3
"""preflight: run the automated pre-publish checks and collect the sub-skill verdicts.

Runs dircleaner, leakscan and readmegen (their scripts, read-only), collects crev's
repository facts and performs the base checks (git state, LICENSE, README, .gitignore).
The agent-driven steps (crev review, uhptest) are done by the agent afterwards; this
script reports them as pending.

Standard library only, Python 3.8+, macOS / Linux / Windows.
Exit codes: 0 CLEAN, 1 WARN, 2 BLOCK, 3 usage or runtime error.
"""

import argparse
import json
import os
import re
import subprocess
import sys

RANK = {"CLEAN": 0, "WARN": 1, "BLOCK": 2}

# name, script inside the skill folder, extra arguments, verdict prefix, missing-skill severity
STEPS = [
    ("dircleaner", "scripts/clean.py", [], "DIRCLEANER", "WARN"),
    ("leakscan", "scripts/scan.py", [], "LEAKSCAN", "BLOCK"),
    ("readmegen", "scripts/readme_facts.py", ["audit"], "READMEGEN", "WARN"),
]
AGENT_STEPS = ["crev", "uhptest"]

LICENSE_NAMES = ("LICENSE", "LICENSE.md", "LICENSE.txt", "LICENCE", "COPYING")
README_NAMES = ("README.md", "README.rst", "README.txt", "README")
LICENSE_TYPES = [
    ("MIT", r"Permission is hereby granted, free of charge"),
    ("Apache-2.0", r"Apache License,?\s+Version 2\.0"),
    ("AGPL-3.0", r"GNU AFFERO GENERAL PUBLIC LICENSE"),
    ("LGPL", r"GNU LESSER GENERAL PUBLIC LICENSE"),
    ("GPL-3.0", r"GNU GENERAL PUBLIC LICENSE\s+Version 3"),
    ("GPL-2.0", r"GNU GENERAL PUBLIC LICENSE\s+Version 2"),
    ("MPL-2.0", r"Mozilla Public License,?\s+(?:Version|v\.?)\s*2\.0"),
    ("BSD", r"Redistribution and use in source and binary forms"),
    ("Unlicense", r"This is free and unencumbered software released into the public domain"),
]


def skill_dirs(repo, extra, only=False):
    # Search order: explicit dirs, the repo's own skills, the user's skills, siblings of this skill
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    dirs = list(extra)
    if only:
        return [os.path.abspath(d) for d in dirs]
    if os.environ.get("PREFLIGHT_SKILLS_DIR"):
        dirs.append(os.environ["PREFLIGHT_SKILLS_DIR"])
    dirs += [
        os.path.join(repo, ".claude", "skills"),
        os.path.join(os.path.expanduser("~"), ".claude", "skills"),
        os.path.dirname(here),
    ]
    seen, out = set(), []
    for d in dirs:
        d = os.path.abspath(d)
        if d not in seen:
            seen.add(d)
            out.append(d)
    return out


def find_skill(name, rel_script, dirs):
    for d in dirs:
        path = os.path.join(d, name, rel_script)
        if os.path.isfile(path):
            return path
    return None


def run(cmd, cwd=None, timeout=900):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
    try:
        out = subprocess.run(cmd, cwd=cwd, capture_output=True, timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        return None, "", "timed out after {} s".format(timeout)
    except OSError as exc:
        return None, "", str(exc)
    return out.returncode, out.stdout.decode("utf-8", "replace"), out.stderr.decode("utf-8", "replace")


def git(repo, *args):
    code, out, _ = run(["git", "-C", repo, "-c", "core.quotepath=off"] + list(args), timeout=60)
    return out if code == 0 else None


def parse_verdict(prefix, stdout):
    # The last line that starts with "<PREFIX>: <VERDICT>" counts; a missing line is an error, never CLEAN
    found = None
    for line in stdout.splitlines():
        m = re.match(r"^{}: (BLOCK|WARN|CLEAN)\b.*$".format(prefix), line.strip())
        if m:
            found = (m.group(1), line.strip())
    return found


def run_step(name, rel_script, extra, prefix, missing_severity, repo, dirs, owner):
    script = find_skill(name, rel_script, dirs)
    if script is None:
        return {"step": name, "status": "MISSING", "counts_as": missing_severity, "line": "",
                "detail": "skill not installed; run its checks by hand or install it"}
    cmd = [sys.executable, script] + extra + [repo]
    if name == "leakscan":
        for o in owner:
            cmd += ["--owner", o]
    code, out, err = run(cmd)
    parsed = parse_verdict(prefix, out)
    if code is None or code == 3 or parsed is None:
        reason = err.strip().splitlines()[-1] if err.strip() else "no verdict line in output"
        return {"step": name, "status": "ERROR", "counts_as": "BLOCK", "line": "", "detail": reason,
                "script": script}
    verdict, line = parsed
    if code != RANK[verdict]:
        # Sub-skills exit 0/1/2 for CLEAN/WARN/BLOCK; a mismatch means it failed after printing
        return {"step": name, "status": "ERROR", "counts_as": "BLOCK", "line": line,
                "detail": "exit code {} does not match verdict {}".format(code, verdict), "script": script}
    return {"step": name, "status": verdict, "counts_as": verdict, "line": line, "detail": "",
            "script": script, "output": out[-6000:]}


def license_type(text):
    for name, pattern in LICENSE_TYPES:
        if re.search(pattern, text, re.IGNORECASE):
            return name
    return None


def base_checks(repo):
    checks = []

    def add(severity, check, detail):
        checks.append({"severity": severity, "check": check, "detail": detail})

    files = set(os.listdir(repo))
    lic = next((n for n in LICENSE_NAMES if os.path.isfile(os.path.join(repo, n))), None)
    if lic is None:
        add("BLOCK", "license", "no LICENSE file; without one nobody may legally reuse the code")
    else:
        with open(os.path.join(repo, lic), encoding="utf-8", errors="replace") as fh:
            kind = license_type(fh.read())
        if kind:
            add("CLEAN", "license", "{} ({})".format(lic, kind))
        else:
            add("WARN", "license", "{} exists but the license type was not recognised".format(lic))

    readme = next((n for n in README_NAMES if os.path.isfile(os.path.join(repo, n))), None)
    if readme is None:
        add("BLOCK", "readme", "no README")
    elif os.path.getsize(os.path.join(repo, readme)) < 200:
        add("WARN", "readme", "{} is almost empty".format(readme))
    else:
        add("CLEAN", "readme", readme)

    if git(repo, "rev-parse", "--git-dir") is None:
        add("WARN", "git", "not a git repository")
        return checks

    add("CLEAN" if ".gitignore" in files else "WARN", "gitignore", ".gitignore present" if ".gitignore" in files else "no .gitignore")

    branch = (git(repo, "rev-parse", "--abbrev-ref", "HEAD") or "").strip()
    has_commit = git(repo, "rev-parse", "--verify", "HEAD") is not None
    if not has_commit:
        add("BLOCK", "commits", "the repository has no commits")
    else:
        add("CLEAN", "branch", branch)

    status = git(repo, "status", "--porcelain") or ""
    changed = [l for l in status.splitlines() if not l.startswith("??")]
    untracked = [l for l in status.splitlines() if l.startswith("??")]
    if changed:
        add("WARN", "working-tree", "{} uncommitted change(s): what you publish is the last commit, not these files".format(len(changed)))
    if untracked:
        add("WARN", "untracked", "{} untracked file(s) not in .gitignore: commit them or ignore them".format(len(untracked)))
    if not changed and not untracked:
        add("CLEAN", "working-tree", "clean")

    remotes = (git(repo, "remote") or "").split()
    if not remotes:
        add("CLEAN", "remote", "no remote yet")
    else:
        url = (git(repo, "remote", "get-url", remotes[0]) or "").strip()
        add("CLEAN", "remote", "{} {}".format(remotes[0], re.sub(r"://[^/@]+@", "://", url)))
        upstream = git(repo, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
        if has_commit and upstream:
            ahead = (git(repo, "rev-list", "--count", "@{u}..HEAD") or "0").strip()
            behind = (git(repo, "rev-list", "--count", "HEAD..@{u}") or "0").strip()
            if ahead != "0" or behind != "0":
                add("WARN", "sync", "{} ahead, {} behind {}".format(ahead, behind, upstream.strip()))
            else:
                add("CLEAN", "sync", "up to date with {}".format(upstream.strip()))
        elif has_commit:
            add("WARN", "sync", "branch {} has no upstream; nothing is pushed yet".format(branch))
    return checks


def collect_facts(repo, dirs):
    script = find_skill("crev", "scripts/facts.py", dirs)
    if script is None:
        return None
    code, out, _ = run([sys.executable, script, "--json", repo], timeout=120)
    if code != 0:
        return None
    try:
        return json.loads(out)
    except ValueError:
        return None


def overall(steps, checks):
    worst = 0
    for s in steps:
        worst = max(worst, RANK[s["counts_as"]])
    for c in checks:
        worst = max(worst, RANK[c["severity"]])
    return [k for k, v in RANK.items() if v == worst][0]


def main(argv=None):
    parser = argparse.ArgumentParser(description="Automated pre-publish checks for a repository.")
    parser.add_argument("path", nargs="?", default=".")
    parser.add_argument("--owner", action="append", default=[], help="owner name for leakscan (repeatable)")
    parser.add_argument("--skills-dir", action="append", default=[], help="extra folder that holds the sub-skills")
    parser.add_argument("--only-skills-dir", action="store_true", help="search only the --skills-dir folders")
    parser.add_argument("--skip", default="", help="comma-separated steps to skip: dircleaner,leakscan,readmegen")
    parser.add_argument("--json", action="store_true")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return 0 if exc.code == 0 else 3

    repo = os.path.abspath(args.path)
    if not os.path.isdir(repo):
        print("preflight: not a directory: {}".format(repo), file=sys.stderr)
        return 3
    skip = {s.strip() for s in args.skip.split(",") if s.strip()}
    unknown = skip - {s[0] for s in STEPS}
    if unknown:
        print("preflight: unknown step(s) to skip: {}".format(", ".join(sorted(unknown))), file=sys.stderr)
        return 3

    if args.only_skills_dir and not args.skills_dir:
        print("preflight: --only-skills-dir needs at least one --skills-dir", file=sys.stderr)
        return 3
    dirs = skill_dirs(repo, args.skills_dir, args.only_skills_dir)
    steps = []
    for name, rel, extra, prefix, missing in STEPS:
        if name in skip:
            steps.append({"step": name, "status": "SKIPPED", "counts_as": missing, "line": "", "detail": "skipped by --skip"})
            continue
        steps.append(run_step(name, rel, extra, prefix, missing, repo, dirs, args.owner))
    checks = base_checks(repo)
    facts = collect_facts(repo, dirs)
    result = overall(steps, checks)
    pending = [s for s in AGENT_STEPS if find_skill(s, "SKILL.md", dirs)]
    missing_agent = [s for s in AGENT_STEPS if s not in pending]

    if args.json:
        print(json.dumps({"verdict": result, "repo": repo, "steps": steps, "checks": checks,
                          "agent_steps_pending": pending, "agent_steps_missing": missing_agent,
                          "facts": facts}, indent=2, ensure_ascii=False))
    else:
        print("Automated steps")
        for s in steps:
            info = s["line"] or s["detail"]
            print("  {:<11} {:<8} {}".format(s["step"], s["status"], info))
        print("Base checks")
        for c in checks:
            print("  {:<13} {:<6} {}".format(c["check"], c["severity"], c["detail"]))
        if facts:
            tests = facts.get("test_commands") or facts.get("tests") or []
            if tests:
                print("Detected test command(s): {}".format(tests))
        print("Agent steps pending: {}".format(", ".join(pending) or "none"))
        if missing_agent:
            print("Agent skills not installed: {}".format(", ".join(missing_agent)))
        counts = {k: 0 for k in RANK}
        for s in steps:
            counts[s["counts_as"]] += 1
        for c in checks:
            counts[c["severity"]] += 1
        print("PREFLIGHT-AUTO: {} block={} warn={} clean={} pending={}".format(
            result, counts["BLOCK"], counts["WARN"], counts["CLEAN"], len(pending)))
    return RANK[result]


def entry():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="backslashreplace")
        except (AttributeError, ValueError):
            pass
    try:
        return main()
    except KeyboardInterrupt:
        return 3
    except Exception as exc:
        print("preflight: error: {}: {}".format(type(exc).__name__, exc), file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(entry())
