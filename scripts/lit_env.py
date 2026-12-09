#!/usr/bin/env python3
"""Environment preflight, live machine selection, and orphan-resource checks for Lightning AI.

Standard library only; compatible with Python 3.9+ across macOS, Linux, and Windows.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Sequence
from typing import Any

MIN_CLI_VERSION = (2026, 9, 18)
DEFAULT_CLOUD_URL = "https://platform.lightning.ai"
OWN_ACCOUNTS = frozenset({"lightning-baremetal", "lightning-public-prod"})
PLACEHOLDER_WAITS = frozenset({300, 10800})
PROVIDERS = ("MACHINE", "AWS", "GCP", "LAMBDA_LABS", "NEBIUS", "VOLTAGE_PARK")
PROVIDER_CLUSTER = {
    "MACHINE": "lightning-baremetal",
    "AWS": "lightning-public-prod",
    "GCP": "gcp-lightning-public-prod",
    "LAMBDA_LABS": "lightning-lambda-prod",
    "NEBIUS": "lightning-nebius-prod",
    "VOLTAGE_PARK": "lightning-voltagepark-prod",
}

Runner = Callable[[Sequence[str], int], tuple[int, str, str]]
Fetcher = Callable[[str, int], dict[str, Any]]


def _parse_version(text: str) -> tuple[int, ...] | None:
    match = re.search(r"Lightning CLI version\s+(\d+(?:\.\d+)+)", text)
    if not match:
        return None
    return tuple(int(part) for part in match.group(1).split("."))


def _safe_env() -> dict[str, str]:
    env = dict(os.environ)
    env["DEBUG"] = "0"
    env["LIGHTNING_DEBUG"] = "0"
    return env


def _run_cmd(args: Sequence[str], timeout: int = 30) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            list(args),
            capture_output=True,
            text=True,
            timeout=timeout,
            env=_safe_env(),
            check=False,
        )
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except FileNotFoundError:
        return 127, "", f"command not found: {args[0]}"
    except subprocess.TimeoutExpired:
        return 124, "", f"timed out after {timeout}s"


def _fetch_json(url: str, timeout: int = 20) -> dict[str, Any]:
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "lightning-skills/lit_env"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def run_preflight(teamspace: str | None = None, runner: Runner = _run_cmd) -> dict[str, Any]:
    """Verify safe env flags, Lightning CLI version, auth status, and resolved teamspace."""
    issues: list[str] = []
    debug_leaked = os.environ.get("DEBUG") == "1" or os.environ.get("LIGHTNING_DEBUG") == "1"
    if debug_leaked:
        issues.append("DEBUG=1 or LIGHTNING_DEBUG=1 is set; unset or export DEBUG=0 LIGHTNING_DEBUG=0")

    cli_path = shutil.which("lightning")
    cli_version: str | None = None
    if not cli_path:
        issues.append("lightning CLI not found on PATH; install with `uv pip install -U lightning-sdk`")
    else:
        rc, out, err = runner(["lightning", "--version"], 15)
        parsed = _parse_version(out or err)
        if rc != 0 or parsed is None:
            issues.append(f"unexpected `lightning --version` output: {(out or err)!r}")
        else:
            cli_version = ".".join(str(x) for x in parsed)
            if parsed < MIN_CLI_VERSION:
                min_s = ".".join(str(x) for x in MIN_CLI_VERSION)
                issues.append(f"lightning CLI {cli_version} < {min_s}; upgrade with `uv pip install -U lightning-sdk`")

    auth_mode = "none"
    authenticated = False
    if os.environ.get("LIGHTNING_API_KEY"):
        auth_mode = "env_api_key"
        # Do not certify env_api_key until /v1/memberships succeeds (below).
    elif cli_path:
        rc, out, _ = runner(["lightning", "auth", "status"], 15)
        if rc == 0 and out:
            auth_mode = "cli_session"
            authenticated = True
        else:
            issues.append("not signed in; run `lightning login` or set LIGHTNING_API_KEY")

    resolved_ts = teamspace or os.environ.get("LIGHTNING_TEAMSPACE")
    if not resolved_ts and cli_path:
        rc, out, _ = runner(["lightning", "config", "get", "teamspace"], 15)
        if rc == 0 and out and out.lower() != "none":
            resolved_ts = out.splitlines()[0].strip()

    memberships: list[dict[str, str]] = []
    if cli_path and (authenticated or auth_mode == "env_api_key"):
        rc, out, err = runner(["lightning", "api", "/v1/memberships"], 20)
        if rc == 0 and out:
            authenticated = True
            try:
                data = json.loads(out)
                seen_pids: set[str] = set()
                for m in data.get("memberships", []):
                    pid = str(m.get("projectId") or "")
                    if pid and pid not in seen_pids:
                        seen_pids.add(pid)
                        memberships.append(
                            {
                                "name": str(m.get("name") or ""),
                                "projectId": pid,
                                "ownerType": str(m.get("ownerType") or ""),
                                "ownerId": str(m.get("ownerId") or ""),
                            }
                        )
            except json.JSONDecodeError:
                issues.append("could not parse /v1/memberships response")
        elif auth_mode == "env_api_key":
            authenticated = False
            issues.append(f"LIGHTNING_API_KEY verification failed against /v1/memberships: {err or out}")

    return {
        "ok": len(issues) == 0,
        "debug_leaked": debug_leaked,
        "cli_path": cli_path,
        "cli_version": cli_version,
        "auth_mode": auth_mode,
        "authenticated": authenticated,
        "teamspace": resolved_ts,
        "memberships_count": len(memberships),
        "memberships": memberships,
        "issues": issues,
    }


def rank_machines(
    rows: list[dict[str, Any]],
    family: str | None = None,
    gpus: int | None = None,
    include_out_of_capacity: bool = False,
) -> list[dict[str, Any]]:
    """Filter and rank accelerator rows: Lightning-owned first, real waits, fastest, cheapest."""
    filtered: list[dict[str, Any]] = []
    fam_upper = family.upper() if family else None
    for row in rows:
        if not include_out_of_capacity and row.get("out_of_capacity"):
            continue
        if fam_upper and str(row.get("family", "")).upper() != fam_upper:
            continue
        if gpus is not None and int(row.get("gpus") or 0) != gpus:
            continue
        filtered.append(row)

    def _sort_key(r: dict[str, Any]) -> tuple[int, int, float, float]:
        wait = r.get("wait_seconds")
        is_placeholder = wait is None or int(wait) in PLACEHOLDER_WAITS
        return (
            0 if r.get("cluster_id") in OWN_ACCOUNTS else 1,
            1 if is_placeholder else 0,
            float(wait) if wait is not None else 1e9,
            float(r.get("cost_usd_hr") or 1e9),
        )

    return sorted(filtered, key=_sort_key)


def pick_machine(
    family: str,
    gpus: int | None = None,
    providers: Sequence[str] = PROVIDERS,
    cloud_url: str = DEFAULT_CLOUD_URL,
    fetcher: Fetcher = _fetch_json,
) -> dict[str, Any]:
    """Query public accelerator catalogs and return ranked candidate machines."""
    base = cloud_url.rstrip("/")
    all_rows: list[dict[str, Any]] = []
    errors: list[str] = []
    for provider in providers:
        url = f"{base}/v1/core/accelerators?{urllib.parse.urlencode({'cloudProvider': provider})}"
        try:
            payload = fetcher(url, 20)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
            errors.append(f"{provider}: {exc}")
            continue
        for item in payload.get("accelerator", []):
            res = item.get("resources") or {}
            cluster_id = str(item.get("clusterId") or PROVIDER_CLUSTER.get(provider, ""))
            raw_wait = item.get("availableInSeconds")
            wait_seconds = int(raw_wait) if raw_wait is not None and str(raw_wait).isdigit() else None
            all_rows.append(
                {
                    "provider": provider,
                    "cluster_id": cluster_id,
                    "slug": str(item.get("slugMultiCloud") or item.get("slug") or item.get("instanceId") or ""),
                    "family": str(item.get("family") or ""),
                    "gpu_type": str(res.get("gpuType") or ""),
                    "gpus": int(res.get("gpu") or 0),
                    "cost_usd_hr": float(item.get("cost") or 0.0),
                    "spot_usd_hr": float(item.get("spotPrice") or 0.0),
                    "wait_seconds": wait_seconds,
                    "out_of_capacity": bool(item.get("outOfCapacity")),
                    "dws_only": bool(item.get("dwsOnly")),
                }
            )
    ranked = rank_machines(all_rows, family=family, gpus=gpus)
    return {"family": family, "gpus": gpus, "candidates": ranked[:15], "errors": errors}


def check_orphans(teamspace: str, project_id: str | None = None, runner: Runner = _run_cmd) -> dict[str, Any]:
    """List non-terminal Jobs and active Studios in a teamspace to prevent idle GPU spend."""
    active_jobs: list[dict[str, Any]] = []
    active_studios: list[dict[str, Any]] = []
    errors: list[str] = []

    rc, out, err = runner(["lightning", "job", "list", "--teamspace", teamspace, "--json"], 30)
    if rc == 0 and out:
        try:
            jobs = json.loads(out)
            if isinstance(jobs, list):
                for j in jobs:
                    status = str(j.get("status") or "")
                    if status.lower() in {"pending", "running", "stopping", "creating"}:
                        active_jobs.append(
                            {
                                "name": j.get("name"),
                                "status": status,
                                "machine": j.get("machine"),
                                "num_machines": j.get("num_machines", 1),
                            }
                        )
        except json.JSONDecodeError as exc:
            errors.append(f"job list parse error: {exc}")
    else:
        errors.append(f"job list failed: {err or out}")

    pid = project_id
    if not pid:
        parts = teamspace.split("/", 1)
        ts_owner = parts[0].lower() if len(parts) == 2 else None
        ts_name = parts[-1]
        rc_m, out_m, _ = runner(["lightning", "api", "/v1/memberships"], 20)
        if rc_m == 0 and out_m:
            try:
                candidates = [m for m in json.loads(out_m).get("memberships", []) if m.get("name") == ts_name]
                if ts_owner:
                    exact = [
                        m
                        for m in candidates
                        if str(m.get("ownerName") or m.get("orgName") or m.get("ownerId") or "").lower() == ts_owner
                    ]
                    if exact:
                        candidates = exact
                if candidates:
                    pid = str(candidates[0].get("projectId") or "")
            except json.JSONDecodeError:
                pass

    if pid:
        rc_s, out_s, err_s = runner(["lightning", "api", f"/v1/projects/{pid}/cloudspaces"], 20)
        if rc_s == 0 and out_s:
            try:
                for cs in json.loads(out_s).get("cloudspaces", []):
                    state = str(cs.get("state") or "")
                    if "RUNNING" in state or "PENDING" in state:
                        active_studios.append(
                            {
                                "name": cs.get("name"),
                                "state": state,
                                "cluster_id": cs.get("clusterId"),
                            }
                        )
            except json.JSONDecodeError as exc:
                errors.append(f"cloudspaces parse error: {exc}")
        else:
            errors.append(f"cloudspaces failed: {err_s or out_s}")

    return {
        "teamspace": teamspace,
        "project_id": pid,
        "active_jobs": active_jobs,
        "active_studios": active_studios,
        "has_orphans": bool(active_jobs or active_studios),
        "errors": errors,
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Lightning AI preflight, machine picker, and orphan detector.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_pre = sub.add_parser("preflight", help="Check env flags, CLI version, auth, and teamspace.")
    p_pre.add_argument("--teamspace", help="Explicit owner/teamspace override.")

    p_pick = sub.add_parser("pick-machine", help="Rank live GPUs across clouds by ownership, wait, and cost.")
    p_pick.add_argument("--family", required=True, help="GPU family (e.g. H200, H100, L40S, B200).")
    p_pick.add_argument("--gpus", type=int, default=None, help="Exact GPU count (e.g. 1, 4, 8).")
    p_pick.add_argument("--providers", nargs="+", default=list(PROVIDERS), help="Cloud providers to query.")
    p_pick.add_argument(
        "--cloud-url",
        default=os.environ.get("LIGHTNING_CLOUD_URL", DEFAULT_CLOUD_URL),
        help="Control-plane base URL.",
    )

    p_orph = sub.add_parser("check-orphans", help="List running Jobs and Studios in a teamspace.")
    p_orph.add_argument("--teamspace", required=True, help="Target owner/teamspace.")
    p_orph.add_argument("--project-id", default=None, help="Optional project ID to skip membership lookup.")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point; emits JSON to stdout."""
    args = _build_parser().parse_args(argv)
    if args.cmd == "preflight":
        result = run_preflight(teamspace=args.teamspace)
        print(json.dumps(result, indent=2))
        return 0 if result["ok"] else 1
    if args.cmd == "pick-machine":
        result = pick_machine(
            family=args.family,
            gpus=args.gpus,
            providers=args.providers,
            cloud_url=args.cloud_url,
        )
        print(json.dumps(result, indent=2))
        return 0 if result["candidates"] else 1
    if args.cmd == "check-orphans":
        result = check_orphans(teamspace=args.teamspace, project_id=args.project_id)
        print(json.dumps(result, indent=2))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
