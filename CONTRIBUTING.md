# Contributing: authoring & managing Lightning AI skills

How to add, update, and maintain the skills in this repo. Each skill teaches an
AI coding agent how to drive one part of the Lightning AI platform, so the bar is:
**every command in a skill must actually run** against a real control plane, and
the agent must never have to guess.

## What a skill is

One directory per skill, containing a single `SKILL.md`:

```
lightning-<area>/
└── SKILL.md
```

`SKILL.md` is Markdown with a YAML frontmatter header (the
[SKILL.md format](https://code.claude.com/docs/en/skills)):

```markdown
---
name: lightning-artifacts
description: <one paragraph — WHAT it does + "Use when the user ..." triggers>
---

# Human-readable title

Body: how to actually do the thing, in copy-pasteable commands.
```

Only `name` and `description` are required. `name` must match the directory name.
Keep a skill self-contained in its `SKILL.md` — no extra files unless a skill
genuinely needs a script or template asset.

When writing or reviewing a skill, follow the Agent Skills
[best practices for skill creation](https://agentskills.io/skill-creation/best-practices).
The house style below adds the rules specific to the Lightning skills.

### Writing the `description`

The description is the **only thing an agent sees when deciding whether to load
the skill**, so it does double duty:

1. **What** the skill does, concretely (name the nouns: "durable public
   `lightning.ai/artifacts/<id>` link", "autoscaled HTTPS endpoint").
2. **When** to use it — trigger phrases in the user's words: *"Use when the user
   wants to share a file … or asks to 'get a public link for this file'."*

Look at the existing skills for the register and length. One dense paragraph.

## House style (keep skills consistent)

The platform skills follow a standard section order. Reuse it unless a skill
has a reason not to:

| Section | Purpose |
|---|---|
| `## Setup & auth` | the standard install line + troubleshooting table (below), required env vars / `lightning login`, how to get a key |
| `## Resolving org and teamspace (do this first)` | never guess — resolve via `lightning api /v1/memberships`, ask the user if ambiguous |
| `## CLI reference` | the `lightning <group> <cmd>` surface the skill uses |
| `## Python SDK` | the equivalent `lightning_sdk` calls (**omit if the skill is CLI-only** — e.g. `lightning-artifacts`) |
| `## Example workflows` | 2–4 real prompts this skill handles, each with the commands |
| `## Raw API fallback` | `lightning api <endpoint>` for anything the CLI/SDK doesn't wrap |
| `## Gotchas` | the sharp edges you hit while testing — this is the highest-value section |

### Conventions every skill follows

- **CLI-first.** Prefer the `lightning` CLI. `lightning
  api /path …` (a `gh api`-style raw client: `-X`, `-f`/`-F`, `-H`, `--input`,
  `-q`) is the escape hatch for endpoints the CLI doesn't wrap — reach for it
  before dropping to Python. Only add a Python section when it adds something the
  CLI can't do.
- **Never guess org / teamspace / cluster.** Resolve from `/v1/memberships` (and
  `/v1/projects/{id}/clusters` for the cloud account). If more than one fits and
  none is configured, the skill instructs the agent to **ask the user**.
- **Never hardcode secrets.** Read `LIGHTNING_API_KEY` from the environment; show
  `export LIGHTNING_API_KEY=...`, not a literal.
- **Document what you verified, including failure modes.** A gotcha like "this
  endpoint 401s on basic auth — mint a token first" is worth more than three
  paragraphs of prose. Every gotcha in these skills came from a real error.

### The standard setup block

Every skill that runs `lightning` opens `## Setup & auth` with the same install
line and troubleshooting table. Copy them verbatim from an existing skill (e.g.
`lightning-jobs`) and keep them identical across skills: each skill is
installable on its own, so the text can't live in a shared file.

- **Prefer the CLI in the current env, install into it if needed.** Someone running
  a coding agent in their dev environment is fine with it installing the tools it
  needs there, so the block uses the env's `lightning` when it is a recent Lightning
  AI CLI, and otherwise installs or upgrades `lightning-sdk` into that same env
  (`uv pip install -U`, else `python3 -m pip install -U`).
- **Check the version, not just the name.** `command -v lightning` also matches
  PyTorch Lightning's CLI and old installs, so the block reads the
  `Lightning CLI version …` line and compares it to a minimum. **Bump that minimum
  (in every skill) when a skill starts relying on a newer CLI feature.**
- **Plain `lightning …` in every command after that.** `uv tool install` and `uvx
  lightning-sdk …` are fallbacks for when there is no usable env or installing is
  blocked; they live in the table, not in examples.
- **Python comes with it.** Installing into the env also makes `lightning_sdk`
  importable there. Skills with Python snippets add the standard paragraph covering
  the fallback case (`uv run --with lightning-sdk`) and declaring it as a project
  dependency (ask first).

### The docs paragraph

End every skill's introduction, just before its first `##` section, with a docs paragraph.
It tells the agent where to look for anything the skill doesn't cover, and the links keep
serving current docs even when an installed skill is months old.

1. Link the skill's main docs pages as Markdown: add `.md` to the `lightning.ai/docs` URL.
   Link only pages that cover what the skill does, and leave this part out if none do.
2. Then copy the fallback line verbatim:

```markdown
Docs: [Sandbox](https://lightning.ai/docs/platform/build/sandbox.md). For anything this skill
doesn't cover, read [llms.txt](https://lightning.ai/llms.txt), which lists every Lightning AI
docs page. Add `.md` to any `lightning.ai/docs` URL to get the page as Markdown.
```

`scripts/check_consistency.py` fails a skill that doesn't link `https://lightning.ai/llms.txt`.

## Test a skill before committing it (required)

Skills are only useful if their commands run. Verify against a control plane —
production `lightning.ai` or a local/dev one — before opening a PR.

```bash
# point the CLI at the control plane (omit LIGHTNING_CLOUD_URL for prod lightning.ai)
export LIGHTNING_CLOUD_URL=http://localhost:9800     # dev control plane, if testing locally
export LIGHTNING_API_KEY=<key>
export LIGHTNING_USER_ID=<user-id>                   # optional

uv pip install -U lightning-sdk || python3 -m pip install -U lightning-sdk   # test against the latest release
lightning --version                                  # must print "Lightning CLI version <latest>"
lightning api /v1/memberships -q '.memberships[] | [.name, .projectId] | @tsv'
```

Then **run every command in the skill top to bottom** with real values and
confirm the result — not just that it exits 0, but that it does the thing (fetch
the URL you minted, list the resource you created, etc.). When you hit an error,
fix the command and record the cause as a gotcha. The commit history here is full
of `… (live-verified)` / `Fix skills from live testing …` for exactly this
reason — treat live testing as part of authoring, not an afterthought.

Tips:
- `LIGHTNING_CLOUD_URL` retargets the whole CLI, so the same commands test a
  local control plane and prod.
- Prefer resolving ids at runtime (`PID=$(lightning api … -q .…)`) in examples so
  they're copy-paste-safe rather than pinned to one account.
- `-q` needs the `jq` binary; note that where you rely on it.

## Add, update, or remove a skill

**Add:** create `lightning-<area>/SKILL.md`, write and test it, then add a row to
the table in `README.md`. If it introduces a new capability worth calling out,
mention it in the README intro too. Public skills also need their directory added
to the `skills` array in `.claude-plugin/plugin.json`, or the Claude Code plugin
won't ship them. Every skill here is public: internal-only skills live in a
separate private repo, not this one.

**Update:** edit the `SKILL.md`. Re-run the affected commands against a control
plane before committing — the API may have changed under you. Keep the README row
in sync if the scope changed.

**Remove:** delete the directory, its `README.md` row, and its entry in the
`skills` array in `.claude-plugin/plugin.json`. A path left behind in that array
fails `claude plugin validate` and the runtime reports it as a load failure, so
run `claude plugin validate . --strict` before you push.

Keep changes scoped to one skill per PR where you can; it makes review and
`npx skills add` selection cleaner.

## Python checks

Skills that ship scripts (such as `lightning-jobs/progress.py`)
are linted, type-checked and tested on every PR. [AGENTS.md](AGENTS.md) covers setting
up the checks locally with pre-commit, and the rules scripts follow: standard library only,
Python 3.9 or newer, and every platform Claude Code runs on.

## Open a PR

```bash
git checkout -b feat/<issue>-<area>-skill
git add lightning-<area>/SKILL.md README.md .claude-plugin/plugin.json
git commit -m "feat(<area>): add lightning-<area> skill"
git push -u origin HEAD
gh pr create --fill
```

Branches are named `<type>/<issue>-<description>`; drop `<issue>-` when the work tracks no
GitHub issue. Commit messages follow [Conventional Commits](https://www.conventionalcommits.org/).

In the PR description, say **what control plane you tested against** and paste a
line or two of evidence (the URL you minted, the resource you listed). That's what
tells a reviewer the skill actually works.

## Release and roll back

Merging to `main` doesn't ship anything. Users install from the `stable` branch: the Claude
directory tracks it, and the marketplace entry in `.claude-plugin/marketplace.json` pins
`ref: "stable"`.

```
merge PRs to main  →  release PR opens  →  a maintainer merges it  →  tag vX.Y.Z  →  stable moves
```

- **Write Conventional Commit messages** (`feat:`, `fix:`, `docs:` …). release-please reads them
  to pick the next version and write `CHANGELOG.md`: `fix` bumps the patch, `feat` the minor,
  and `!` or a `BREAKING CHANGE:` footer the major.
- **Release:** review the open `chore(main): release X.Y.Z` PR and merge it. The `release`
  workflow tags the commit and fast-forwards `stable` to it. Don't edit versions or
  `CHANGELOG.md` by hand.
- **Roll back:** revert the bad change on `main` (`git revert`, as a normal PR), then merge the
  next release PR. Users get a new, higher version with the old content. Never move `stable`
  backwards: Claude Code only updates people when the version goes up.
- **After the first release**, delete `release-as` from `release-please-config.json`, or every
  release stays at `1.0.0`.

## Install / try a skill locally

```bash
npx skills add Lightning-AI/skills -s lightning-<area>   # via skills.sh
# or copy the folder into your agent's skills dir:
cp -r lightning-<area> ~/.claude/skills/
```

To try the whole set the way a plugin user gets it, load the repo as a plugin and
check the inventory:

```bash
claude plugin validate . --strict                  # manifests are well-formed
claude --plugin-dir . plugin details lightning     # skills discovered + token cost
claude --plugin-dir .                              # then /lightning:lightning-<area>
```
