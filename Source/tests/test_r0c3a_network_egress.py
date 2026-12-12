from __future__ import annotations

import concurrent.futures
import json
import subprocess
import time
import unittest
import uuid
from pathlib import Path

from jobfinder.ai.providers.isolated_cursor.diagnostic_runner import (
    ContainerSecurityConfig,
    DockerProviderRunner,
)


SERVICE_SCRIPT = r"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os

marker = os.environ["R0C3A_MARKER"].encode("utf-8")

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "http://denied-service:8082/")
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(marker)
    def log_message(self, format, *args):
        pass

ThreadingHTTPServer(("0.0.0.0", int(os.environ["R0C3A_PORT"])), Handler).serve_forever()
"""


class R0C3ANetworkEgressTests(unittest.TestCase):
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

    def setUp(self) -> None:
        suffix = uuid.uuid4().hex[:12]
        self.internal_network = f"jobfinder-r0c3a-internal-{suffix}"
        self.egress_network = f"jobfinder-r0c3a-egress-{suffix}"
        self.containers = {
            "allowed": f"jobfinder-r0c3a-allowed-{suffix}",
            "denied": f"jobfinder-r0c3a-denied-{suffix}",
            "unrelated": f"jobfinder-r0c3a-unrelated-{suffix}",
            "gateway": f"jobfinder-r0c3a-gateway-{suffix}",
        }
        self._run(["docker", "network", "create", "--internal", self.internal_network])
        self._run(["docker", "network", "create", self.egress_network])
        self._start_service(self.containers["allowed"], "allowed-service", 8081, "R0C3A_ALLOWED_SERVICE")
        self._start_service(self.containers["denied"], "denied-service", 8082, "R0C3A_DENIED_SERVICE")
        self._start_service(self.containers["unrelated"], "unrelated-service", 8083, "R0C3A_UNRELATED_SERVICE")
        self._start_gateway()
        time.sleep(1.0)

    def tearDown(self) -> None:
        for container_name in self.containers.values():
            subprocess.run(["docker", "rm", "--force", container_name], text=True, capture_output=True, timeout=30, shell=False)
        for network_name in (self.internal_network, self.egress_network):
            subprocess.run(["docker", "network", "rm", network_name], text=True, capture_output=True, timeout=30, shell=False)

    def test_gateway_allows_only_allowlisted_destination_and_blocks_direct_bypass(self) -> None:
        result = self._provider_probe()

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.response_errors, [])
        self.assertTrue(result.cleanup_verified)
        assert result.response is not None
        probe = result.response["result"]
        self.assertTrue(probe["proxy_allowed"]["ok"], probe)
        self.assertEqual(probe["proxy_allowed"]["status_code"], 200)
        self.assertTrue(probe["proxy_allowed"]["body_contains_allowed"])
        self.assertFalse(probe["proxy_denied"]["ok"], probe)
        self.assertEqual(probe["proxy_denied"]["status_code"], 403)
        self.assertFalse(probe["direct_allowed_tcp"]["ok"], probe)
        self.assertFalse(probe["direct_denied_tcp"]["ok"], probe)
        self.assertFalse(probe["direct_unrelated_tcp"]["ok"], probe)
        self.assertTrue(probe["dns"]["proxy"]["ok"], probe)
        self.assertFalse(probe["dns"]["allowed_direct"]["ok"], probe)
        self.assertFalse(probe["dns"]["denied_direct"]["ok"], probe)
        self.assertFalse(probe["dns"]["unrelated_direct"]["ok"], probe)
        self.assertFalse(probe["docker_socket_exists"])
        self.assertFalse(probe["docker_tcp_probe"]["ok"], probe)

    def test_gateway_failure_fails_closed(self) -> None:
        self._run(["docker", "rm", "--force", self.containers["gateway"]])

        result = self._provider_probe()

        self.assertEqual(result.returncode, 0, result.stderr)
        assert result.response is not None
        probe = result.response["result"]
        self.assertFalse(probe["proxy_allowed"]["ok"], probe)
        self.assertFalse(probe["proxy_denied"]["ok"], probe)
        self.assertTrue(result.cleanup_verified)

    def test_concurrent_provider_requests_do_not_interfere(self) -> None:
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
            results = list(executor.map(lambda _: self._provider_probe(), range(3)))

        for result in results:
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(result.cleanup_verified)
            assert result.response is not None
            self.assertTrue(result.response["result"]["proxy_allowed"]["ok"], result.response)

    def test_gateway_container_security_configuration(self) -> None:
        inspect = subprocess.run(
            ["docker", "inspect", self.containers["gateway"]],
            text=True,
            capture_output=True,
            timeout=30,
            shell=False,
        )
        self.assertEqual(inspect.returncode, 0, inspect.stderr)
        data = json.loads(inspect.stdout)[0]
        host_config = data["HostConfig"]
        config = data["Config"]

        self.assertEqual(config["User"], "10001:10001")
        self.assertFalse(host_config["Privileged"])
        self.assertTrue(host_config["ReadonlyRootfs"])
        self.assertEqual(host_config["CapDrop"], ["ALL"])
        self.assertIn("no-new-privileges", host_config["SecurityOpt"])
        self.assertEqual(host_config["Binds"], None)
        self.assertFalse(any(mount.get("Type") == "bind" for mount in data["Mounts"]))

    def test_bridge_runtime_probe_receives_proxy_configuration(self) -> None:
        security = ContainerSecurityConfig(
            network=self.internal_network,
            cpus="1.0",
            memory="512m",
            pids_limit=128,
            environment=(
                "HOME=/tmp",
                "PYTHONDONTWRITEBYTECODE=1",
                "PYTHONUNBUFFERED=1",
                f"HTTP_PROXY=http://{self.containers['gateway']}:8080",
                f"HTTPS_PROXY=http://{self.containers['gateway']}:8080",
                f"http_proxy=http://{self.containers['gateway']}:8080",
                f"https_proxy=http://{self.containers['gateway']}:8080",
                "NO_PROXY=127.0.0.1,localhost",
                "no_proxy=127.0.0.1,localhost",
                "CURSOR_SDK_LOG=debug",
            ),
        )
        runner = DockerProviderRunner(timeout_seconds=20, security=security)
        request = runner.make_request(
            "offline.bridge_runtime_probe",
            {"proxy_host": self.containers["gateway"], "proxy_port": 8080},
            request_id=f"r0c3b-bridge-runtime-{uuid.uuid4().hex}",
        )

        result = runner.run_request(request)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.response_errors, [])
        self.assertTrue(result.cleanup_verified)
        assert result.response is not None
        probe = result.response["result"]
        self.assertTrue(probe["proxy_dns"]["ok"], probe)
        self.assertTrue(probe["proxy_tcp"]["ok"], probe)
        self.assertEqual(probe["provider_env"]["HTTP_PROXY"], f"http://{self.containers['gateway']}:8080")
        self.assertEqual(probe["provider_env"]["HTTPS_PROXY"], f"http://{self.containers['gateway']}:8080")
        self.assertEqual(probe["provider_env"]["NO_PROXY"], "127.0.0.1,localhost")
        self.assertTrue(probe["bridge"]["launch_ok"], probe)
        self.assertEqual(probe["bridge"]["endpoint_url_scheme"], "http")
        self.assertIn(probe["bridge"]["endpoint_host"], {"127.0.0.1", "::1", "localhost"})
        self.assertTrue(probe["bridge"]["pid_present"], probe)
        self.assertEqual(probe["bridge"]["env"]["HTTP_PROXY"], f"http://{self.containers['gateway']}:8080")
        self.assertEqual(probe["bridge"]["env"]["HTTPS_PROXY"], f"http://{self.containers['gateway']}:8080")
        self.assertEqual(probe["bridge"]["env"]["http_proxy"], f"http://{self.containers['gateway']}:8080")
        self.assertEqual(probe["bridge"]["env"]["https_proxy"], f"http://{self.containers['gateway']}:8080")
        self.assertEqual(probe["bridge"]["env"]["NO_PROXY"], "127.0.0.1,localhost")
        self.assertTrue(probe["runtime_paths"]["home"]["write_probe"]["write_ok"], probe)
        self.assertTrue(probe["runtime_paths"]["tmp"]["write_probe"]["write_ok"], probe)
        self.assertFalse(probe["runtime_paths"]["root"]["write_probe"]["write_ok"], probe)

    def _provider_probe(self):
        security = ContainerSecurityConfig(network=self.internal_network)
        runner = DockerProviderRunner(timeout_seconds=10, security=security)
        request = runner.make_request(
            "offline.network_egress_probe",
            {
                "proxy_host": self.containers["gateway"],
                "proxy_port": 8080,
                "allowed_url": "http://allowed-service:8081/",
                "denied_url": "http://denied-service:8082/",
                "direct_host": "allowed-service",
                "direct_port": 8081,
                "denied_host": "denied-service",
                "denied_port": 8082,
                "unrelated_host": "unrelated-service",
                "unrelated_port": 8083,
            },
            request_id=f"r0c3a-{uuid.uuid4().hex}",
        )
        return runner.run_request(request)

    def _start_service(self, name: str, alias: str, port: int, marker: str) -> None:
        self._run(
            [
                "docker",
                "run",
                "--detach",
                "--name",
                name,
                "--network",
                self.egress_network,
                "--network-alias",
                alias,
                "--read-only",
                "--tmpfs",
                "/tmp:rw,nosuid,nodev,noexec,size=4m",
                "--user",
                "10001:10001",
                "--cap-drop",
                "ALL",
                "--security-opt",
                "no-new-privileges",
                "--memory",
                "96m",
                "--pids-limit",
                "32",
                "--env",
                f"R0C3A_PORT={port}",
                "--env",
                f"R0C3A_MARKER={marker}",
                "--entrypoint",
                "python",
                self.runner.image_tag,
                "-u",
                "-c",
                SERVICE_SCRIPT,
            ]
        )

    def _start_gateway(self) -> None:
        self._run(
            [
                "docker",
                "run",
                "--detach",
                "--name",
                self.containers["gateway"],
                "--network",
                self.internal_network,
                "--network-alias",
                self.containers["gateway"],
                "--read-only",
                "--tmpfs",
                "/tmp:rw,nosuid,nodev,noexec,size=4m",
                "--user",
                "10001:10001",
                "--cap-drop",
                "ALL",
                "--security-opt",
                "no-new-privileges",
                "--memory",
                "96m",
                "--pids-limit",
                "32",
                "--env",
                "R0C3A_ALLOWED_TARGETS=allowed-service:8081",
                "--env",
                "R0C3A_ALLOW_PRIVATE_TARGETS=1",
                "--entrypoint",
                "python",
                self.runner.image_tag,
                "-u",
                "/provider/egress_gateway.py",
            ]
        )
        self._run(["docker", "network", "connect", self.egress_network, self.containers["gateway"]])

    def _run(self, args: list[str]) -> subprocess.CompletedProcess[str]:
        completed = subprocess.run(args, text=True, capture_output=True, timeout=60, shell=False)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        return completed
