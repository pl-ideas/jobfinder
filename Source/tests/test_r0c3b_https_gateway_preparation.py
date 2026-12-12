from __future__ import annotations

import base64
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


SYNTHETIC_SECRET = "R0C3B_SYNTHETIC_SECRET_" + "DO_NOT_LEAK_21d0c1"

CERT_PEM = """-----BEGIN CERTIFICATE-----
MIIDKzCCAhOgAwIBAgIUT8CWdzxvf4fHAPedb514QShhM9kwDQYJKoZIhvcNAQEL
BQAwGDEWMBQGA1UEAwwNYWxsb3dlZC1odHRwczAeFw0yNjEyMTIwNTQzMjNaFw0y
NzAxMTEwNTQzMjNaMBgxFjAUBgNVBAMMDWFsbG93ZWQtaHR0cHMwggEiMA0GCSqG
SIb3DQEBAQUAA4IBDwAwggEKAoIBAQCRTtpudVgm8bMMvPhySoaumzavuk5OKkou
itTkcvCTRxQ9YNt1mLvU1AzirN0miwJxIdNXqKIB6avpQc7SHuqX3ugMEMj1HETj
WY5mfV3ueLa8CRH5xCQJdlizACh6JB2lQikSyMbQFGfx5JJL2/+V+7wNgg8fKHRO
iCb5YPJYqpUaoZeS8hj8JtKmnwXv/G/xtsI+AjMNawamyu/eJ03DVe6fFI+PUWqb
ZMssBOwt5k+fjuL4xEms4tW83nioA5mawTXIBIzTAfXWtn8K4lTnj3cOv9eegEqA
8hir2Pgt3yrHzoF6P90NDlIy3BKwPxo0qY3jGFmX24+pu5OVT9ezAgMBAAGjbTBr
MB0GA1UdDgQWBBTek0yn6bM0ZMePXrYrrZ04Q1JYXTAfBgNVHSMEGDAWgBTek0yn
6bM0ZMePXrYrrZ04Q1JYXTAPBgNVHRMBAf8EBTADAQH/MBgGA1UdEQQRMA+CDWFs
bG93ZWQtaHR0cHMwDQYJKoZIhvcNAQELBQADggEBACnN1o7DfhvVO1En3QJZtGvm
4J0CGA62Nuf/gb1UCJlAj7f0FerZtta21I7rBkUWuuen2FJOnvUY8WEgtRoKoeM8
3gfdskJUD670t8S6Niyv5ZzSwy2wNKdaAZhkn245+wMg7+cyHX/nzU/pkh0/vWOT
CDZ4y5E+XwySND+9otqZRrv6tbrPurnJj/icFAZ0SWqpBWblnxqUY/TceoL49e9i
OXOlhvWuntw9jdR8blPsFwCkDPP2r1C9CHgOudxjWd06YiAi6Rso/mtnspi9+7mQ
GqqzVQQOUFoGMt8X7lkNGXEAL+5tLiX/UAJwwb3yo1RR9w8tyed+yJTGYQ1c9LM=
-----END CERTIFICATE-----
"""

KEY_PEM = """-----BEGIN PRIVATE KEY-----
MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQCRTtpudVgm8bMM
vPhySoaumzavuk5OKkouitTkcvCTRxQ9YNt1mLvU1AzirN0miwJxIdNXqKIB6avp
Qc7SHuqX3ugMEMj1HETjWY5mfV3ueLa8CRH5xCQJdlizACh6JB2lQikSyMbQFGfx
5JJL2/+V+7wNgg8fKHROiCb5YPJYqpUaoZeS8hj8JtKmnwXv/G/xtsI+AjMNawam
yu/eJ03DVe6fFI+PUWqbZMssBOwt5k+fjuL4xEms4tW83nioA5mawTXIBIzTAfXW
tn8K4lTnj3cOv9eegEqA8hir2Pgt3yrHzoF6P90NDlIy3BKwPxo0qY3jGFmX24+p
u5OVT9ezAgMBAAECggEAAMFoPX1fP6/hoZ3fZmMUGp6T5Z+mZTRj8oFL2naSwtFF
Uhm1mrZpP4VJ8QnjjyMTiWPAiQrY8X8Dr5H2zomTyjQ84m3XhStHjl+ul++00Fbp
+173cmkeTojMNGbB4zKRqH+FuHsqDcbANVQ68mq6/zpmn7U8+VIbOzY9EgeRPsTX
7F/mxwTxR32AScZOJeF4+3J7k8n1ixRLmsWL9u30TsgFRmvBweLPKOVvoAm4zar/
DM1zN0Pw5IFxagguFCJVcdDMGZJwnfYWv7sSA5WYJ1Zd+kK8jGpzWXvVhgqUJh76
0dibnqe6tdCDF4DJ6F2pSrmHp2l7GI+ZHrERjfaycQKBgQDFKs89i9oWiipykyg2
barz7xwSH/MumkzLQggtUZ7W0dLtb1SLLglK5zcVSLHSjAt9/jiTTIKKCIC4KOGx
aeQ6QYUEVeRQ56or3uVbmBr//akseFEkRVkNqcU+pdQaXsh9F2U8XAHP1Ql6jr/y
9vQRVCtNvP2ciJ6pTey6Fs1jnwKBgQC8qqDBTynQ+gRwDvtcnNrADiSgvXmkpx90
3m41iXiRb/Q3XEnEkTvJ9BO+zD7B8FESij7u/8S1b8azs3498msGUYLRxMZ3i3E9
xgOBRBwOedDbP5mjZc7hBpM2t8ctIHDsLWirZ+qW8gLOYOCy4E0eVIwjN0/6i8Fl
oBQUDmRzbQKBgQClq98PfB/4qIgaVgSIF4Z6CgSwRiB0nDrC3+03B0pMf2qZD98e
Q8STJ81lGPwySnKtn5uySau2iIaAN/nMtYmMWdmHVxTN1ptq2ZQnbpvhVid8smyb
6Zl2nZybk4Ox1MrqMWpjWXw8QmoAjUpEwbU7iloIrDD+At4urMepZdeXSQKBgHyF
hZpw3GGgUoN/b+ndYQe3jfdFd170Ku/gyw6s0BX1tVNApzOEw9h0LwAUICuyqF+7
PPRTfYpe3t/GTUEnmfnOnLBE1tUaBMDHy5Jq2LW5Mt8yZ/4PeO7OfyVzQJOJQN6w
zc+rw4qi6rU5/bQyFNQ6609m93OfACNJ91aRdT01AoGAX4ViriPpFs8QdbEQe9NZ
H9fDlM8YMmXL1MFehXsn2RbygqfhV14o4d1RNi6S921rMeYDFDz8qk841TDlqYOw
4FHlEyOgyr2xITlA4xUObmW7jVU12RNcfSvIGdj3iVyVZMs3QNqlWVK20EkGjGLq
r7iI27sYqdvrDuQh44+tikg=
-----END PRIVATE KEY-----
"""

HTTPS_SERVICE_SCRIPT = r"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import base64
import os
import ssl

cert_path = "/tmp/r0c3b-cert.pem"
key_path = "/tmp/r0c3b-key.pem"
open(cert_path, "wb").write(base64.b64decode(os.environ["R0C3B_CERT_B64"]))
open(key_path, "wb").write(base64.b64decode(os.environ["R0C3B_KEY_B64"]))

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(b"R0C3B_ALLOWED_HTTPS_SERVICE")
    def log_message(self, format, *args):
        pass

server = ThreadingHTTPServer(("0.0.0.0", int(os.environ["R0C3B_PORT"])), Handler)
context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
context.load_cert_chain(cert_path, key_path)
server.socket = context.wrap_socket(server.socket, server_side=True)
server.serve_forever()
"""


class R0C3BHttpsGatewayPreparationTests(unittest.TestCase):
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
        self.internal_network = f"jobfinder-r0c3b-internal-{suffix}"
        self.egress_network = f"jobfinder-r0c3b-egress-{suffix}"
        self.containers = {
            "allowed": f"jobfinder-r0c3b-allowed-{suffix}",
            "denied": f"jobfinder-r0c3b-denied-{suffix}",
            "gateway": f"jobfinder-r0c3b-gateway-{suffix}",
        }
        self._run(["docker", "network", "create", "--internal", self.internal_network])
        self._run(["docker", "network", "create", self.egress_network])
        self._start_https_service(self.containers["allowed"], "allowed-https", 8443)
        self._start_https_service(self.containers["denied"], "denied-https", 8444)
        self._start_gateway()
        time.sleep(1.0)

    def tearDown(self) -> None:
        for container_name in self.containers.values():
            subprocess.run(["docker", "rm", "--force", container_name], text=True, capture_output=True, timeout=30, shell=False)
        for network_name in (self.internal_network, self.egress_network):
            subprocess.run(["docker", "network", "rm", network_name], text=True, capture_output=True, timeout=30, shell=False)

    def test_https_connect_is_allowlisted_and_tls_is_end_to_end(self) -> None:
        result = self._provider_probe()

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(result.cleanup_verified)
        assert result.response is not None
        probe = result.response["result"]
        self.assertTrue(probe["https_allowed"]["ok"], probe)
        self.assertTrue(probe["https_allowed"]["tls_ok"], probe)
        self.assertTrue(probe["https_allowed"]["body_contains_allowed"], probe)
        self.assertFalse(probe["https_allowed_without_ca"]["ok"], probe)
        self.assertFalse(probe["https_allowed_without_ca"]["tls_ok"], probe)
        self.assertEqual(probe["https_denied"]["connect_status"], 403, probe)
        self.assertEqual(probe["https_alternate_port"]["connect_status"], 403, probe)
        self.assertEqual(probe["https_ip_literal"]["connect_status"], 403, probe)
        self.assertFalse(probe["direct_allowed_tcp"]["ok"], probe)
        self.assertTrue(probe["dns"]["proxy"]["ok"], probe)
        self.assertFalse(probe["dns"]["allowed_direct"]["ok"], probe)
        self.assertFalse(probe["docker_socket_exists"])

    def test_gateway_failure_fails_closed_for_https(self) -> None:
        self._run(["docker", "rm", "--force", self.containers["gateway"]])

        result = self._provider_probe()

        self.assertEqual(result.returncode, 0, result.stderr)
        assert result.response is not None
        self.assertFalse(result.response["result"]["https_allowed"]["ok"], result.response)
        self.assertTrue(result.cleanup_verified)

    def test_concurrent_https_requests_do_not_interfere(self) -> None:
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
            results = list(executor.map(lambda _: self._provider_probe(), range(3)))

        for result in results:
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(result.cleanup_verified)
            assert result.response is not None
            self.assertTrue(result.response["result"]["https_allowed"]["ok"], result.response)

    def test_https_probe_redacts_stdin_credential_canary(self) -> None:
        security = ContainerSecurityConfig(network=self.internal_network)
        runner = DockerProviderRunner(timeout_seconds=10, security=security)
        request = self._request(runner)

        result = runner.run_request_with_credentials(request, {"cursor_api_key": SYNTHETIC_SECRET})

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn(SYNTHETIC_SECRET, result.stdout)
        self.assertNotIn(SYNTHETIC_SECRET, result.stderr)
        self.assertNotIn(SYNTHETIC_SECRET, json.dumps(result.response, sort_keys=True))

    def _provider_probe(self):
        security = ContainerSecurityConfig(network=self.internal_network)
        runner = DockerProviderRunner(timeout_seconds=10, security=security)
        return runner.run_request(self._request(runner))

    def _request(self, runner: DockerProviderRunner):
        return runner.make_request(
            "offline.https_egress_probe",
            {
                "proxy_host": self.containers["gateway"],
                "proxy_port": 8080,
                "allowed_host": "allowed-https",
                "allowed_port": 8443,
                "denied_host": "denied-https",
                "denied_port": 8444,
                "alternate_port": 9443,
                "ca_pem": CERT_PEM,
            },
            request_id=f"r0c3b-https-{uuid.uuid4().hex}",
        )

    def _start_https_service(self, name: str, alias: str, port: int) -> None:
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
                f"R0C3B_PORT={port}",
                "--env",
                "R0C3B_CERT_B64=" + base64.b64encode(CERT_PEM.encode("utf-8")).decode("ascii"),
                "--env",
                "R0C3B_KEY_B64=" + base64.b64encode(KEY_PEM.encode("utf-8")).decode("ascii"),
                "--entrypoint",
                "python",
                self.runner.image_tag,
                "-u",
                "-c",
                HTTPS_SERVICE_SCRIPT,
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
                "R0C3A_ALLOWED_TARGETS=allowed-https:8443",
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
