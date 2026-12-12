from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path

from jobfinder.ai.providers.isolated_cursor.diagnostic_runner import DockerProviderRunner


SYNTHETIC_SECRET = "R0C2_SYNTHETIC_CURSOR_SECRET_" + "DO_NOT_LEAK_7d8b5a1b"


class R0C2IsolatedCursorSecurityTests(unittest.TestCase):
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
        cls.wheelhouse = Path(__file__).resolve().parents[2] / "data" / "r0c2-wheelhouse"
        if not (cls.wheelhouse / "requirements.lock").is_file():
            raise unittest.SkipTest("R0-C.2 wheelhouse has not been generated")
        build = cls.runner.build_image_from_wheelhouse(cls.wheelhouse)
        if build.returncode != 0:
            raise AssertionError(f"Docker image build failed:\nSTDOUT:\n{build.stdout}\nSTDERR:\n{build.stderr}")

    def test_wheelhouse_build_imports_cursor_sdk_and_keeps_network_disabled(self) -> None:
        request = self.runner.make_request("offline.inspect_runtime", request_id="r0c2-runtime")

        result = self.runner.run_request(request)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.response_errors, [])
        self.assertTrue(result.cleanup_verified)
        self.assertIsNotNone(result.response)
        assert result.response is not None
        runtime = result.response["result"]
        self.assertTrue(runtime["cursor_sdk"]["import_ok"], runtime["cursor_sdk"])
        self.assertEqual(runtime["cursor_sdk"]["version"], "1.6.0")
        self.assertFalse(runtime["network_probe"]["outbound_tcp_ok"])
        self.assertFalse(runtime["network_probe"]["dns_lookup_ok"])

    def test_stdin_credential_envelope_redacts_synthetic_secret(self) -> None:
        request = self.runner.make_request("offline.inspect_credential_delivery", request_id="r0c2-credential")

        result = self.runner.run_request_with_credentials(request, {"cursor_api_key": SYNTHETIC_SECRET})

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.response_errors, [])
        self.assertTrue(result.cleanup_verified)
        self.assertIsNotNone(result.response)
        assert result.response is not None
        self.assertEqual(result.response["status"], "ok")
        self.assertTrue(result.response["result"]["credential_present"])
        self.assertEqual(result.response["result"]["credential_names"], ["cursor_api_key"])
        self.assertNotIn(SYNTHETIC_SECRET, result.stdout)
        self.assertNotIn(SYNTHETIC_SECRET, result.stderr)
        self.assertNotIn(SYNTHETIC_SECRET, json.dumps(result.response, sort_keys=True))

    def test_live_connectivity_operation_requires_stdin_credential(self) -> None:
        request = self.runner.make_request("live.cursor_connectivity_check", request_id="r0c3b-missing-credential")

        result = self.runner.run_request(request)

        self.assertEqual(result.returncode, 4, result.stderr)
        self.assertEqual(result.response_errors, [])
        self.assertTrue(result.cleanup_verified)
        self.assertIsNotNone(result.response)
        assert result.response is not None
        self.assertEqual(result.response["status"], "error")
        self.assertEqual(result.response["result"]["phase"], "credential_validation")
        self.assertEqual(result.response["result"]["error"]["type"], "MissingCredential")

    def test_timeout_report_redacts_synthetic_secret(self) -> None:
        runner = DockerProviderRunner(timeout_seconds=1)
        request = runner.make_request("offline.sleep", {"seconds": 30}, request_id="r0c2-timeout")

        result = runner.run_request_with_credentials(request, {"cursor_api_key": SYNTHETIC_SECRET})

        self.assertTrue(result.timed_out)
        self.assertEqual(result.cleanup_returncode, 0)
        self.assertTrue(result.cleanup_verified)
        self.assertNotIn(SYNTHETIC_SECRET, result.stdout)
        self.assertNotIn(SYNTHETIC_SECRET, result.stderr)
        self.assertNotIn(SYNTHETIC_SECRET, json.dumps(result.response_errors))

    def test_synthetic_secret_is_absent_from_docker_image_history(self) -> None:
        history = subprocess.run(
            ["docker", "history", "--no-trunc", self.runner.image_tag],
            text=True,
            capture_output=True,
            timeout=30,
            shell=False,
        )

        self.assertEqual(history.returncode, 0, history.stderr)
        self.assertNotIn(SYNTHETIC_SECRET, history.stdout)

    def test_stdin_credential_is_not_in_container_configuration(self) -> None:
        inspect, returncode = self.runner.inspect_created_container()

        self.assertEqual(returncode, 0, inspect)
        self.assertNotIn(SYNTHETIC_SECRET, json.dumps(inspect, sort_keys=True))
        env = inspect["Config"].get("Env") or []
        self.assertFalse(any(item.startswith("CURSOR_API_KEY=") for item in env))

    def test_environment_variable_injection_would_expose_secret_in_docker_inspect(self) -> None:
        container_name = "jobfinder-r0c2-env-exposure"
        args = self.runner.docker_create_args(container_name)
        image_index = args.index(self.runner.image_tag)
        args[image_index:image_index] = ["--env", f"CURSOR_API_KEY={SYNTHETIC_SECRET}"]
        create = subprocess.run(args, text=True, capture_output=True, timeout=30, shell=False)
        try:
            self.assertEqual(create.returncode, 0, create.stderr)
            inspect = subprocess.run(
                ["docker", "inspect", container_name],
                text=True,
                capture_output=True,
                timeout=30,
                shell=False,
            )
            self.assertEqual(inspect.returncode, 0, inspect.stderr)
            self.assertIn(SYNTHETIC_SECRET, inspect.stdout)
        finally:
            self.runner.remove_container(container_name)

    def test_seccomp_filter_mode_is_observed_but_policy_is_not_identified(self) -> None:
        request = self.runner.make_request("offline.inspect_runtime", request_id="r0c2-seccomp")

        result = self.runner.run_request(request)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIsNotNone(result.response)
        assert result.response is not None
        proc_status = result.response["result"]["proc_status"]
        self.assertEqual(proc_status["Seccomp"], "2")
        self.assertIsNotNone(proc_status["Seccomp_filters"])
