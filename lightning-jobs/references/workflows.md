# Lightning Jobs: Python workflows

Detailed Python SDK workflows referenced from [`../SKILL.md`](../SKILL.md).

## Run a local script on a GPU Studio job and bring outputs back

Image jobs have no home-artifact capture and no Lightning credentials inside the container. Use a
Studio job when outputs must come back automatically via the teamspace Drive (`jobs/<job-name>/`).

Pick `ACCOUNT` and `MACHINE` from `scripts/lit_env.py pick-machine` (or `ts.list_machines`), and
confirm the hourly rate and ceiling cost with the user before starting any GPU.

```python
import time
from lightning_sdk import Job, Machine, Studio

# Helpers live in lightning-studios/references/python-helpers.md:
#   start_ready, upload_landed (uses `lightning cp`, never studio.upload_file), stop_quietly

TEAMSPACE = "my-org/my-teamspace"
ACCOUNT = "lightning-baremetal"
MACHINE = Machine.H200

studio = Studio("run-train", teamspace=TEAMSPACE, cloud=ACCOUNT, create_ok=True)
assert studio.cloud_account == ACCOUNT, f"{studio.name} is on {studio.cloud_account}: pick a new name"
try:
    start_ready(studio, Machine.CPU)
    upload_landed(studio, TEAMSPACE, "train.py", "train.py")
    job = Job.run(
        name=f"train-{int(time.time())}",
        machine=MACHINE,
        studio=studio,  # do NOT pass teamspace= alongside a Studio object
        cloud=ACCOUNT,
        command="nvidia-smi --query-gpu=name,memory.total --format=csv,noheader && env -u UV_LIGHTNING_VIRTUALENV_ROOT uv run train.py",
        max_run_attempts=1,
    )
    deadline = time.time() + 20 * 60  # first job from a Studio waits ~5 min for a snapshot
    while str(job.status).endswith("Pending"):
        if time.time() > deadline:
            job.stop()
            raise TimeoutError(f"{job.name} still Pending after 20 min")
        time.sleep(15)
finally:
    stop_quietly(studio)  # the job runs on the snapshot, not the live Studio

job.wait(interval=15, timeout=2 * 3600, stop_on_timeout=True)
print(job.status, job.total_cost)
job.download_artifacts("outputs", "outputs")
```

Later jobs from the same Studio reuse its snapshot and leave `Pending` sooner.

## Parameter sweep

```python
for lr in ["1e-3", "3e-4", "1e-4"]:
    Job.run(
        name=f"sweep-lr-{lr}",
        machine=Machine.T4,
        studio="exp-1",
        command=f"python train.py --lr {lr}",
        env={"RUN_TAG": f"lr-{lr}"},
        teamspace="my-org/my-teamspace",
        interruptible=True,
    )
# Each writes outputs to $LIGHTNING_ARTIFACTS_DIR; read from the source Studio under /teamspace/jobs/<name>/
```

## Multi-machine training (MMT)

Multi-machine jobs use the same `Job.run(..., num_machines=N)` call. Key semantics:

- `num_machines > 1` requires an Early Access cohort on public prod (Tier B).
- **All-fail node semantics:** if any worker rank fails, the entire job fails; `max_run_attempts > 1`
  is refused for MMT jobs. Checkpoint frequently to direct S3/R2 or kernel-mounted VAST/Lustre/EFS
  (never `rclone` FUSE) and drive recovery from an outer watchdog script.
- Inspect per-rank logs with `lightning job logs <name> --rank <N>` or `for w in mmt.machines: print(w.logs)`.
