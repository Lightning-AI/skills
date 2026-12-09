# LitData Pipeline API, O(L) Elastic Logical Lanes & Zero-Copy IPC

Install LitData (plus optional `iceoryx2` for zero-copy process IPC on GIL-enabled Python):

```bash
uv pip install -U litdata
# Optional lock-free zero-copy shared-memory IPC on Python 3.13:
uv pip install iceoryx2 msgpack
```

## 1. Native threaded `StreamingDataLoader` & zero-copy IPC

- **`backend="process" | "thread" | "auto"`:** `"auto"` selects `"thread"` automatically when `sys._is_gil_enabled() is False` (free-threaded Python 3.13t / 3.14t). Thread workers share chunk mmaps, eliminate pickling/IPC copies, use `_fast_litdata_collate`, and support `ParquetLoader` without `multiprocessing_context="spawn"`.
- **`shm_coalesce=True` (default for process workers):** coalesces multi-leaf PyTree/VLM byte and tensor payloads `>= 64 KiB` into a single `/dev/shm/ldshm_*` segment per batch with `atexit`/`SIGTERM` cleanup.
- **`ipc_backend="iceoryx2"`:** lock-free 64-byte-aligned shared-memory IPC (`Iceoryx2StreamingDataLoader`, `Iceoryx2QueueChannel`, `Iceoryx2RolloutChannel`) for multi-GiB/s process throughput on GIL-enabled Python 3.13.
- **Non-mmap byte-range reads (`PyTreeLoader`):** uses `os.pread` on exact item byte ranges (eliminating 80–82× read amplification on FUSE/network mounts) with cached per-chunk offset tables and native `list[bytes]` support in `BinaryWriter` for multi-image VLM rows.

## 2. O(L) Elastic Logical Lanes (`litdata.streaming.elastic`)

`LogicalLanePlan`, `LaneCursor`, `ElasticLaneScheduler`, and `recommended_num_lanes` decouple data determinism from `(world_size, num_workers)`:

- Partitions chunks — and sub-chunk item segments when `num_chunks < num_lanes` — across `L` fixed logical lanes via stateless Feistel permutations (`feistel_permute`).
- Checkpoint size is **`O(L)`** (`~4–42 KB` JSON regardless of corpus size).
- `Pipeline.merge_state_dicts(rank_states)` and `merge_elastic_state_dicts(...)` merge rank checkpoints cleanly across arbitrary scale-up / scale-down resizes (verified `8 → 16 → 32 → 24` ranks across 4 physical hosts with `11,600 / 11,600` unique samples, `0` overlaps, `0` skips, `0.94–2.38 ms` merge latency).

## 3. Upgraded `CombinedStreamingDataset`

- Opt-in elastic lane mode: `num_lanes=L`, `rng_mode="counter"` (SplitMix64 `O(1)` seek).
- Token-aware weights (`weight_mode="tokens"`, `estimate_tokens_per_byte`).
- Scheduled weights and live in-place weight updates (`set_weights(...)`, `WeightSchedule` variants) propagate across active thread workers without loader teardown (`~1.81 ms` across 8 workers); inspect `inspect.signature` on the installed `litdata` release for exact argument names.
- Per-source `exhaustion_policy` (`"stop"`, `"repeat"`, `"reshuffle_on_repeat"`, `"redistribute"`, plus `max_repeats`).

## 4. Composable Pretraining & RL `litdata.pipeline.Pipeline`

```python
from litdata.pipeline import DynamicMixtureController, Pipeline, ReplayBuffer

# Pretraining: mix -> Rust BPE tokenize -> FlashAttention pack -> batch
pretrain_pipe = (
    Pipeline.from_mixture(
        {"web": "s3://bucket/web", "code": "s3://bucket/code"},
        weights={"web": 0.7, "code": 0.3},
        weight_mode="tokens",
        num_lanes=96,
        rng_mode="counter",
        exhaustion_policy={"code": "reshuffle_on_repeat"},
    )
    .tokenize(tokenizer, flat=True)  # auto-dispatches fastokens / tuetoken / tiktoken / HF tokenizers
    .pack(seq_len=4096, mode="best_fit", flat=True)  # cu_seqlens, position_ids, attention_mask
    .batch(batch_size=8)
    .with_runtime(runner="thread", num_workers=8)  # or "inline" | "process"
)
print(pretrain_pipe.explain())

# Live curriculum annealing without restarting workers
pretrain_pipe.set_weights({"web": 0.4, "code": 0.6})

# Elastic resize checkpoint merge
merged = Pipeline.merge_state_dicts(per_rank_state_dicts)

# RL: prompt curriculum + GRPO group_repeat + async queue + replay buffer
ctrl = DynamicMixtureController({"easy": 0.2, "hard": 0.8})
rl_prompts = Pipeline.from_mixture(sources, weights=ctrl.weights, num_lanes=64).dynamic_mixture(ctrl).group_repeat(8)
rl_batches = Pipeline.from_queue(rollout_queue, backpressure="drop_oldest").mix_replay(ReplayBuffer(4096), ratio=0.15).batch(8)
```

## 5. Reference Benchmarks (8× H200 & 4-node Cloudflare R2)

- **8× H200 / 192 vCPU (`DOP=16`, warm cache):**
  - `text_4096` (`bs=64`): `108.2k` baseline → `170.2k` (Py3.13 SHM) → `693–743k` (`iceoryx2`, `2.84–3.04 GTok/s`) → **`1,375.3k` (`5.63 GTok/s`, `21.5 GiB/s`, `32.1 ms` TTFB)** on Py3.14t `backend="thread"`.
  - `vlm_mammoth` (~222 KiB, `bs=16`): `5.7k` baseline → `20.0k` (Py3.13 thread) → `37.2–57.5k` (`iceoryx2`) → **`226.5k` (`47.9 GiB/s`, `50×` baseline)** on Py3.14t `backend="thread"`.
  - `rl_prompts` (3-source mix, `bs=32`): `26.7k` baseline → `75.1k` (Py3.13 SHM) → **`314.1k` (`6.45 GiB/s`)** on Py3.14t `backend="thread"`.
- **4-node multi-host Cloudflare R2 (`32` ranks, Py3.14t `backend="thread"`):** `text_4096` **`2.02 GiB/s` (`542.5 MTok/s`)**, `vlm_mammoth` **`2.70 GiB/s`**.
- **Online `Pipeline` (`raw_text → tokenize(fastokens/tuetoken) → pack(4096, flat=True) → batch(8)`):** `20–22 MTok/s` (`48 ms` TTFB) single-worker on Py3.13.
