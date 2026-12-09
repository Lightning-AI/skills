---
name: lightning-jobs
description: Launch and manage batch jobs on Lightning AI - run commands on cloud CPUs/GPUs from a Docker image or a Studio snapshot, monitor status, show live progress with an ETA and setback tracking (status-line bar + Monitor events), fetch logs, SSH into a running job or multi-machine worker, collect artifacts, and run multi-machine (distributed) training. Use when the user wants to run training, data processing, or any batch workload on lightning.ai, or asks to SSH into a job / MMT. Also load it before launching or resuming any job, even one driven by your own helper scripts, a handoff note or the summary of a compacted conversation, and load it again after a compaction; every such run needs the live progress bar from progress.py.
license: Apache-2.0
compatibility: Requires Python with uv or pip, the lightning CLI from the lightning-sdk package (installed on demand), network access to lightning.ai, and a Lightning AI account.
---

# Lightning AI Jobs

A Job runs a command on a dedicated cloud machine and terminates when done. Two flavors: **image jobs** (run inside any Docker image) and **studio jobs** (run inside a snapshot of an existing Studio's environment). Multi-machine distributed jobs are the same `Job` with `num_machines=N` (Tier B Early Access on public prod). The older `MMT` class and `mmt` CLI group are deprecated.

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

Run `python3 scripts/lit_env.py preflight` to verify `DEBUG=0`, CLI version, auth, and teamspace in one JSON check. Install fallbacks: `uv tool install lightning-sdk`, or `UV_CACHE_DIR=/tmp/uv UV_TOOL_DIR=/tmp/uv-tools uvx lightning-sdk …` in read-only sandboxes. If `lightning auth status` fails: on a laptop run `lightning login`; headlessly ask the user to set `LIGHTNING_API_KEY` in environment secrets (**never ask for a key in chat**). For Python snippets, use the same env (`uv run --with lightning-sdk` if installed via `uv tool`/`uvx`).

## Resolving org and teamspace (do this first)

Jobs live in a teamspace (`owner/teamspace`). **Never guess.** Pass `--teamspace owner/teamspace` (Python: `teamspace="owner/teamspace"`), or resolve from `LIGHTNING_TEAMSPACE` / `lightning config get teamspace`. If unset or multiple teamspaces exist, list them and **ask the user**:

```bash
lightning api /v1/memberships | jq -r '.memberships[] | [.ownerType, .name, .projectId] | @tsv'
lightning config set teamspace <owner>/<teamspace>
```

The separate `--org`/`--user` flags and `org=`/`user=` args are deprecated. On a scoped API key with a single unique `projectId`, resolve the owner slug via `/v1/orgs/<ownerId>` (when `ownerType=="organization"`) or `/v1/users/search -X GET -f "query=<ownerId>"` matching `.id` exactly. To switch accounts cleanly without inheriting env keys, isolate `LIGHTNING_CREDENTIAL_PATH` in a `chmod 700` temp dir with `unset LIGHTNING_API_KEY LIGHTNING_USER_ID LIGHTNING_AUTH_TOKEN`.

## CLI reference

Subcommands: `run`, `list`, `inspect`, `logs`, `ssh`, `stop`, `delete`, `rename`, `tag`, `untag`. `inspect`, `logs`, and `ssh` take `--rank N` on multi-machine jobs (`--rank` errors on single-machine jobs).

```bash
# image job (command runs in POSIX sh, NOT bash)
lightning job run --name my-job --teamspace owner/teamspace \
  --image python:3.11-slim --machine CPU --cloud lightning-baremetal \
  --command "python -c 'print(\"hello\")'" [-e KEY=VALUE ...] [--interruptible]

# studio job (snapshot of an existing Studio; command runs in bash; command required)
lightning job run --name my-job --teamspace owner/teamspace \
  --studio my-studio --machine H200 --cloud lightning-baremetal --command "python train.py"

# private registry image
lightning job run ... --image-credentials <secret-name> [--cloud-account-auth]

# monitor / manage (no `status` subcommand — read `.status` from `inspect`)
lightning job list --teamspace owner/teamspace [--all] [--sort-by status] [--json]
lightning job inspect my-job --teamspace owner/teamspace
lightning job stop my-job --teamspace owner/teamspace
lightning job delete my-job --teamspace owner/teamspace -y   # -y/--yes required non-interactively

# logs — snapshot by default; --follow streams; --query/--severity filter server-side while Running
lightning job logs my-job --teamspace owner/teamspace [--follow] [--tail 100] [--timestamps]
lightning job logs my-job --teamspace owner/teamspace --query error --severity error

# multi-machine training: same command plus --num-machines (Tier B Early Access on public prod)
lightning job run --name my-mmt --teamspace owner/teamspace --cloud lightning-baremetal \
  --image pytorch/pytorch:2.5.1-cuda12.4-cudnn9-runtime --num-machines 2 --machine H200_X_8 \
  --command "torchrun --nproc_per_node=8 train.py"
lightning job logs my-mmt --teamspace owner/teamspace [--follow] [--tail 50] [--rank 1]
lightning job ssh my-mmt --teamspace owner/teamspace [--rank 1]   # interactive human use only
```

## Python SDK

```python
from lightning_sdk import Job, Machine, Status, Teamspace

ts = Teamspace("my-org/my-teamspace")
job = Job.run(
    name="my-job",              # platform renames on clash — read job.name back
    machine=Machine.H200,       # case-sensitive; pair with explicit cloud=
    cloud="lightning-baremetal",
    image="python:3.11-slim",   # OR studio=<Studio|name> (mutually exclusive; omit teamspace= if Studio obj)
    command="nvidia-smi --query-gpu=name,memory.total --format=csv,noheader && python train.py",
    teamspace=ts,
    env={"RUN_MODE": "prod"},   # NEVER pass secrets/tokens via env= — visible to whole teamspace
    interruptible=False,
    max_run_attempts=1,         # MMT jobs refuse max_run_attempts > 1
)
job.wait(interval=15, timeout=3600, stop_on_timeout=True)
print(job.status, job.total_cost)   # total_cost settles asynchronously over 1-3 min
if job.status == Status.Failed:
    print(str(job.logs))
```

Full Studio-job upload/launch and parameter-sweep Python recipes live in [references/workflows.md](references/workflows.md).

### Image vs studio jobs & artifacts

| | Studio job | Image job |
|---|---|---|
| Shell dialect | `bash` | POSIX `sh` (`set -o pipefail`, `[[ ]]`, arrays fail) |
| `command` | required | optional (falls back to image entrypoint) |
| `entrypoint`, `image_credentials`, `cloud_account_auth` | forbidden | allowed |
| Artifacts | write under `$LIGHTNING_ARTIFACTS_DIR` (Studio home) | none by default; route via `path_mappings` or direct S3/R2 |
| Scratch disks | `scratch_disks={"data": 100}` (GiB, `/teamspace/scratch/`) | forbidden |

- **Reading Studio job outputs:** from a Studio, read outputs under `/teamspace/jobs/<job-name>/` (read-only; writing there raises `Errno 30`). From anywhere, copy a specific subfolder via Drive:
  ```bash
  lightning cp -r lit://<owner>/<teamspace>/jobs/<job-name>/outputs/ ./outputs
  ```
  **Never list or copy the `jobs/<job-name>/` root** (dotfiles/caches can hang `lightning ls`). In Python: `job.list_artifacts("outputs", recursive=True)` and `job.download_artifacts("outputs", "outputs")`.
- **Image jobs have no home-artifact capture and no `LIGHTNING_API_KEY` inside the container.** Print small receipts to stdout, write checkpoints directly via `obstore`/`boto3` (with explicit endpoint/region to avoid Studio `AWS_CONFIG_FILE` collisions), or use a Studio job.
- **Never use `rclone` FUSE for checkpoints or cross-node weight sync** (~30s write-back lag and 10s–8766h directory cache). Use direct object-store I/O or kernel-mounted VAST/Lustre/EFS.

### Selecting machines & the first minute after launch

**Pick live machines per cloud account** using `python3 scripts/lit_env.py pick-machine --family H200 --gpus 1` or `ts.list_machines(cloud_account=a.cluster_id)`. Never pass display names (`"Lightning Cloud"`) to `cloud=`; pass `cluster_id` (`lightning-baremetal`, `lightning-public-prod`). Prefer Lightning's own accounts first, treat `wait_time` of `300` or `10800` as placeholders, and **ask the user before starting any GPU** with the machine, cloud account, hourly rate, and ceiling cost.

Always start `--command` with a hardware/directory assertion (`nvidia-smi --query-gpu=name,memory.total --format=csv,noheader && pwd && ...`), check `lightning job logs <name> --tail 40` within the first minute of `Running`, and stop immediately on traceback or wrong hardware. Run `python3 scripts/lit_env.py check-orphans --teamspace <owner>/<ts>` when finishing.

**Prefer a job to a Studio for one-shot runs:** a job stops billing when its command exits (crash included), whereas a crashed run on a Studio leaves the GPU billing idle.

## Live progress, ETA and setbacks

For any job long enough to watch, emit `PROGRESS <step>/<total>` (and `PROGRESS_PHASE <name> <i>/<n>`) from rank 0 only, then run `<SKILL_DIR>/progress.py` (see [references/progress.md](references/progress.md) for full details). **After conversation compaction, reload this skill before the next launch.**

```python
print(f"PROGRESS {step}/{total_steps}", flush=True)
```

1. **Start the poller** as a background Bash command **outside the agent sandbox** (SDK calls fail inside it):
   ```bash
   python3 <SKILL_DIR>/progress.py watch <job-name> --teamspace <owner>/<teamspace>
   ```
   Verify counts appear with `python3 <SKILL_DIR>/progress.py statusline`.
2. **Watch events** with a Monitor running `python3 <SKILL_DIR>/progress.py events --run <RUN>` (add `--all` where no status line exists), re-arming on expiry.
3. **Offer the status-line bar once** if `watch` says it isn't configured (`statusline --config --user`).
4. **Relaunch a failed run into the same run** with `progress.py watch <new-job> --run <RUN> --note "<fix>"`, or close it with `progress.py abandon <RUN>`.

## Raw API fallback

Call list endpoints as **plain GETs** and slice with `-q` (adding `-f`/`-F` without `-X GET` turns `lightning api` into a POST and returns `400`):

```bash
PID=$(lightning api /v1/memberships | jq -r '.memberships[] | select(.name=="<teamspace>") | .projectId' | head -1)
lightning api "/v1/projects/${PID}/jobs" -q '.jobs[] | [.id, .name, .status, .message] | @tsv'
lightning api "/v1/projects/${PID}/jobs/${JOB_ID}"
lightning api "/v1/projects/${PID}/multi-machine-jobs" -q '.multiMachineJobs[].name'
```

## Gotchas

See [references/recovery.md](references/recovery.md) for the full symptom-to-fix table. Critical invariants:

- **`DEBUG=1` leaks `Authorization` headers.** Always keep `DEBUG=0 LIGHTNING_DEBUG=0`; rotate keys if printed.
- **`max_runtime` is NOT a wall-clock or spend cap.** It is a GCP DWS reservation length and a no-op elsewhere. Enforce Linux `timeout <secs>` inside `--command` and `job.wait(timeout=..., stop_on_timeout=True)` outside.
- **`-e` / `env=` values are visible to the whole teamspace.** Never pass HF, W&B, or API tokens via `-e`.
- **`lightning job delete` without `-y` aborts non-interactively** and leaves the job alive.
- **`Pending` after `Running` is artifact capture**, not a retry — let `job.wait()` finish. Provisioning (`Pending`) IS billed (`startedAt` → `stoppedAt`), including Docker image pulls.
- **`uv run` in Studio jobs needs `env -u UV_LIGHTNING_VIRTUALENV_ROOT`** to avoid broken conda-symlink errors.
- **Taken job names are silently renamed** — read `job.name` back. `--machine` is case-sensitive.
- **Never pass `teamspace=` alongside a `Studio` object** (`ValueError`); omit `teamspace=`.
- **Peak VRAM on an H200 doesn't carry over to an 80 GB H100** (allocator/autotuning grow into free VRAM); smoke-test on the target GPU first.
- **Reconnecting `job.logs(follow=True)` replays saved lines** and ignores `since` while Running; deduplicate by timestamp (handled automatically by `progress.py`).
- **Finished jobs using legacy log files reject `--query`/`--severity`** server-side — fetch unfiltered and grep locally.
- **`job inspect` lacks failure messages** — read `.message` from `/v1/projects/$PID/jobs`.
- **`lightning cp` defaults to `lightning-public-prod`** — when uploading scripts/data read by jobs on another cluster (such as `lightning-baremetal`), always pass `--cloud-account lightning-baremetal`, otherwise the job silently runs stale files from that cluster's separate Drive backing store.
