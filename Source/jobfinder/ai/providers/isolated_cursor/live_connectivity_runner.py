from __future__ import annotations

import argparse
import getpass
import json
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any

from jobfinder.ai.providers.isolated_cursor.diagnostic_runner import (
    ContainerSecurityConfig,
    DockerProviderRunner,
)


DEFAULT_ALLOWED_TARGET = "api2.cursor.sh:443"


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the R0-C.3B live non-inference Cursor connectivity check.")
    parser.add_argument("--allowed-target", action="append", default=[DEFAULT_ALLOWED_TARGET])
    parser.add_argument("--bridge-debug", action="store_true", help="Enable sanitized SDK debug diagnostics for an approved diagnostic run.")
    parser.add_argument("--output", default=str(_repo_root() / "data" / "r0c3b-live-connectivity-result.json"))
    args = parser.parse_args()

    api_key = getpass.getpass("Cursor API key for this one connectivity run: ")
    if not api_key.strip():
        raise SystemExit("No API key was provided.")

    result = run_connectivity_check(api_key.strip(), args.allowed_target, bridge_debug=args.bridge_debug)
    leaked_before_redaction = _contains_secret(result, api_key.strip())
    result = _redact_secret(result, api_key.strip())
    if leaked_before_redaction:
        result["credential_redaction"]["credential_absent_from_artifacts"] = False
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2, sort_keys=True), encoding="utf-8")
    print(f"Wrote sanitized result to {output}")
    if not result["credential_redaction"]["credential_absent_from_artifacts"]:
        raise SystemExit("Credential redaction check failed; stop for review.")
    if result.get("status") != "completed":
        return 4
    provider = result.get("provider", {})
    return 0 if provider.get("returncode") == 0 else 4


def run_connectivity_check(api_key: str, allowed_targets: list[str], *, bridge_debug: bool = False) -> dict[str, Any]:
    suffix = uuid.uuid4().hex[:12]
    internal_network = f"jobfinder-r0c3b-live-internal-{suffix}"
    egress_network = f"jobfinder-r0c3b-live-egress-{suffix}"
    gateway_name = f"jobfinder-r0c3b-live-gateway-{suffix}"
    request_id = f"r0c3b-live-{suffix}"

    runner = DockerProviderRunner(timeout_seconds=90)
    wheelhouse = _repo_root() / "data" / "r0c2-wheelhouse"
    build = runner.build_image_from_wheelhouse(wheelhouse)
    if build.returncode != 0:
        return {
            "status": "build_failed",
            "build": _completed(build),
            "credential_redaction": {"credential_absent_from_artifacts": True},
        }

    started = time.monotonic()
    created_networks: list[str] = []
    created_containers: list[str] = []
    gateway_logs = _Completed("", "", -1)
    provider_result = None
    provider_inspect: dict[str, Any] | None = None

    try:
        _run(["docker", "network", "create", "--internal", internal_network], timeout=30)
        created_networks.append(internal_network)
        _run(["docker", "network", "create", egress_network], timeout=30)
        created_networks.append(egress_network)
        _start_gateway(runner, gateway_name, internal_network, allowed_targets)
        created_containers.append(gateway_name)
        _run(["docker", "network", "connect", egress_network, gateway_name], timeout=30)
        time.sleep(1.0)

        environment = [
            "HOME=/tmp",
            "PYTHONDONTWRITEBYTECODE=1",
            "PYTHONUNBUFFERED=1",
            f"HTTP_PROXY=http://{gateway_name}:8080",
            f"HTTPS_PROXY=http://{gateway_name}:8080",
            f"http_proxy=http://{gateway_name}:8080",
            f"https_proxy=http://{gateway_name}:8080",
            "NO_PROXY=127.0.0.1,localhost",
            "no_proxy=127.0.0.1,localhost",
        ]
        if bridge_debug:
            environment.append("CURSOR_SDK_LOG=debug")
        security = ContainerSecurityConfig(
            network=internal_network,
            cpus="1.0",
            memory="512m",
            pids_limit=128,
            environment=tuple(environment),
        )
        live_runner = DockerProviderRunner(timeout_seconds=90, security=security)
        provider_inspect, _ = live_runner.inspect_created_container()
        request = live_runner.make_request(
            "live.cursor_connectivity_check",
            {
                "model": "grok-4.7",
                "context": "256k",
                "reasoning_effort": "high",
                "fast": "false",
            },
            request_id=request_id,
        )
        provider_result = live_runner.run_request_with_credentials(request, {"cursor_api_key": api_key})
    finally:
        gateway_logs = _logs(gateway_name)
        for container in created_containers:
            _run(["docker", "rm", "--force", container], timeout=30, check=False)
        for network in reversed(created_networks):
            _run(["docker", "network", "rm", network], timeout=30, check=False)

    cleanup = _cleanup_status()
    artifacts = [
        build.stdout,
        build.stderr,
        gateway_logs.stdout,
        gateway_logs.stderr,
        json.dumps(provider_result.response if provider_result else {}, sort_keys=True),
        provider_result.stdout if provider_result else "",
        provider_result.stderr if provider_result else "",
        json.dumps(provider_result.response_errors if provider_result else [], sort_keys=True),
    ]
    secret_absent = all(api_key not in artifact for artifact in artifacts)

    return {
        "status": "completed",
        "duration_seconds": round(time.monotonic() - started, 3),
        "request_id": request_id,
        "allowed_targets": allowed_targets,
        "bridge_debug_enabled": bridge_debug,
        "gateway": {
            "container_name": gateway_name,
            "decisions": _parse_gateway_decisions(gateway_logs.stdout),
            "stdout": gateway_logs.stdout,
            "stderr": gateway_logs.stderr,
        },
        "provider": {
            "returncode": provider_result.returncode if provider_result else None,
            "timed_out": provider_result.timed_out if provider_result else None,
            "cleanup_verified": provider_result.cleanup_verified if provider_result else None,
            "response": provider_result.response if provider_result else None,
            "response_errors": provider_result.response_errors if provider_result else [],
            "stderr": provider_result.stderr if provider_result else "",
        },
        "container_security": _summarize_inspect(provider_inspect or {}),
        "cleanup": cleanup,
        "credential_redaction": {
            "credential_absent_from_artifacts": secret_absent,
            "checked_artifact_count": len(artifacts),
        },
    }


def _contains_secret(value: Any, secret: str) -> bool:
    return secret in json.dumps(value, sort_keys=True)


def _redact_secret(value: Any, secret: str) -> Any:
    if isinstance(value, str):
        return value.replace(secret, "<redacted-cursor-api-key>")
    if isinstance(value, list):
        return [_redact_secret(item, secret) for item in value]
    if isinstance(value, dict):
        return {key: _redact_secret(item, secret) for key, item in value.items()}
    return value


def _start_gateway(runner: DockerProviderRunner, name: str, internal_network: str, allowed_targets: list[str]) -> None:
    _run(
        [
            "docker",
            "run",
            "--detach",
            "--name",
            name,
            "--network",
            internal_network,
            "--network-alias",
            name,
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
            "128m",
            "--pids-limit",
            "64",
            "--env",
            f"R0C3A_ALLOWED_TARGETS={','.join(allowed_targets)}",
            "--entrypoint",
            "python",
            runner.image_tag,
            "-u",
            "/provider/egress_gateway.py",
        ],
        timeout=60,
    )


def _summarize_inspect(inspect: dict[str, Any]) -> dict[str, Any]:
    host_config = inspect.get("HostConfig", {})
    config = inspect.get("Config", {})
    env = config.get("Env") or []
    return {
        "user": config.get("User"),
        "network_mode": host_config.get("NetworkMode"),
        "read_only_root": host_config.get("ReadonlyRootfs"),
        "privileged": host_config.get("Privileged"),
        "cap_drop": host_config.get("CapDrop"),
        "security_opt": host_config.get("SecurityOpt"),
        "nano_cpus": host_config.get("NanoCpus"),
        "memory_bytes": host_config.get("Memory"),
        "pids_limit": host_config.get("PidsLimit"),
        "binds": host_config.get("Binds"),
        "tmpfs": host_config.get("Tmpfs"),
        "has_cursor_api_key_env": any(item.startswith("CURSOR_API_KEY=") for item in env),
        "proxy_env_present": any(item.startswith(("HTTP_PROXY=", "HTTPS_PROXY=")) for item in env),
    }


def _parse_gateway_decisions(stdout: str) -> list[dict[str, Any]]:
    decisions: list[dict[str, Any]] = []
    for line in stdout.splitlines():
        if not line.startswith("gateway_decision "):
            continue
        fields: dict[str, str] = {}
        for part in line.split()[1:]:
            key, separator, value = part.partition("=")
            if separator:
                fields[key] = value
        decisions.append(
            {
                "decision": fields.get("decision"),
                "host": fields.get("host"),
                "port": int(fields["port"]) if fields.get("port", "").isdigit() else None,
            }
        )
    return decisions


def _cleanup_status() -> dict[str, Any]:
    containers = _run(["docker", "ps", "-a", "--filter", "name=jobfinder-r0c3b-live", "--format", "{{.Names}}"], timeout=30, check=False)
    networks = _run(["docker", "network", "ls", "--filter", "name=jobfinder-r0c3b-live", "--format", "{{.Name}}"], timeout=30, check=False)
    return {
        "containers_remaining": [line for line in containers.stdout.splitlines() if line.strip()],
        "networks_remaining": [line for line in networks.stdout.splitlines() if line.strip()],
    }


def _logs(container_name: str) -> "_Completed":
    completed = _run(["docker", "logs", container_name], timeout=30, check=False)
    return _Completed(completed.stdout, completed.stderr, completed.returncode)


def _completed(completed: subprocess.CompletedProcess[str]) -> dict[str, Any]:
    return {"returncode": completed.returncode, "stdout": completed.stdout, "stderr": completed.stderr}


class _Completed:
    def __init__(self, stdout: str, stderr: str, returncode: int) -> None:
        self.stdout = stdout
        self.stderr = stderr
        self.returncode = returncode


def _run(args: list[str], *, timeout: float, check: bool = True) -> subprocess.CompletedProcess[str]:
    completed = subprocess.run(args, text=True, capture_output=True, timeout=timeout, shell=False)
    if check and completed.returncode != 0:
        raise RuntimeError(completed.stderr)
    return completed


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[5]


if __name__ == "__main__":
    raise SystemExit(main())
