---
name: lightning-studios
description: Manage Lightning AI Studios (cloud dev machines with CPUs/GPUs) - create, start, stop, delete studios, switch machine types, run commands in them (including long detached runs with live progress tracking), upload/download files, and SSH in. Use when the user wants to work with lightning.ai Studios, needs a cloud GPU dev box, or asks to run something "on a studio". Also load it before launching or resuming any detached run on a Studio, even one driven by your own helper scripts, a handoff note or the summary of a compacted conversation, and load it again after a compaction; every such run needs the live progress bar from lightning-jobs/progress.py.
license: Apache-2.0
compatibility: Requires Python with uv or pip, the lightning CLI from the lightning-sdk package (installed on demand), network access to lightning.ai, and a Lightning AI account.
---

# Lightning AI Studios

A Studio is a persistent cloud development machine on [lightning.ai](https://lightning.ai). Its filesystem persists across sessions; compute (CPU/GPU) attaches on start and detaches on stop.

## Setup & auth

```bash
export DEBUG=0 LIGHTNING_DEBUG=0   # an inherited DEBUG=1 logs the Authorization header; set this in every new shell
# Use the Lightning AI CLI from the current env; install or upgrade it there if it's missing or older than 2026.9.18
v=$(lightning --version 2>/dev/null | sed -n 's/^Lightning CLI version //p')
[ -n "$v" ] && [ "$(printf '%s\n' 2026.9.18 "$v" | sort -V | head -1)" = 2026.9.18 ] \
  || uv pip install -U lightning-sdk || python3 -m pip install -U lightning-sdk
lightning --version   # must print "Lightning CLI version …"
lightning login                     # browser flow; or headless:
export LIGHTNING_API_KEY=...        # service account key (lit_sa_...) as Bearer token; LIGHTNING_USER_ID optional for legacy Basic auth
```

Run `python3 scripts/lit_env.py preflight` to verify env safety, CLI version, auth, and teamspace. Credentials live in `~/.lightning/credentials.json`. Install fallbacks: `uv tool install lightning-sdk`, or `UV_CACHE_DIR=/tmp/uv UV_TOOL_DIR=/tmp/uv-tools uvx lightning-sdk …` in read-only sandboxes.

## Resolving org and teamspace (do this first)

Every Studio lives in a teamspace (`owner/teamspace`). **Never guess.** Resolve via `--teamspace owner/teamspace`, `LIGHTNING_TEAMSPACE`, or `lightning config get teamspace`. If ambiguous, list memberships and **ask the user**:

```bash
lightning api /v1/memberships | jq -r '.memberships[] | [.ownerType, .name, .projectId] | @tsv'
lightning config set teamspace <owner>/<teamspace>
```

Separate `org=`/`user=` args are deprecated. On a scoped key with one unique `projectId`, resolve owner slug via `/v1/orgs/<ownerId>` (org) or `/v1/users/search -X GET -f "query=<ownerId>"` matching `.id` exactly (user). To switch accounts cleanly, isolate `LIGHTNING_CREDENTIAL_PATH` in a `chmod 700` temp dir with `unset LIGHTNING_API_KEY LIGHTNING_USER_ID LIGHTNING_AUTH_TOKEN`.

## CLI reference

Always pass `--name` and `--teamspace owner/teamspace` explicitly in scripts:

```bash
# create (registers filesystem, does NOT attach compute)
lightning studio create --name my-studio --teamspace owner/teamspace [--cloud PROVIDER]

# start compute (blocking; --create makes it if missing; --gpus and --machine are mutually exclusive)
lightning studio start --name my-studio --teamspace owner/teamspace --machine CPU [--create] [--interruptible]
lightning studio start --name my-studio --teamspace owner/teamspace --gpus H200:1 --cloud lightning-baremetal

# manage
lightning studio list --teamspace owner/teamspace [--all] [--sort-by status]
lightning studio switch --name my-studio --teamspace owner/teamspace --machine H200   # requires Running studio
lightning studio stop --name my-studio --teamspace owner/teamspace
lightning studio delete my-studio --teamspace owner/teamspace -y                     # NAME positional; -y required non-interactively

# interactive human SSH (agents should prefer studio.run* below)
lightning studio ssh --name my-studio --teamspace owner/teamspace
lightning ssh configure --name my-studio --teamspace owner/teamspace
lightning studio connect my-studio --teamspace owner/teamspace --machine CPU
```

### Files: `lit://` paths (use `lightning cp`, never `studio.upload_file`)

Studio paths use `lit://<owner>/<teamspace>/studios/<studio-name>/<path>`. Exactly one side must be `lit://`; directories need `-r`.

```bash
lightning cp ./train.py lit://owner/teamspace/studios/my-studio/train.py     # upload
lightning cp -r lit://owner/teamspace/studios/my-studio/logs/ ./logs         # download dir
lightning ls lit://owner/teamspace/studios/my-studio                         # list (-r recursive, --json)
lightning rm lit://owner/teamspace/studios/my-studio/old.txt [-r] [-f]
```

- **Do NOT call `studio.upload_file()` / `upload_folder()` on production** — the proxy filesystem upload endpoint returns `HTTP 403 Forbidden` under lockdown. Use `lightning cp lit://...` (or `git clone` inside the Studio).
- **`cp -r` copies a folder's contents, not the folder itself.** Name the target directory explicitly (`lit://…/studios/my-studio/proj/`) and verify with `lightning ls -r`.
- **Uploads land asynchronously on the Studio's disk.** Wait until `md5sum` inside the Studio matches before launching commands (`upload_landed` in [references/python-helpers.md](references/python-helpers.md)).

## Python SDK

```python
from lightning_sdk import Machine, Studio, Teamspace

ts = Teamspace("my-org/my-teamspace")
studio = Studio(name="my-studio", teamspace=ts, cloud="lightning-baremetal", create_ok=True)
studio.start(machine=Machine.CPU)                                 # blocking; interruptible=True for spot
out = studio.run("nvidia-smi")                                    # raises RuntimeError on non-zero exit
out, code = studio.run_with_exit_code("pytest -q")                # returns exit code without raising
out, code = studio.run_and_detach("python train.py", timeout=30)  # detaches in background
studio.download_file("outputs/model.ckpt", "model.ckpt")
studio.switch_machine(Machine.H200)
studio.set_env({"RUN_TAG": "v1"})                                 # partial=True merges
studio.stop()                                                     # releases compute, keeps filesystem
```

**Production-safe lifecycle helpers (`bounded`, `wait_ready`, `start_ready`, `upload_landed`, and full CPU→GPU workflow)** live in [references/python-helpers.md](references/python-helpers.md). Always wrap blocking SDK calls in `bounded()` with a deadline and stop the Studio inside `except`/`finally`.

### Machine types & launching on a GPU

Common SKUs: `CPU_SMALL`, `CPU`, `CPU_X_2/4/8/16`, `DATA_PREP(_MAX/_ULTRA)`, `T4(_SMALL/_X_2/4/8)`, `L4(_X_2/4/8)`, `L40S(_X_2/4/8)`, `RTXP_6000(_X_2/4/8)`, `A100(_X_2/4/8)`, `H100(_X_2/4/8)`, `H200(_X_2/4/8)`, `B200(_X_8)`. Pick live SKUs per cloud account via `python3 scripts/lit_env.py pick-machine --family H200 --gpus 1` or `ts.list_machines(cloud_account=a.cluster_id)`.

- **A Studio's cloud account is fixed at creation (`studio switch` cannot change clouds).** Create the Studio on an account that sells your GPU at your count (`cloud=<cluster_id>`, e.g. `lightning-baremetal` — never display names like `"Lightning Cloud"`).
- **Ask the user before starting any GPU** (machine, cloud account, $/hr, ceiling cost).
- **Prevent silent CPU downgrade:** if a Studio's cloud doesn't sell the requested GPU, `studio start` can silently boot on CPU. Do setup (`pip`/`uv`, downloads, builds with `TORCH_CUDA_ARCH_LIST=9.0`) on CPU, switch to GPU, then assert `nvidia-smi` reports the expected GPU count and model.

## Live progress for detached runs (required)

Every detached run on a Studio needs a live progress bar via `lightning-jobs/progress.py` (see [`../lightning-jobs/SKILL.md`](../lightning-jobs/SKILL.md#live-progress-eta-and-setbacks)). **Reload this skill after conversation compaction.**

Launch unbuffered (`-u`) and append `PROGRESS_EXIT $?` to the log:

```bash
cd ~/src && rm -f train.exit && nohup sh -c 'python -u train.py > train.log 2>&1; c=$?; echo PROGRESS_EXIT $c >> train.log; echo $c > train.exit' </dev/null >/dev/null 2>&1
```

Watch from your machine (outside the agent sandbox):

```bash
python3 <LIGHTNING_JOBS_SKILL_DIR>/progress.py watch --studio exp-1 --log src/train.log --teamspace my-org/my-teamspace
```

## Raw API fallback

```bash
PID=$(lightning api /v1/memberships | jq -r '.memberships[] | select(.name=="<teamspace>") | .projectId' | head -1)
# Endpoint is `/cloudspaces` (one word), called BARE (adding -F without -X GET sends POST -> 400)
lightning api "/v1/projects/${PID}/cloudspaces" -q '.cloudspaces[] | [.name, .clusterId, .state] | @tsv'
```

Note: on some production accounts `lightning studio list` and `ts.studios` hit `403` on `/v1/auth/whoami`; the `/v1/projects/${PID}/cloudspaces` endpoint above works reliably.

## Gotchas

- **`DEBUG=1` leaks `Authorization` headers.** Keep `DEBUG=0 LIGHTNING_DEBUG=0` in every shell.
- **Stop Studios when done.** Attached compute bills continuously; prefer `lightning-jobs` for one-shot runs so crashes stop billing automatically. Run `python3 scripts/lit_env.py check-orphans --teamspace <owner>/<ts>` when done.
- **Disabling `auto_sleep` or setting `auto_sleep_time`** converts a free CPU Studio to paid.
- **`Running` is not ready.** Poll `studio.run_with_exit_code("python -c pass")` until `"setting things up"` disappears (`true` succeeds too early). If stuck >10 min, stop and create a fresh Studio.
- **`studio.switch_machine()` can raise `400 "cannot switch to a Studio"` and still switch.** Catch that message and verify via `nvidia-smi`.
- **Check VRAM before relaunching:** `nvidia-smi --query-compute-apps=pid,used_memory --format=csv,noheader` must be empty.
- **Non-interactive `lightning studio delete` without `-y` aborts** and leaves the Studio billing.
- **`uv run` needs `env -u UV_LIGHTNING_VIRTUALENV_ROOT`** inside fresh Studios and Studio jobs.
- **Detach with `nohup … </dev/null >/dev/null 2>&1`** to prevent `nohup: ignoring input` from flooding subsequent `studio.run*()` calls.
- **`studio.run*()` fails with HTTP 500 on invalid UTF-8** (e.g. `tail -c N` slicing a multi-byte char). Use `tail -n N` or `iconv -c -f utf-8 -t utf-8`.
- **Studio `AWS_CONFIG_FILE` points at Cloudflare R2.** Pass explicit `endpoint` and `region` when using `boto3`/`obstore` against AWS S3.
- **Never pass both `teamspace="owner/ts"` and `org=`/`user=`** (`ValueError`).
