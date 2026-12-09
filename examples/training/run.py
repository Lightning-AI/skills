# /// script
# requires-python = ">=3.11"
# dependencies = ["lightning-sdk>=2026.12.2"]
# ///
"""Submit a bundled training recipe from an authenticated machine and collect its outputs."""

import argparse
import re
import shlex
from pathlib import Path

from lightning_sdk import Job, Machine, Status, Studio

HERE = Path(__file__).resolve().parent
LM = ("datasets==5.2.0", "accelerate==1.16.0", "transformers==5.27.0")
TRL = (*LM, "trl==1.19.0")
# Files sent to the job, Python packages, shell steps, directories to download.
RECIPES = {
    "pretrain": (("prepare.py", "train.py", "reload.py"), LM, (), ("wiki-gpt2", "checkpoints")),
    "sft": (("sft.py", "route_news.py"), TRL, ("python sft.py", "python route_news.py"), ("sft-model",)),
    "dpo": (("dpo.py",), TRL, ("python dpo.py",), ("dpo-model",)),
    "grpo": (("grpo.py",), TRL, ("python grpo.py",), ("grpo-model",)),
    "receipt": (("check_receipt.py",), (), ("python check_receipt.py",), ()),
    "autoencoder": (
        ("autoencoder.py", "encode.py"),
        ("lightning",),
        ("python autoencoder.py", "python encode.py", "mkdir model && mv autoencoder.ckpt model/"),
        ("model",),
    ),
    "fabric": (("fabric_loop.py",), ("lightning",), ("python fabric_loop.py",), ()),
    "accuracy": (("accuracy.py",), ("torchmetrics",), ("python accuracy.py",), ()),
    "nccl": (("check_gpus.py",), (), ("torchrun --standalone --nproc-per-node=gpu check_gpus.py",), ()),
}


def job_command(recipe, name, machine, nodes, epochs, corpus_job=None, resume_epoch=0):
    files, packages, steps, _ = RECIPES[recipe]
    work = "run-" + name
    lines = [
        "set -eu -o pipefail",
        f'mkdir "$LIGHTNING_ARTIFACTS_DIR/{work}"',
        f'cd "$LIGHTNING_ARTIFACTS_DIR/{work}"',
        "mkdir metrics",
    ]
    if packages:
        lines.append("python -m pip install " + shlex.join(packages))
    for filename in files:
        lines.append(f"printf %s {shlex.quote((HERE / filename).read_text())} > {filename}")
    if recipe == "pretrain":
        launch = "python train.py"
        if nodes > 1 and machine.family == "CPU":
            launch = (
                'ACCELERATE_USE_CPU=true torchrun --nnodes "$NUM_NODES" --node-rank "$NODE_RANK" '
                '--nproc-per-node 1 --master-addr "$MASTER_ADDR" --master-port "$MASTER_PORT" train.py'
            )
        elif nodes > 1:
            launch = (
                'accelerate launch --multi_gpu --same_network --num_machines "$NUM_NODES" '
                '--num_processes "$WORLD_SIZE" --machine_rank "$NODE_RANK" '
                '--main_process_ip "$MASTER_ADDR" --main_process_port "$MASTER_PORT" train.py'
            )
        elif (machine.accelerator_count or 0) > 1 and machine.family != "CPU":
            launch = (
                f"accelerate launch --multi_gpu --num_machines 1 --num_processes {machine.accelerator_count} train.py"
            )
        prepare = f"cp -R /teamspace/jobs/{corpus_job}/run-{corpus_job}/corpus ." if corpus_job else "python prepare.py"
        restore = ()
        if resume_epoch:
            checkpoint = f"checkpoints/epoch-{resume_epoch}"
            restore = (
                "mkdir -p checkpoints",
                f"cp -R /teamspace/jobs/{corpus_job}/run-{corpus_job}/{checkpoint} {checkpoint}",
            )
        steps = (
            prepare,
            *restore,
            *(f"{launch} --epoch {i}" for i in range(resume_epoch + 1, resume_epoch + epochs + 1)),
            'if [ "${NODE_RANK:-0}" = 0 ]; then python reload.py wiki-gpt2; fi',
        )
    lines.append("(\n" + "\n".join(steps) + "\n) 2>&1 | tee metrics/run.log")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recipe", choices=RECIPES)
    parser.add_argument("--teamspace", required=True, help="owner/teamspace")
    parser.add_argument("--studio", required=True, help="existing source Studio name")
    parser.add_argument("--machine", required=True, help="authorized machine, e.g. CPU or RTXP_6000_X_2")
    parser.add_argument("--name", required=True, help="unique job name")
    parser.add_argument("--timeout", type=int, default=3600, help="seconds, including queue time")
    parser.add_argument("--epochs", type=int, default=1, help="pretraining epochs, restoring state between epochs")
    parser.add_argument("--nodes", type=int, default=1, help="number of machines for distributed pretraining")
    parser.add_argument("--corpus-job", help="single-machine pretrain job whose prepared WikiText corpus to reuse")
    parser.add_argument("--resume-epoch", type=int, default=0, help="restore this completed epoch from --corpus-job")
    parser.add_argument("--output", type=Path, default=Path("training-results"))
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", args.name):
        parser.error("--name must contain lowercase letters, digits, or hyphens")
    if min(args.nodes, args.epochs, args.timeout) < 1:
        parser.error("--nodes, --epochs, and --timeout must be positive")
    if args.recipe != "pretrain" and (args.nodes > 1 or args.epochs > 1):
        parser.error("--nodes and --epochs apply to pretrain")
    if args.corpus_job and (args.recipe != "pretrain" or not re.fullmatch(r"[a-z0-9][a-z0-9-]*", args.corpus_job)):
        parser.error("--corpus-job must name a previous pretrain job")
    if args.nodes > 1 and (not args.corpus_job or args.epochs != 1):
        parser.error("use --corpus-job for identical token IDs on every node and run one distributed epoch")
    if args.resume_epoch < 0 or (args.resume_epoch and (not args.corpus_job or args.nodes != 1)):
        parser.error("resume from a single-machine run with --corpus-job and a positive --resume-epoch")
    machine = Machine.from_str(args.machine)
    if args.recipe == "nccl" and machine.family in ("CPU", "DATA-PREP"):
        parser.error("this run requires GPUs")
    if args.recipe == "nccl" and (machine.accelerator_count or 0) < 2:
        parser.error("nccl checks communication between at least two GPUs")
    if args.recipe in ("sft", "dpo", "grpo") and machine.family != "CPU" and (machine.accelerator_count or 1) > 1:
        parser.error("the post-training recipes use one GPU per job")
    workers = args.nodes * (1 if machine.family == "CPU" else (machine.accelerator_count or 1))
    if args.recipe == "pretrain" and 32 % workers:
        parser.error("the global batch of 32 must divide evenly among workers")

    studio = Studio(args.studio, teamspace=args.teamspace, create_ok=False)
    command = job_command(args.recipe, args.name, machine, args.nodes, args.epochs, args.corpus_job, args.resume_epoch)
    job = Job.run(
        name=args.name, studio=studio, machine=machine, num_machines=args.nodes, command=command, max_run_attempts=1
    )
    print(job.link, flush=True)
    job.wait(timeout=args.timeout, stop_on_timeout=True)
    if job.status != Status.Completed:
        raise SystemExit(f"{job.name} ended with {job.status}. Inspect its logs with the Jobs skill.")
    source = next(w for w in job.machines if w.rank == 0) if args.nodes > 1 else job
    target = args.output / args.name
    for folder in ("metrics", *RECIPES[args.recipe][3]):
        source.download_artifacts(path=f"run-{args.name}/{folder}", target_dir=target / folder)
    print(target.resolve())


if __name__ == "__main__":
    main()
