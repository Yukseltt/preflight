---
name: preflight
description: Full pre-publish check that decides whether a repository is ready to be published or made public. Runs dircleaner (junk), leakscan (secrets and personal data), crev (code review), uhptest (unhappy-path tests) and readmegen (README accuracy) in order, adds base checks (LICENSE, README, .gitignore, git state, tests) and ends with one verdict. Use before making a repo public, pushing to a new remote, releasing or sharing code, when the user asks "is this ready to publish", "run the pre-publish checks", or invokes /preflight. It never publishes, pushes or changes visibility itself.
---

# preflight: is this repository ready to publish?

One command, one answer. `preflight` runs five sub-skills and a set of base checks,
triages what they find, and ends with **READY**, **READY WITH WARNINGS** or
**NOT READY**, plus the exact list of what to fix.

It is read-only by default. Fixes are offered after the report, one step at a time,
and only applied with the user's approval. It never publishes, pushes, creates a
remote or changes repository visibility; it tells the user the command when the
verdict allows it.

## Sub-skills

| Order | Skill | What it checks | Driven by |
|---|---|---|---|
| 1 | `dircleaner` | Junk files, tracked caches/builds, `.gitignore` gaps | script |
| 2 | `leakscan` | Secrets, sensitive files, personal data, git history | script + triage |
| 3 | `crev` | Correctness, error handling, code security, docs vs code | agent |
| 4 | `uhptest` | Unhappy-path tests on the most critical code | agent |
| 5 | `readmegen` | README claims verified against the code | script + triage |
| 6 | base checks | LICENSE, README, `.gitignore`, git state, test suite | script + agent |

Why this order: junk first, so it does not pollute the leak scan; leaks second,
because a leaked secret makes everything else moot; code review and tests next;
README last, because fixes from the earlier steps change what it must say.

Each sub-skill ends its report with a verdict line `<NAME>: BLOCK|WARN|CLEAN ...`.
`preflight` reads those lines. A missing or unparsable line is an **error** and
counts as BLOCK ("not verified"), never as CLEAN.

## Workflow

### 0. Scope and mode

- Target: the repository root the user names, or the current one.
- Ask nothing up front unless the target is ambiguous. Default mode is **full**.
  `quick` mode (only when the user asks for it) runs the automated steps and base
  checks and skips crev and uhptest; its verdict can be at best READY WITH WARNINGS
  and must say so.
- If the repository is shared with other people (other authors in `git log`, forks,
  collaborators), every step stays read-only and tests are run from a scratch
  directory, as the sub-skills describe.

### 1. Run the automated part

```bash
python3 <skill-dir>/scripts/preflight.py <repo> --json --owner "<owner name>"
```

On Windows use `py -3`. The script finds the sub-skills in `<repo>/.claude/skills`,
`~/.claude/skills` or next to this skill (`--skills-dir` adds a folder). It runs
dircleaner (dry run), leakscan and readmegen's audit, the base checks, and collects
crev's repository facts (languages, test commands, entry points). It changes
nothing. Its last line is `PREFLIGHT-AUTO: ...`; this is a preliminary result, not
the final verdict.

A sub-skill that is not installed is reported as `MISSING`. Then do that step by
hand at a basic level (for leakscan: search for keys, `.env` files and personal
data yourself) and say in the report that the dedicated skill was missing.
A missing leakscan counts as BLOCK until its step was done by hand.

### 2. Triage the script results

Follow each sub-skill's own SKILL.md for triage:

- **dircleaner**: tracked junk is real; ignored local folders (`.venv`,
  `node_modules`) are fine. Do not clean anything yet.
- **leakscan**: decide real / fixture / false positive for every HIGH and MEDIUM
  finding. Never print a full secret. Look at published PDFs, images and datasets.
- **readmegen**: `wrong` and `unverified` items from the script are leads. Prose
  mentions of paths that belong to another project, examples and placeholders are
  false positives; real wrong commands, flags, numbers or license are not. Do the
  semantic pass from its SKILL.md (numbers, feature lists, test counts).

Write down the verdict of each step **after** triage. That triaged verdict counts,
not the script's preliminary line.

### 3. Run the agent steps

- **crev**: follow its SKILL.md on the whole repository (or the modules a large repo
  must be limited to, listing what was skipped). End with its `CREV:` line.
- **uhptest**: pick the 2-5 most critical targets: public API and entry points,
  code that parses external input, code that writes or deletes data, and code that
  crev flagged. Follow its SKILL.md for each. Tests go next to the existing tests
  only if the user owns the repository and agrees; otherwise into a scratch
  directory. End with its `UHPTEST:` line.
- **test suite**: run the project's own tests (crev's facts list the command). A
  failing or non-running suite is a BLOCK. Use the no-trace flags crev documents.

### 4. Decide

Combine the triaged verdicts and the base checks:

| Final verdict | When |
|---|---|
| **NOT READY** | Any step is BLOCK or errored: a real leak, a confirmed critical or high code issue, a failing test suite, a confirmed high-impact bug from uhptest, no LICENSE, no README or a README that states something false, tracked dependency/build/cache folders |
| **READY WITH WARNINGS** | No BLOCK, at least one WARN: open contract questions, medium review findings, untracked junk, `.gitignore` gaps, unverified README claims, uncommitted or unpushed work, author email exposure |
| **READY** | Every step CLEAN after triage |

Warnings do not block, but each one must be listed so the user can accept or fix it.
Uncommitted changes matter: what gets published is the last commit, not the
working tree.

### 5. Report

```
# preflight: <repo>
Mode: full | quick    Shared repo: yes/no

| Step | Verdict | Key findings |
|---|---|---|
| dircleaner | CLEAN | ... |
| leakscan | WARN | 2 fixtures that look real (tests/data.py:12, :30) |
| crev | BLOCK | high: ... (file:line) |
| uhptest | WARN | 3 open contract questions |
| readmegen | CLEAN | 41 claims verified |
| base checks | WARN | 1 uncommitted change |

## Must fix before publishing
1. ...
## Warnings to accept or fix
1. ...
## What was not checked
...

PREFLIGHT: NOT READY block=<n> warn=<n> clean=<n>
```

The last line is machine-readable: `PREFLIGHT: READY|READY WITH WARNINGS|NOT READY
block=<n> warn=<n> clean=<n>`, counting the six rows of the table.

### 6. Offer the fixes

After the report, offer to fix the BLOCK items in order, each as its own step with
the user's approval, using the sub-skill that found it (for example dircleaner's
apply, readmegen's draft-and-diff). Secrets that were ever committed need rotation
by the user first. After fixes, re-run only the affected steps and the decision.

When the verdict is READY or READY WITH WARNINGS (and the user accepted the
warnings), give the publish command but do not run it unless asked, for example
`gh repo edit <owner>/<repo> --visibility public`.
