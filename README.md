# preflight

**One pre-publish check for Claude Code: is this repository ready to go public?**

`preflight` runs five specialised skills and a set of base checks, triages what they
find and ends with one verdict: **READY**, **READY WITH WARNINGS** or **NOT READY**,
with the exact list of what to fix. It never publishes, pushes or changes
repository visibility itself.

## What it runs

| Order | Skill | Checks |
|---|---|---|
| 1 | [dircleaner](https://github.com/Yukseltt/dircleaner) | Junk files, tracked caches and builds, `.gitignore` gaps |
| 2 | [leakscan](https://github.com/Yukseltt/leakscan) | Secrets, sensitive files and personal data, including git history |
| 3 | [crev](https://github.com/Yukseltt/crev) | Code review: correctness, error handling, code security, docs vs behaviour |
| 4 | [uhptest](https://github.com/Yukseltt/uhptest) | Unhappy-path tests on the most critical code |
| 5 | [readmegen](https://github.com/Yukseltt/readmegen) | Every README claim checked against the code |
| 6 | base checks | LICENSE, README, `.gitignore`, git state, the project's test suite |

Junk is removed from the picture first so it does not pollute the leak scan; leaks
come second because a leaked secret makes everything else moot; the README comes
last because fixes from earlier steps change what it has to say.

Each skill ends with a verdict line such as `LEAKSCAN: WARN high=0 medium=2 low=1`.
`preflight` reads these lines; a missing or unreadable line counts as an error,
never as clean.

| Verdict | When |
|---|---|
| NOT READY | A real leak, a confirmed critical or high code issue, a failing test suite, no LICENSE, no README or a README that states something false, tracked dependency or build folders |
| READY WITH WARNINGS | Nothing blocking, but open items to accept or fix: medium review findings, open contract questions, `.gitignore` gaps, unverified README claims, uncommitted or unpushed work |
| READY | Every step clean after triage |

## Install

Install `preflight` and the five sub-skills into your user skills folder.

macOS / Linux:

```bash
for s in preflight dircleaner leakscan crev uhptest readmegen; do
  git clone "https://github.com/Yukseltt/$s.git" "$HOME/.claude/skills/$s"
done
```

Windows (PowerShell):

```powershell
foreach ($s in "preflight","dircleaner","leakscan","crev","uhptest","readmegen") {
  git clone "https://github.com/Yukseltt/$s.git" "$env:USERPROFILE\.claude\skills\$s"
}
```

Requires Python 3.8+ and git. No other dependencies. If a sub-skill is missing,
`preflight` says so and does that step at a basic level by hand; a missing leakscan
blocks the verdict until its step was done.

## Usage

In Claude Code:

```text
/preflight
/preflight ~/projects/my-app
/preflight quick
```

`quick` runs only the automated steps and base checks; its verdict is at best
READY WITH WARNINGS.

The automated part also runs on its own. It changes nothing in the repository:

```bash
python3 ~/.claude/skills/preflight/scripts/preflight.py . --owner "Your Name"
python3 ~/.claude/skills/preflight/scripts/preflight.py . --json
python3 ~/.claude/skills/preflight/scripts/preflight.py . --skip readmegen
python3 ~/.claude/skills/preflight/scripts/preflight.py . --skills-dir ~/dev --only-skills-dir
```

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `PREFLIGHT_SKILLS_DIR` | not set | An extra folder to search for the sub-skills, checked after `--skills-dir` and before `<repo>/.claude/skills`, `~/.claude/skills` and the folder next to `preflight` |

Exit codes: `0` clean, `1` warn, `2` block, `3` error. The last line is
`PREFLIGHT-AUTO: <verdict> ...`, the preliminary result before the agent's triage,
code review and tests.

Example output of the automated part:

```text
Automated steps
  dircleaner  CLEAN    DIRCLEANER: CLEAN items=0 size=0.0 tracked_junk=0
  leakscan    WARN     LEAKSCAN: WARN high=0 medium=58 low=5
  readmegen   BLOCK    READMEGEN: BLOCK missing=0 wrong=2 unverified=1
Base checks
  license       CLEAN  LICENSE (MIT)
  readme        CLEAN  README.md
  gitignore     CLEAN  .gitignore present
  branch        CLEAN  main
  working-tree  WARN   1 uncommitted change(s): what you publish is the last commit, not these files
  remote        CLEAN  origin https://github.com/acme/tool.git
  sync          CLEAN  up to date with origin/main
Detected test command(s): ['python -m unittest discover -s tests']
Agent steps pending: crev, uhptest
PREFLIGHT-AUTO: BLOCK block=1 warn=2 clean=8 pending=2
```

The full run in Claude Code ends with a report table, a "must fix" list, a
"warnings" list and a final line `PREFLIGHT: READY|READY WITH WARNINGS|NOT READY
block=<n> warn=<n> clean=<n>`. Fixes are offered afterwards, one step at a time.

## Field results

The first runs on the skills themselves found real problems before publishing:
code review found that the secret scanner missed `.env` files committed under
non-ASCII folders, and the README audit found two false "wrong" claims in its own
sibling's README, which turned out to be parser bugs in the audit. All were fixed
before release.

## Tests

```bash
python3 -m unittest discover -s tests
```

## License

MIT
