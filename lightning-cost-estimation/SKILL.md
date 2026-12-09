---
name: lightning-cost-estimation
description: Estimate and compare what a workload costs on Lightning AI - fetch live per-hour GPU/CPU machine prices from the accelerator catalog for every cloud (Lightning Cloud, AWS, GCP, Lambda Labs, Nebius, Voltage Park), size hardware for a model, then quote a training run, fine-tune, serving deployment or data-prep job over hours to months, including spot rates, multi-node fan-out and Drive storage. Use when the user asks "how much would it cost to train/serve X", "what's the price of an H100/B200 on lightning", "how much for 32 8xH100 nodes for 2 weeks", "which cloud is cheapest for this", "what will my monthly bill be", or wants hardware sized for a model before pricing it.
license: Apache-2.0
compatibility: Requires Python with uv or pip, the lightning CLI from the lightning-sdk package (installed on demand), network access to lightning.ai, and a Lightning AI account.
---

# Lightning AI cost estimation

Every machine price on [lightning.ai/pricing](https://lightning.ai/pricing) comes from one public endpoint. **Always fetch prices, capacity, and SKU slugs live; never quote from memory.**

**1 Lightning credit = $1 USD.** Machines bill **per second** while allocated; storage bills daily. Docs: [billing FAQ](https://lightning.ai/docs/platform/overview/faq/billing.md) · [manage costs](https://lightning.ai/docs/platform/team-management/organizations/manage-costs.md).

## Setup & auth

**The accelerator catalog needs no auth**, so `python3 scripts/lit_env.py pick-machine` or plain `curl` works before login:

```bash
python3 scripts/lit_env.py pick-machine --family H200 --gpus 1
curl -s "https://platform.lightning.ai/v1/core/accelerators?cloudProvider=MACHINE" | jq '.accelerator | length'
```

When signed in (or if `curl` is blocked), `lightning api "<path>"` returns the same JSON:

```bash
export DEBUG=0 LIGHTNING_DEBUG=0   # inherited DEBUG=1 leaks Authorization headers
v=$(lightning --version 2>/dev/null | sed -n 's/^Lightning CLI version //p')
[ -n "$v" ] && [ "$(printf '%s\n' 2026.9.18 "$v" | sort -V | head -1)" = 2026.9.18 ] \
  || uv pip install -U lightning-sdk || python3 -m pip install -U lightning-sdk
lightning api "/v1/core/accelerators?cloudProvider=MACHINE"
```

## Resolving org and teamspace (only for availability checks)

Pricing is global, but checking which cloud accounts a user can launch on requires their teamspace (**never guess**):

```bash
lightning api /v1/memberships | jq -r '.memberships[] | [.ownerType, .name, .projectId] | @tsv'
PID=$(lightning api /v1/memberships | jq -r '.memberships[] | select(.name=="<teamspace>") | .projectId' | head -1)
lightning api "/v1/projects/$PID/clusters" | jq -r '.clusters[].id'
```

Don't quote an unavailable cloud as the primary recommendation; note it only as "available if you enable that cloud account".

## The accelerator catalog

`GET https://platform.lightning.ai/v1/core/accelerators?cloudProvider=<PROVIDER>` → `{"accelerator": [...]}`.

| Field | Meaning |
|---|---|
| `cost` | **On-demand USD/hr for the whole instance, not per GPU.** `$36` on 8×H200 = `$4.50/GPU-hr`. |
| `spotPrice` | Interruptible USD/hr. **`0` means no spot**, not free. Spot isn't always cheaper than `cost` — take `min` over non-zero values. |
| `family`, `resources.gpu`, `resources.gpuType` | Hardware identity (`H100` × `8` × `nvidia-h100-80gb`). **Compare clouds on these, never slugs.** |
| `slugMultiCloud` / `slug` / `instanceId` | Provider-specific SKU names (differ across clouds for identical GPUs). |
| `resources.memoryMb`, `.cpu`, `.storageGb` | Host RAM / vCPU / disk (sanity-check outliers before quoting). |
| `outOfCapacity`, `availableInSeconds` | Live availability & wait. **Out-of-capacity or 10⁴–10⁶ s wait is not a usable quote.** |
| `dwsOnly` / `dwsCost` | GCP Dynamic Workload Scheduler (queued batch only, not always-on endpoints). |
| `reservable` / `capacityBlockPrice` | AWS reserved capacity blocks for multi-week runs. |
| `isTierRestricted`, `enabled`, `clusterId` | Plan-tier gate, live status, and `--cloud` target id. |

### Cloud providers

| `cloudProvider=` | Cloud | `--cloud` cluster id | Notes |
|---|---|---|---|
| `MACHINE` | **Lightning Cloud** (bare metal) | `lightning-baremetal` | Default cloud. Never use `LIGHTNING` here. |
| `AWS` | AWS | `lightning-public-prod` | Widest SKU range; capacity blocks. |
| `GCP` | GCP | `gcp-lightning-public-prod` | TPUs; some GPUs `dwsOnly`. |
| `LAMBDA_LABS` | Lambda Labs | `lightning-lambda-prod` | |
| `NEBIUS` | Nebius | `lightning-nebius-prod` | |
| `VOLTAGE_PARK` | Voltage Park | `lightning-voltagepark-prod` | |
| `VULTR` | Vultr | — | Niche SKUs (A16/A40/A100/L40S). |

Quote Lightning Cloud first, then compare others live; recommend another cloud only when it wins on price **and** is in capacity for the teamspace. Pass `--cloud <cluster-id>` at launch or the teamspace default may bill a different rate.

### Launching from a quote & shell helpers

| `--machine` | Hardware | | `--machine` | Hardware |
|---|---|---|---|---|
| `CPU_SMALL`/`CPU`/`CPU_X_8`/`CPU_X_16` | `cpu-2`/`4`/`8`/`16` | | `A100` … `A100_X_8` | A100 × N (40 or 80 GB) |
| `DATA_PREP` / `_MAX` / `_ULTRA` | big-disk data prep | | `H100` … `H100_X_8` | H100 × N (80 GB) |
| `T4` / `L4` / `L40S` (`_X_N`) | T4 / L4 / L40S × N | | `H200` / `B200` (`_X_N`) | H200 (141 GB) / B200 (180 GB) × N |
| `RTXP_6000` (`_X_N`) | RTX PRO 6000 × N (96 GB) | | `A100_40GB*` / `A100_80GB*` | SDK-only (hidden from CLI `--machine`) |

Shell helper functions (`litprice`, `litcompare`, `litquote`) live in [references/price-recipes.md](references/price-recipes.md):

```bash
litprice MACHINE                 # everything on Lightning Cloud
litcompare H200 8                # every cloud's 8×H200, cheapest first
litquote 36 32 336 20480 14      # 32 nodes × $36/hr × 2 weeks + 20 TB Drive
```

## Cost formulas

Durations: 1 day = 24 h · 1 week = 168 h · 1 month = 730 h · 1 year = 8760 h.

```
compute_usd  = cost_per_hour × instances × hours          # billed per second
spot_usd     = spotPrice     × instances × hours          # only if spotPrice > 0
storage_usd  = max(0, drive_gb − 10) × $0.10 × months     # first 10 GB free, billed daily
total_usd    = compute_usd + storage_usd
usd_per_1M_tokens = (cost_per_hour × replicas) / (tokens_per_sec × 3600 / 1e6)
```

- **Multi-node:** per-node `cost` × `num_machines`.
- **Allocation window:** billing runs `startedAt` → `stoppedAt`, including Docker image pulls (`Pending`) and teardown. Quote startup overhead explicitly on short jobs.
- **Storage:** billable folders (`isBillableFolder: true` under `/v1/projects/<pid>/data-connections`, created by `Teamspace.new_folder()`) bill like Drive; connected external buckets bill in their own cloud.
- **Free tier:** one free 4-CPU Studio per account. Always state rate, instances, hours, spot vs on-demand, storage, and date fetched.

## Sizing hardware for a model (do this before pricing)

| Family | VRAM/GPU | Family | VRAM/GPU |
|---|---|---|---|
| T4 | 16 GB | H100 | 80 GB (~85.5 decimal GB) |
| L4 | 24 GB | H200 | 141 GB (~150.8 decimal GB) |
| A100 | 40 or 80 GB | B200 | 180 GB |
| L40S / A40 | 48 GB | RTXP (RTX PRO 6000) | 96 GB |

**Inference memory:**
```
weights_gb  ≈ params_B × bytes_per_param        # BF16 = 2, FP8 = 1, INT4 = 0.5
kv_cache_gb ≈ 2 × layers × kv_heads × head_dim × bytes × ctx_len × concurrency / 1e9
vram_needed ≈ weights_gb × 1.15 + kv_cache_gb
```

**Training memory** (before activations — activations scale with `batch × seq_len × vocab` and can dominate small models):

| Method | Base weights | Trainable state (grads + AdamW) | 70B before activations |
|---|---|---|---|
| Full fine-tune (mixed precision) | BF16 (2 B/param) | ~14–16 B/param (grads, FP32 master, 2× FP32 moments) | ~1.1–1.3 TB (multi-node FSDP) |
| LoRA | Frozen BF16 (2 B/param) | Adapters only (<1% params) | ~140 GB (2×H100 or 1×H200/B200) |
| QLoRA | Frozen 4-bit (~0.5 B/param) | Adapters only | ~35–40 GB (1×80 GB GPU) |

**Training time:**
```
flops      = 6 × params × tokens                       # dense transformer fwd + bwd
gpu_hours  = flops / (peak_flops × mfu × 3600)         # H100/H200: 989 TF BF16; B200: 2250 TF; A100: 312 TF
wall_hours = gpu_hours / (num_gpus × scaling_efficiency)
```
Use MFU `0.35–0.5` (`0.4` default) and scaling efficiency `~0.9` at 8–16 nodes, `~0.8` at 32+. Give a range and list assumptions.

## Raw API fallback & gotchas

```bash
# Realized cost of a finished job (ground truth once settled)
lightning job inspect <job-name> --teamspace <owner>/<teamspace>
```

- **`Machine.<NAME>.cost` is always `None`.** Fetch live prices from the catalog or `ts.list_machines(cloud_account=cluster_id)`.
- **`job.total_cost` is provisional right after exit** (may read `0.0` for ~1 min and climb for 1–3 min). Poll until unchanged across 2–3 reads.
- **Unknown `cloudProvider` values silently echo AWS.** Only use the verified providers in the table above.
- **Never price from `cloudProvider=LIGHTNING` or `DGX`** (placeholder costs of `1` and `2`). Use `MACHINE` → `--cloud lightning-baremetal`.
- **Stored bytes aren't observable via `currentStorageBytes` on `/v1/memberships`** — track uploaded volume yourself.
- **Confirm with the user before launching** anything you priced; this skill only quotes.
