# Run a training recipe without opening a Studio terminal

Use this workflow for the Lightning pretraining and post-training guides. The runner sends the Python files in the job command, waits for completion, and downloads the recipe's metrics and selected artifacts. It uses a Studio-backed job for artifact capture. The source Studio stays on its existing machine or can remain stopped.

## Inputs

Resolve the owner/teamspace and existing source Studio with the Jobs and Studios skills. Use the machine type and time limit authorized for the task. A scoped credential, configured teamspace, and machine choice let an agent run this without a browser, a file picker, or SSH. If there is no source Studio, the agent can create one using the [Studios skill](https://github.com/Lightning-AI/skills/tree/main/lightning-studios). For an authorized teamspace, this bootstraps a fresh CPU environment without touching any of its existing Studios:

```bash
STUDIO="training-$(python -c 'import uuid; print(uuid.uuid4().hex[:12])')"
lightning studio create --name "$STUDIO" --teamspace "$TEAMSPACE" &&
  lightning studio start --name "$STUDIO" --teamspace "$TEAMSPACE" --machine CPU &&
  lightning studio stop --name "$STUDIO" --teamspace "$TEAMSPACE"
```

Reuse that stopped source for subsequent jobs. Each job runs on its own machine.

## Run from a fresh workspace

Fetch the exact recipe revision into a new local directory. This also works when only the Jobs skill is installed.

```bash
git init -q lightning-training
git -C lightning-training fetch -q --depth=1 https://github.com/Lightning-AI/skills.git 850542ff5541ad2f9bd758432ac5c6d794dd6053
git -C lightning-training checkout -q --detach FETCH_HEAD
cd lightning-training/examples/training
```

Set `TEAMSPACE`, `STUDIO`, and `MACHINE` in the calling process from the resolved inputs. Pick a unique job name and retain it for subsequent inspection. For a bounded first run:

```bash
NAME="wiki-$(date -u +%Y%m%d%H%M%S)"
uv run run.py pretrain --teamspace "$TEAMSPACE" --studio "$STUDIO" \
  --machine "$MACHINE" --name "$NAME" --epochs 2 --timeout 1800
```

A successful invocation returns zero and prints the local artifact directory. Check `training-results/$NAME/metrics/run.log` for the held-out loss before and after each epoch, the worker count, and the prediction from reloading the export. The runner exits nonzero on training or download failure. The timeout includes queue time and requests a stop on expiry. If the caller disconnects, inspect the named job with the Jobs skill before submitting another. A completed job's artifacts remain downloadable through the SDK.

| Recipe argument | Machine | Evidence to inspect alongside `metrics/run.log` |
| --- | --- | --- |
| `pretrain` | CPU or GPUs | WikiText training and validation loss, `wiki-gpt2/` inference export, and resumable `checkpoints/` |
| `sft` | CPU or one GPU | `sft-model/routing-report.json` gives base and selected-checkpoint confusion matrices. The job also reloads the model to classify a new story. |
| `dpo` | CPU or one GPU | Held-out preference accuracy and reward margin, plus `dpo-model/` |
| `grpo` | CPU or one GPU | Base and trained sampled reward on held-out GSM8K questions, training reward variance, and `grpo-model/` |
| `receipt` | CPU | Three checks of the multi-turn receipt environment and grader |
| `autoencoder` | CPU or GPUs | Embedding shape after reload and `model/autoencoder.ckpt` |
| `fabric` | CPU or GPUs | Number of Fabric workers that completed the epoch |
| `accuracy` | CPU | Micro accuracy of 75% across unequal batches |
| `nccl` | At least two NVIDIA GPUs | Number of GPU workers that contributed to an all-reduce |

To resume a separate single-machine pretraining job, add `--corpus-job "$PREVIOUS_NAME" --resume-epoch 1` to a new invocation. Use the same machine topology. The previous job must have completed that epoch and its artifacts must remain in the same teamspace. The runner reads the original token IDs, tokenizer, and checkpoint from the teamspace job drive. `--epochs` is the number of additional epochs to run.

For a fresh distributed epoch on two machines, pass `--nodes 2 --corpus-job "$PREVIOUS_NAME"` and an authorized machine per node. A CPU run uses one Gloo worker per machine. A GPU run uses all visible GPUs. The previous single-machine job supplies identical preprocessed data to every node. The launcher uses the job-provided world size, node rank, and rendezvous address. Rank zero supplies the downloadable export.

For per-machine rates, use the Lightning cost estimation skill. For model registry and serving after evaluation, follow the Lightning deployments skill with the model and tokenizer exported by the selected run.
