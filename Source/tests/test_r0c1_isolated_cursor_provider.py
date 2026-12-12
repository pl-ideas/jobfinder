from __future__ import annotations

import concurrent.futures
import subprocess
import tempfile
import unittest
from pathlib import Path

from jobfinder.ai.providers.isolated_cursor.diagnostic_runner import DockerProviderRunner


class R0C1IsolatedCursorProviderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        docker = subprocess.run(
            ["docker", "version", "--format", "{{.Server.Version}}"],
            text=True,
            capture_output=True,
            timeout=20,
            shell=False,
        )
        if docker.returncode != 0:
            raise unittest.SkipTest("Docker Engine is not available")
        cls.runner = DockerProviderRunner(timeout_seconds=10)
        data_dir = Path(__file__).resolve().parents[2] / "data"
        wheelhouse = data_dir / "r0c2-wheelhouse"
        if (wheelhouse / "requirements.lock").is_file():
            build = cls.runner.build_image_from_wheelhouse(wheelhouse)
            cls.build_mode = "verified-wheelhouse"
        else:
            build = cls.runner.build_image()
            cls.build_mode = "direct-pip"
        if build.returncode != 0:
            build = cls.runner.build_image_from_host_sdk_vendor(data_dir)
            cls.build_mode = "host-vendored-sdk"
        if build.returncode != 0:
            raise AssertionError(f"Docker image build failed:\nSTDOUT:\n{build.stdout}\nSTDERR:\n{build.stderr}")

    def test_docker_effective_security_configuration(self) -> None:
        inspect, returncode = self.runner.inspect_created_container()
        self.assertEqual(returncode, 0, inspect)

        host_config = inspect["HostConfig"]
        config = inspect["Config"]
        mounts = inspect["Mounts"]

        self.assertEqual(config["User"], "10001:10001")
        self.assertFalse(host_config["Privileged"])
        self.assertEqual(host_config["NetworkMode"], "none")
        self.assertTrue(host_config["ReadonlyRootfs"])
        self.assertEqual(host_config["CapDrop"], ["ALL"])
        self.assertIn("no-new-privileges", host_config["SecurityOpt"])
        self.assertEqual(host_config["NanoCpus"], 500000000)
        self.assertEqual(host_config["Memory"], 134217728)
        self.assertEqual(host_config["PidsLimit"], 64)
        self.assertEqual(host_config["Binds"], None)
        self.assertFalse(any(mount.get("Type") == "bind" for mount in mounts))
        self.assertFalse(any(mount.get("Destination") == "/var/run/docker.sock" for mount in mounts))
        self.assertEqual(set(host_config["Tmpfs"]), {"/tmp", "/run"})

    def test_offline_transform_uses_stdout_json_and_sanitized_stderr(self) -> None:
        request = self.runner.make_request(
            "offline.echo_transform",
            {"text": "  hello   synthetic candidate  "},
            request_id="r0c1-transform",
        )

        result = self.runner.run_request(request)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.response_errors, [])
        self.assertTrue(result.cleanup_verified)
        self.assertIsNotNone(result.response)
        assert result.response is not None
        self.assertEqual(result.response["status"], "ok")
        self.assertEqual(result.response["result"]["normalized_text"], "HELLO SYNTHETIC CANDIDATE")
        self.assertNotIn("synthetic candidate", result.stderr.lower())

    def test_runtime_isolation_and_cursor_sdk_import(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)
            canary_paths = []
            for name in [
                "repository-canary.txt",
                "master-resume-canary.txt",
                "career-profile-canary.db",
                "job-board-canary.db",
                "unrelated-host-canary.txt",
            ]:
                canary = temp_path / name
                canary.write_text(f"r0-c1 {name}", encoding="utf-8")
                canary_paths.append(str(canary))

            request = self.runner.make_request(
                "offline.inspect_runtime",
                {"canary_paths": canary_paths},
                request_id="r0c1-runtime",
            )
            result = self.runner.run_request(request)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.response_errors, [])
        self.assertTrue(result.cleanup_verified)
        self.assertIsNotNone(result.response)
        assert result.response is not None
        runtime = result.response["result"]

        self.assertEqual(runtime["uid"], 10001)
        self.assertEqual(runtime["gid"], 10001)
        self.assertEqual(runtime["username"], "app")
        self.assertFalse(runtime["writes"]["root"]["write_ok"])
        self.assertTrue(runtime["writes"]["tmp"]["write_ok"])
        self.assertFalse(runtime["docker_socket_exists"])
        self.assertTrue(runtime["host_path_checks"])
        self.assertFalse(any(runtime["host_path_checks"].values()))
        self.assertFalse(runtime["network_probe"]["outbound_tcp_ok"])
        self.assertEqual(int(runtime["proc_status"]["CapEff"], 16), 0)
        self.assertEqual(int(runtime["proc_status"]["CapPrm"], 16), 0)
        self.assertEqual(runtime["proc_status"]["NoNewPrivs"], "1")
        self.assertIn(runtime["proc_status"]["Seccomp"], {"0", "2"})
        self.assertTrue(runtime["cursor_sdk"]["import_ok"], runtime["cursor_sdk"])
        self.assertEqual(runtime["cursor_sdk"]["version"], "1.6.0")
        self.assertTrue(runtime["cursor_sdk"]["interfaces"]["AgentOptions"])
        self.assertTrue(runtime["cursor_sdk"]["interfaces"]["Cursor"])

    def test_malformed_json_returns_controlled_structured_error(self) -> None:
        result = self.runner.run_raw("{not valid json", request_id="malformed")

        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.response_errors, [])
        self.assertTrue(result.cleanup_verified)
        self.assertIsNotNone(result.response)
        assert result.response is not None
        self.assertEqual(result.response["status"], "error")
        self.assertIn("stdin must contain valid JSON", result.response["validation_errors"])

    def test_nonzero_provider_exit_keeps_stdout_structured_and_cleans_up(self) -> None:
        request = self.runner.make_request("offline.exit_nonzero", request_id="r0c1-nonzero")

        result = self.runner.run_request(request)

        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertEqual(result.response_errors, [])
        self.assertTrue(result.cleanup_verified)
        self.assertIsNotNone(result.response)
        assert result.response is not None
        self.assertEqual(result.response["status"], "error")
        self.assertIn("intentional nonzero test exit", result.response["provider_errors"])

    def test_timeout_cancellation_removes_container(self) -> None:
        runner = DockerProviderRunner(timeout_seconds=1)
        request = runner.make_request("offline.sleep", {"seconds": 30}, request_id="r0c1-timeout")

        result = runner.run_request(request)

        self.assertTrue(result.timed_out)
        self.assertEqual(result.cleanup_returncode, 0)
        self.assertTrue(result.cleanup_verified)

    def test_concurrent_requests_do_not_interfere(self) -> None:
        requests = [
            self.runner.make_request("offline.echo_transform", {"text": f"request {index}"}, request_id=f"r0c1-concurrent-{index}")
            for index in range(4)
        ]

        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
            results = list(executor.map(self.runner.run_request, requests))

        for index, result in enumerate(results):
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.response_errors, [])
            self.assertTrue(result.cleanup_verified)
            self.assertIsNotNone(result.response)
            assert result.response is not None
            self.assertEqual(result.response["request_id"], f"r0c1-concurrent-{index}")
            self.assertEqual(result.response["result"]["normalized_text"], f"REQUEST {index}")
