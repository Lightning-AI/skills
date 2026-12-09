"""Unit tests for scripts/lit_env.py."""

from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS_DIR = str(Path(__file__).resolve().parent.parent / "scripts")
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

import lit_env  # noqa: E402


class TestLitEnv(unittest.TestCase):
    """Tests for preflight, machine ranking, and orphan detection."""

    def test_preflight_ok_with_env_key(self) -> None:
        def fake_runner(args, _timeout):
            if args[:2] == ["lightning", "--version"]:
                return 0, "Lightning CLI version 2026.12.2", ""
            if args[:3] == ["lightning", "api", "/v1/memberships"]:
                return (
                    0,
                    json.dumps(
                        {
                            "memberships": [
                                {"name": "ts-a", "projectId": "pid1", "ownerType": "organization", "ownerId": "org1"},
                                {"name": "ts-a", "projectId": "pid1", "ownerType": "user", "ownerId": "u1"},
                            ]
                        }
                    ),
                    "",
                )
            return 1, "", "unexpected"

        env = {"LIGHTNING_API_KEY": "test-secret-api-key", "DEBUG": "0", "LIGHTNING_DEBUG": "0"}
        with (
            mock.patch.dict(os.environ, env, clear=False),
            mock.patch("shutil.which", return_value="/usr/bin/lightning"),
        ):
            res = lit_env.run_preflight(teamspace="org/ts-a", runner=fake_runner)

        self.assertTrue(res["ok"])
        self.assertEqual(res["cli_version"], "2026.12.2")
        self.assertEqual(res["auth_mode"], "env_api_key")
        self.assertEqual(res["memberships_count"], 1)

    def test_preflight_flags_debug_leak(self) -> None:
        def fake_runner(args, _timeout):
            if args[:2] == ["lightning", "--version"]:
                return 0, "Lightning CLI version 2026.12.2", ""
            return 0, "{}", ""

        env = {"LIGHTNING_API_KEY": "test-secret-api-key", "DEBUG": "1"}
        with (
            mock.patch.dict(os.environ, env, clear=False),
            mock.patch("shutil.which", return_value="/usr/bin/lightning"),
        ):
            res = lit_env.run_preflight(teamspace="org/ts-a", runner=fake_runner)

        self.assertFalse(res["ok"])
        self.assertTrue(res["debug_leaked"])

    def test_rank_machines_prefers_own_and_real_waits(self) -> None:
        rows = [
            {
                "cluster_id": "lightning-nebius-prod",
                "family": "H200",
                "gpus": 1,
                "wait_seconds": 30,
                "cost_usd_hr": 3.5,
                "out_of_capacity": False,
            },
            {
                "cluster_id": "lightning-baremetal",
                "family": "H200",
                "gpus": 1,
                "wait_seconds": 300,
                "cost_usd_hr": 4.5,
                "out_of_capacity": False,
            },
            {
                "cluster_id": "lightning-baremetal",
                "family": "H200",
                "gpus": 1,
                "wait_seconds": 43,
                "cost_usd_hr": 4.5,
                "out_of_capacity": False,
            },
            {
                "cluster_id": "lightning-baremetal",
                "family": "H200",
                "gpus": 1,
                "wait_seconds": 10,
                "cost_usd_hr": 4.0,
                "out_of_capacity": True,
            },
        ]
        ranked = lit_env.rank_machines(rows, family="H200", gpus=1)
        self.assertEqual(len(ranked), 3)
        self.assertEqual(ranked[0]["wait_seconds"], 43)
        self.assertEqual(ranked[1]["wait_seconds"], 300)
        self.assertEqual(ranked[2]["cluster_id"], "lightning-nebius-prod")

    def test_check_orphans_detects_running_job_and_studio(self) -> None:
        def fake_runner(args, _timeout):
            if args[:3] == ["lightning", "job", "list"]:
                return (
                    0,
                    json.dumps(
                        [
                            {"name": "done-job", "status": "Completed", "machine": "H200"},
                            {"name": "live-job", "status": "Running", "machine": "H200", "num_machines": 2},
                        ]
                    ),
                    "",
                )
            if args[:2] == ["lightning", "api"] and "/cloudspaces" in args[2]:
                return (
                    0,
                    json.dumps(
                        {
                            "cloudspaces": [
                                {
                                    "name": "idle-st",
                                    "state": "CLOUD_SPACE_STATE_READY",
                                    "clusterId": "lightning-baremetal",
                                },
                                {
                                    "name": "hot-st",
                                    "state": "CLOUD_SPACE_STATE_RUNNING",
                                    "clusterId": "lightning-baremetal",
                                },
                            ]
                        }
                    ),
                    "",
                )
            return 1, "", "err"

        res = lit_env.check_orphans(teamspace="org/ts", project_id="pid1", runner=fake_runner)
        self.assertTrue(res["has_orphans"])
        self.assertEqual(len(res["active_jobs"]), 1)
        self.assertEqual(res["active_jobs"][0]["name"], "live-job")
        self.assertEqual(len(res["active_studios"]), 1)
        self.assertEqual(res["active_studios"][0]["name"], "hot-st")


if __name__ == "__main__":
    unittest.main()
