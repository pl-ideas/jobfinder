from __future__ import annotations

import json
import importlib.metadata
import shutil
import subprocess
import tempfile
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


REQUEST_SCHEMA_VERSION = "r0c1.offline-provider-request.v1"
RESPONSE_SCHEMA_VERSION = "r0c1.offline-provider-response.v1"
ENVELOPE_SCHEMA_VERSION = "r0c2.provider-envelope.v1"
DEFAULT_IMAGE_TAG = "jobfinder-r0c1-cursor-provider:local"


@dataclass(frozen=True)
class ContainerSecurityConfig:
    network: str = "none"
    read_only_root: bool = True
    user: str = "10001:10001"
    cpus: str = "0.50"
    memory: str = "128m"
    pids_limit: int = 64
    tmpfs: tuple[str, ...] = (
        "/tmp:rw,nosuid,nodev,noexec,size=16m",
        "/run:rw,nosuid,nodev,noexec,size=4m",
    )
    cap_drop: tuple[str, ...] = ("ALL",)
    security_opt: tuple[str, ...] = ("no-new-privileges",)
    workdir: str = "/tmp"
    environment: tuple[str, ...] = ("HOME=/tmp", "PYTHONDONTWRITEBYTECODE=1", "PYTHONUNBUFFERED=1")


@dataclass(frozen=True)
class ContainerRunResult:
    request_id: str
    container_name: str
    returncode: int
    stdout: str
    stderr: str
    response: dict[str, Any] | None
    response_errors: list[str]
    timed_out: bool = False
    cleanup_returncode: int | None = None
    cleanup_verified: bool = False


@dataclass
class DockerProviderRunner:
    image_tag: str = DEFAULT_IMAGE_TAG
    docker_executable: str = "docker"
    timeout_seconds: float = 10.0
    security: ContainerSecurityConfig = field(default_factory=ContainerSecurityConfig)

    def build_image(self, dockerfile_dir: Path | None = None) -> subprocess.CompletedProcess[str]:
        context_dir = dockerfile_dir or Path(__file__).resolve().parent
        return subprocess.run(
            [
                self.docker_executable,
                "build",
                "--pull",
                "--build-arg",
                "CURSOR_SDK_VERSION=1.6.0",
                "--tag",
                self.image_tag,
                str(context_dir),
            ],
            text=True,
            capture_output=True,
            timeout=600,
            shell=False,
        )

    def build_image_from_host_sdk_vendor(self, data_dir: Path) -> subprocess.CompletedProcess[str]:
        data_dir.mkdir(parents=True, exist_ok=True)
        source_dir = Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory(prefix="r0c1-build-context-", dir=data_dir) as temp_context:
            context_dir = Path(temp_context)
            shutil.copy2(source_dir / "Dockerfile", context_dir / "Dockerfile")
            shutil.copy2(source_dir / "provider_entrypoint.py", context_dir / "provider_entrypoint.py")
            shutil.copy2(source_dir / "egress_gateway.py", context_dir / "egress_gateway.py")
            shutil.copy2(source_dir / "requirements.lock", context_dir / "requirements.lock")
            vendor_dir = context_dir / "vendor"
            vendor_dir.mkdir()
            (context_dir / "wheelhouse").mkdir()
            self._copy_host_sdk_vendor(vendor_dir)

            return subprocess.run(
                [
                    self.docker_executable,
                    "build",
                    "--build-arg",
                    "INSTALL_CURSOR_SDK_FROM_VENDOR=1",
                    "--build-arg",
                    "CURSOR_SDK_VERSION=1.6.0",
                    "--tag",
                    self.image_tag,
                    str(context_dir),
                ],
                text=True,
                capture_output=True,
                timeout=600,
                shell=False,
            )

    def build_image_from_wheelhouse(self, wheelhouse_dir: Path) -> subprocess.CompletedProcess[str]:
        source_dir = Path(__file__).resolve().parent
        if not (wheelhouse_dir / "requirements.lock").is_file():
            raise FileNotFoundError(wheelhouse_dir / "requirements.lock")
        with tempfile.TemporaryDirectory(prefix="r0c2-wheelhouse-build-") as temp_context:
            context_dir = Path(temp_context)
            shutil.copy2(source_dir / "Dockerfile", context_dir / "Dockerfile")
            shutil.copy2(source_dir / "provider_entrypoint.py", context_dir / "provider_entrypoint.py")
            shutil.copy2(source_dir / "egress_gateway.py", context_dir / "egress_gateway.py")
            shutil.copy2(source_dir / "requirements.lock", context_dir / "requirements.lock")
            (context_dir / "vendor").mkdir()
            build_wheelhouse = context_dir / "wheelhouse"
            build_wheelhouse.mkdir()
            for wheel in wheelhouse_dir.glob("*.whl"):
                shutil.copy2(wheel, build_wheelhouse / wheel.name)

            return subprocess.run(
                [
                    self.docker_executable,
                    "build",
                    "--build-arg",
                    "INSTALL_CURSOR_SDK_FROM_WHEELHOUSE=1",
                    "--build-arg",
                    "CURSOR_SDK_VERSION=1.6.0",
                    "--tag",
                    self.image_tag,
                    str(context_dir),
                ],
                text=True,
                capture_output=True,
                timeout=600,
                shell=False,
            )

    def docker_run_args(self, container_name: str) -> list[str]:
        args = [
            self.docker_executable,
            "run",
            "--rm",
            "--interactive",
            "--name",
            container_name,
            "--network",
            self.security.network,
            "--user",
            self.security.user,
            "--cpus",
            self.security.cpus,
            "--memory",
            self.security.memory,
            "--pids-limit",
            str(self.security.pids_limit),
            "--workdir",
            self.security.workdir,
        ]
        if self.security.read_only_root:
            args.append("--read-only")
        for tmpfs in self.security.tmpfs:
            args.extend(["--tmpfs", tmpfs])
        for cap_drop in self.security.cap_drop:
            args.extend(["--cap-drop", cap_drop])
        for security_opt in self.security.security_opt:
            args.extend(["--security-opt", security_opt])
        for env in self.security.environment:
            args.extend(["--env", env])
        args.append(self.image_tag)
        return args

    def docker_create_args(self, container_name: str) -> list[str]:
        args = self.docker_run_args(container_name)
        args[1] = "create"
        return [arg for arg in args if arg not in {"--rm", "--interactive"}]

    def make_request(
        self,
        operation_type: str,
        payload: dict[str, Any] | None = None,
        *,
        request_id: str | None = None,
    ) -> dict[str, Any]:
        return {
            "schema_version": REQUEST_SCHEMA_VERSION,
            "request_id": request_id or f"r0c1-{uuid.uuid4().hex}",
            "operation_type": operation_type,
            "payload": payload or {},
        }

    def run_request(self, request: dict[str, Any]) -> ContainerRunResult:
        return self.run_raw(json.dumps(request, sort_keys=True), request_id=str(request.get("request_id", "")))

    def run_request_with_credentials(
        self,
        request: dict[str, Any],
        credentials: dict[str, str],
    ) -> ContainerRunResult:
        envelope = {
            "schema_version": ENVELOPE_SCHEMA_VERSION,
            "request": request,
            "credentials": credentials,
        }
        return self.run_raw(json.dumps(envelope, sort_keys=True), request_id=str(request.get("request_id", "")))

    def run_raw(self, stdin_text: str, *, request_id: str = "") -> ContainerRunResult:
        container_name = f"jobfinder-r0c1-{uuid.uuid4().hex[:20]}"
        proc = subprocess.Popen(
            self.docker_run_args(container_name),
            text=True,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            shell=False,
        )
        timed_out = False
        cleanup_returncode: int | None = None
        try:
            stdout, stderr = proc.communicate(stdin_text, timeout=self.timeout_seconds)
        except subprocess.TimeoutExpired:
            timed_out = True
            proc.kill()
            stdout, stderr = proc.communicate(timeout=5)
            cleanup_returncode = self.remove_container(container_name)

        response, response_errors = self._parse_response(stdout)
        cleanup_verified = self.container_removed(container_name)
        return ContainerRunResult(
            request_id=request_id,
            container_name=container_name,
            returncode=proc.returncode if proc.returncode is not None else -1,
            stdout=stdout,
            stderr=stderr,
            response=response,
            response_errors=response_errors,
            timed_out=timed_out,
            cleanup_returncode=cleanup_returncode,
            cleanup_verified=cleanup_verified,
        )

    def inspect_created_container(self) -> tuple[dict[str, Any], int]:
        container_name = f"jobfinder-r0c1-inspect-{uuid.uuid4().hex[:16]}"
        create = subprocess.run(
            self.docker_create_args(container_name),
            text=True,
            capture_output=True,
            timeout=30,
            shell=False,
        )
        if create.returncode != 0:
            return {"create_stderr": create.stderr, "container_name": container_name}, create.returncode
        try:
            inspect = subprocess.run(
                [self.docker_executable, "inspect", container_name],
                text=True,
                capture_output=True,
                timeout=30,
                shell=False,
            )
            if inspect.returncode != 0:
                return {"inspect_stderr": inspect.stderr, "container_name": container_name}, inspect.returncode
            return json.loads(inspect.stdout)[0], 0
        finally:
            self.remove_container(container_name)

    def remove_container(self, container_name: str) -> int:
        cleanup = subprocess.run(
            [self.docker_executable, "rm", "--force", container_name],
            text=True,
            capture_output=True,
            timeout=30,
            shell=False,
        )
        return cleanup.returncode

    def container_removed(self, container_name: str) -> bool:
        inspect = subprocess.run(
            [self.docker_executable, "inspect", container_name],
            text=True,
            capture_output=True,
            timeout=30,
            shell=False,
        )
        return inspect.returncode != 0

    @staticmethod
    def _copy_host_sdk_vendor(vendor_dir: Path) -> None:
        # R0-C.1 can validate runtime isolation without contacting PyPI when the
        # host already has the pinned SDK installed.
        for distribution_name in (
            "cursor-sdk",
            "httpx",
            "httpcore",
            "anyio",
            "certifi",
            "h11",
            "idna",
            "typing_extensions",
        ):
            distribution = importlib.metadata.distribution(distribution_name)
            for package_file in distribution.files or ():
                if "__pycache__" in package_file.parts:
                    continue
                source = Path(distribution.locate_file(package_file))
                if not source.is_file():
                    continue
                destination = vendor_dir / Path(*package_file.parts)
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, destination)

    @staticmethod
    def _parse_response(stdout: str) -> tuple[dict[str, Any] | None, list[str]]:
        text = stdout.strip()
        if not text:
            return None, ["stdout was empty"]
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as exc:
            return None, [f"stdout was not valid JSON: {exc.msg}"]
        errors: list[str] = []
        if not isinstance(parsed, dict):
            return None, ["stdout JSON was not an object"]
        if parsed.get("schema_version") != RESPONSE_SCHEMA_VERSION:
            errors.append(f"schema_version was not {RESPONSE_SCHEMA_VERSION}")
        if parsed.get("status") not in {"ok", "error"}:
            errors.append("status must be ok or error")
        for field_name in ("validation_errors", "provider_errors"):
            if not isinstance(parsed.get(field_name), list):
                errors.append(f"{field_name} must be a list")
        return parsed, errors
