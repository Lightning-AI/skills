# Lightning Jobs: error recovery table

Deterministic symptom-to-action map for job launches, Studio handoffs, and multi-node failures.

| Symptom | Cause | Fix |
|---|---|---|
| `403 Forbidden` on `studio.upload_file()` / `upload_folder()` | Proxy filesystem upload endpoint blocked under production lockdown | Use `lightning cp <local> lit://<owner>/<teamspace>/studios/<studio>/<path>` followed by an md5 check inside the Studio |
| `403 Forbidden` on `ts.studios` / `lightning studio list` | Endpoint calls `/v1/auth/whoami` which is restricted on some prod accounts | Use `lightning api "/v1/projects/$PID/cloudspaces"` or pass the Studio name directly |
| `set: Illegal option -o pipefail` or `[[`: not found | Image (Docker) job commands run under POSIX `sh`, not `bash` | Chain commands with `&&` or invoke `bash -c '...'` explicitly (Studio jobs already run `bash`) |
| `failed to symlink file from /system/conda/miniconda3/uv/cache/...` | Studio's `UV_LIGHTNING_VIRTUALENV_ROOT` points at a missing directory | Prefix with `env -u UV_LIGHTNING_VIRTUALENV_ROOT uv run ...` |
| `accelerator ... not found for this AWS cluster` or Studio boots on CPU | Default cloud doesn't sell that GPU/count | Pick `cluster_id` from `scripts/lit_env.py pick-machine` and pass `--cloud <cluster_id>` / `cloud=<cluster_id>` |
| `clusterID Lightning Cloud is invalid` | Display name passed instead of `cluster_id` | Pass `lightning-baremetal`, `lightning-public-prod`, etc. from `ts.cloud_account_objs` |
| `ValueError: Studio teamspace does not match provided teamspace` | Both `studio=<Studio>` and `teamspace=` passed to `Job.run` | Omit `teamspace=` when passing a `Studio` object |
| `OSError: [Errno 30] Read-only file system` writing to `/teamspace/jobs/<name>/` | Output directory is read-only | Write job outputs under `$LIGHTNING_ARTIFACTS_DIR` (Studio home) |
| `job.total_cost` is `0.0` or keeps climbing right after completion | Billing rollups settle asynchronously over 1–3 minutes | Poll until unchanged across 2–3 reads; treat `0.0` right after exit as provisional |
| Job stays `Running` past `max_runtime` | `max_runtime` is a GCP DWS reservation length, not a wall-clock timeout | Enforce Linux `timeout <secs>` inside `--command` and `job.wait(timeout=..., stop_on_timeout=True)` outside |
| `Are you sure you want to delete? [y/N]: Aborted.` | `lightning job delete` / `studio delete` called non-interactively without `-y` | Pass `-y` / `--yes` after user confirmation |
| Stale checkpoints or missing shards across nodes on FUSE mount | `rclone` FUSE caches writes (~30s) and directory listings (10s–8766h) | Write checkpoints directly via `obstore`/`boto3` (with explicit endpoint/region to bypass Studio `AWS_CONFIG_FILE`) or kernel VAST/Lustre/EFS |
| `CUDA out of memory` on relaunch of a Studio | Prior Python process still holds VRAM | Check `nvidia-smi --query-compute-apps=pid,used_memory --format=csv,noheader` and kill stray PIDs before launching |
| `job.logs[-2000:]` raises `TypeError` | `job.logs` returns a `_Logs` object, not `str` | Use `str(job.logs)` or `lightning job logs <name> --tail 100` |
| `NameResolutionError` inside agent sandbox | SDK/CLI bypasses the sandbox proxy | Run network calls (`progress.py watch`, `lightning job`) outside the sandbox |
