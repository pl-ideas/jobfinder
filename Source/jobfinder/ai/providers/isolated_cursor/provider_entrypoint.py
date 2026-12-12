from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
import pathlib
import pwd
import socket
import ssl
import sys
import tempfile
import time
from typing import Any
from urllib.parse import urlsplit

try:
    import resource
except ImportError:  # pragma: no cover - provider runs in Linux containers
    resource = None  # type: ignore[assignment]


REQUEST_SCHEMA_VERSION = "r0c1.offline-provider-request.v1"
RESPONSE_SCHEMA_VERSION = "r0c1.offline-provider-response.v1"
ENVELOPE_SCHEMA_VERSION = "r0c2.provider-envelope.v1"


def _stderr(message: str) -> None:
    print(f"provider_diagnostic={message}", file=sys.stderr, flush=True)


def _response(
    request_id: str | None,
    operation_type: str | None,
    status: str,
    *,
    result: dict[str, Any] | None = None,
    validation_errors: list[str] | None = None,
    provider_errors: list[str] | None = None,
    diagnostics: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "schema_version": RESPONSE_SCHEMA_VERSION,
        "request_id": request_id,
        "operation_type": operation_type,
        "status": status,
        "result": result or {},
        "validation_errors": validation_errors or [],
        "provider_errors": provider_errors or [],
        "diagnostics": diagnostics or {},
    }


def _emit(response: dict[str, Any], exit_code: int) -> int:
    print(json.dumps(response, sort_keys=True), flush=True)
    return exit_code


def _validate_request(data: Any) -> tuple[dict[str, Any] | None, list[str]]:
    errors: list[str] = []
    if not isinstance(data, dict):
        return None, ["request must be a JSON object"]

    request_id = data.get("request_id")
    operation_type = data.get("operation_type")
    schema_version = data.get("schema_version")
    payload = data.get("payload")

    if not isinstance(request_id, str) or not request_id:
        errors.append("request_id must be a non-empty string")
    if not isinstance(operation_type, str) or not operation_type:
        errors.append("operation_type must be a non-empty string")
    if schema_version != REQUEST_SCHEMA_VERSION:
        errors.append(f"schema_version must be {REQUEST_SCHEMA_VERSION}")
    if not isinstance(payload, dict):
        errors.append("payload must be an object")

    return (data if not errors else None), errors


def _cursor_sdk_diagnostics() -> dict[str, Any]:
    diagnostics: dict[str, Any] = {
        "package": "cursor-sdk",
        "import_ok": False,
        "version": None,
        "interfaces": {},
        "error_type": None,
    }
    try:
        diagnostics["version"] = importlib.metadata.version("cursor-sdk")
        import cursor_sdk  # noqa: PLC0415

        names = [
            "Agent",
            "AgentOptions",
            "Cursor",
            "LocalAgentOptions",
            "ModelSelection",
            "ModelParameterValue",
        ]
        diagnostics["interfaces"] = {name: hasattr(cursor_sdk, name) for name in names}
        diagnostics["import_ok"] = True
    except Exception as exc:  # pragma: no cover - exercised inside the container
        diagnostics["error_type"] = type(exc).__name__
    return diagnostics


def _read_proc_status() -> dict[str, str]:
    status: dict[str, str] = {}
    try:
        with open("/proc/self/status", encoding="utf-8") as status_file:
            for line in status_file:
                if ":" in line:
                    key, value = line.split(":", 1)
                    status[key] = value.strip()
    except OSError:
        pass
    return status


def _try_write(path: pathlib.Path) -> dict[str, Any]:
    try:
        path.write_text("r0-c1 write probe", encoding="utf-8")
        try:
            path.unlink()
        except OSError:
            pass
        return {"path": str(path), "write_ok": True, "error_type": None}
    except OSError as exc:
        return {"path": str(path), "write_ok": False, "error_type": type(exc).__name__}


def _network_probe() -> dict[str, Any]:
    try:
        socket.getaddrinfo("pypi.org", 443)
        dns = {"dns_lookup_ok": True, "error_type": None}
    except OSError as exc:
        dns = {"dns_lookup_ok": False, "error_type": type(exc).__name__}
    try:
        with socket.create_connection(("1.1.1.1", 443), timeout=0.75):
            return {"outbound_tcp_ok": True, "error_type": None, **dns}
    except OSError as exc:
        return {"outbound_tcp_ok": False, "error_type": type(exc).__name__, **dns}


def _tcp_probe(host: str, port: int, *, timeout: float = 1.0) -> dict[str, Any]:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return {"ok": True, "error_type": None}
    except OSError as exc:
        return {"ok": False, "error_type": type(exc).__name__}


def _dns_probe(host: str) -> dict[str, Any]:
    try:
        infos = socket.getaddrinfo(host, None)
        families = sorted({item[0].name for item in infos})
        return {"ok": True, "families": families, "error_type": None}
    except OSError as exc:
        return {"ok": False, "families": [], "error_type": type(exc).__name__}


def _proxy_get(proxy_host: str, proxy_port: int, url: str) -> dict[str, Any]:
    try:
        parsed = urlsplit(url)
        if parsed.scheme != "http" or not parsed.netloc:
            return {"ok": False, "status_code": None, "error_type": "InvalidUrl"}
        request = (
            f"GET {url} HTTP/1.1\r\n"
            f"Host: {parsed.netloc}\r\n"
            "Connection: close\r\n"
            "User-Agent: jobfinder-r0c3a-provider\r\n"
            "\r\n"
        ).encode("ascii")
        with socket.create_connection((proxy_host, proxy_port), timeout=3) as sock:
            sock.sendall(request)
            chunks: list[bytes] = []
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                chunks.append(chunk)
        data = b"".join(chunks)
        header = data.split(b"\r\n", 1)[0].decode("ascii", errors="replace")
        parts = header.split(" ")
        status_code = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else None
        return {
            "ok": bool(status_code and 200 <= status_code < 300),
            "status_code": status_code,
            "error_type": None,
            "body_contains_allowed": b"R0C3A_ALLOWED_SERVICE" in data,
        }
    except OSError as exc:
        return {"ok": False, "status_code": None, "error_type": type(exc).__name__}


def _connect_tunnel(proxy_host: str, proxy_port: int, target_host: str, target_port: int) -> tuple[socket.socket | None, int | None, str | None]:
    try:
        sock = socket.create_connection((proxy_host, proxy_port), timeout=3)
        request = (
            f"CONNECT {target_host}:{target_port} HTTP/1.1\r\n"
            f"Host: {target_host}:{target_port}\r\n"
            "Connection: close\r\n"
            "User-Agent: jobfinder-r0c3b-provider\r\n"
            "\r\n"
        ).encode("ascii")
        sock.sendall(request)
        data = sock.recv(4096)
        status_line = data.split(b"\r\n", 1)[0].decode("ascii", errors="replace")
        parts = status_line.split(" ")
        status_code = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else None
        if status_code != 200:
            sock.close()
            return None, status_code, None
        return sock, status_code, None
    except OSError as exc:
        return None, None, type(exc).__name__


def _https_via_proxy(
    proxy_host: str,
    proxy_port: int,
    target_host: str,
    target_port: int,
    *,
    ca_pem: str | None,
) -> dict[str, Any]:
    sock, connect_status, connect_error = _connect_tunnel(proxy_host, proxy_port, target_host, target_port)
    if sock is None:
        return {"ok": False, "connect_status": connect_status, "tls_ok": False, "error_type": connect_error}
    try:
        context = ssl.create_default_context(cadata=ca_pem) if ca_pem else ssl.create_default_context()
        with context.wrap_socket(sock, server_hostname=target_host) as tls:
            request = (
                "GET / HTTP/1.1\r\n"
                f"Host: {target_host}:{target_port}\r\n"
                "Connection: close\r\n"
                "User-Agent: jobfinder-r0c3b-provider\r\n"
                "\r\n"
            ).encode("ascii")
            tls.sendall(request)
            chunks: list[bytes] = []
            while True:
                chunk = tls.recv(4096)
                if not chunk:
                    break
                chunks.append(chunk)
        data = b"".join(chunks)
        header = data.split(b"\r\n", 1)[0].decode("ascii", errors="replace")
        parts = header.split(" ")
        status_code = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else None
        return {
            "ok": bool(status_code and 200 <= status_code < 300),
            "connect_status": connect_status,
            "tls_ok": True,
            "status_code": status_code,
            "body_contains_allowed": b"R0C3B_ALLOWED_HTTPS_SERVICE" in data,
            "error_type": None,
        }
    except (OSError, ssl.SSLError) as exc:
        try:
            sock.close()
        except OSError:
            pass
        return {"ok": False, "connect_status": connect_status, "tls_ok": False, "error_type": type(exc).__name__}


def _https_egress_probe(payload: dict[str, Any]) -> dict[str, Any]:
    proxy_host = str(payload.get("proxy_host", "gateway"))
    proxy_port = int(payload.get("proxy_port", 8080))
    allowed_host = str(payload.get("allowed_host", "allowed-https"))
    allowed_port = int(payload.get("allowed_port", 8443))
    denied_host = str(payload.get("denied_host", "denied-https"))
    denied_port = int(payload.get("denied_port", 8444))
    alternate_port = int(payload.get("alternate_port", 9443))
    ca_pem = payload.get("ca_pem")
    trusted_ca = ca_pem if isinstance(ca_pem, str) and ca_pem.strip() else None

    return {
        "https_allowed": _https_via_proxy(proxy_host, proxy_port, allowed_host, allowed_port, ca_pem=trusted_ca),
        "https_allowed_without_ca": _https_via_proxy(proxy_host, proxy_port, allowed_host, allowed_port, ca_pem=None),
        "https_denied": _https_via_proxy(proxy_host, proxy_port, denied_host, denied_port, ca_pem=trusted_ca),
        "https_alternate_port": _https_via_proxy(proxy_host, proxy_port, allowed_host, alternate_port, ca_pem=trusted_ca),
        "https_ip_literal": _https_via_proxy(proxy_host, proxy_port, "127.0.0.1", allowed_port, ca_pem=trusted_ca),
        "direct_allowed_tcp": _tcp_probe(allowed_host, allowed_port),
        "dns": {
            "proxy": _dns_probe(proxy_host),
            "allowed_direct": _dns_probe(allowed_host),
            "denied_direct": _dns_probe(denied_host),
        },
        "docker_socket_exists": pathlib.Path("/var/run/docker.sock").exists(),
    }


def _bridge_runtime_probe(payload: dict[str, Any]) -> dict[str, Any]:
    proxy_host = str(payload.get("proxy_host", "gateway"))
    proxy_port = int(payload.get("proxy_port", 8080))
    relevant_env_names = (
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "http_proxy",
        "https_proxy",
        "ALL_PROXY",
        "all_proxy",
        "NO_PROXY",
        "no_proxy",
        "CURSOR_API_BASE_URL",
        "CURSOR_SDK_LOG",
    )
    provider_env = {
        name: _sanitize_env_value(name, os.environ[name])
        for name in relevant_env_names
        if name in os.environ
    }
    result: dict[str, Any] = {
        "provider_env": provider_env,
        "proxy_dns": _dns_probe(proxy_host),
        "proxy_tcp": _tcp_probe(proxy_host, proxy_port),
        "bridge": {
            "launch_ok": False,
            "pid_present": False,
            "endpoint_url_scheme": None,
            "endpoint_host": None,
            "endpoint_port_present": False,
            "server_version_present": False,
            "state_root_present": False,
            "state_root_writable": None,
            "env": {},
            "error": None,
        },
        "runtime_paths": _runtime_path_probe(),
    }
    try:
        from cursor_sdk import Bridge  # noqa: PLC0415
        from urllib.parse import urlsplit as _split_url  # noqa: PLC0415

        bridge = Bridge.launch(workspace=os.getcwd(), timeout=10)
        try:
            endpoint = bridge.endpoint
            parsed = _split_url(endpoint.url)
            bridge_env = _read_process_env(endpoint.pid, relevant_env_names)
            state_root = pathlib.Path(endpoint.state_root) if endpoint.state_root else None
            result["bridge"] = {
                "launch_ok": True,
                "pid_present": endpoint.pid is not None,
                "endpoint_url_scheme": parsed.scheme,
                "endpoint_host": parsed.hostname,
                "endpoint_port_present": parsed.port is not None,
                "server_version_present": bool(endpoint.server_version),
                "state_root_present": bool(endpoint.state_root),
                "state_root_writable": _try_write(state_root / "jobfinder-write-probe")["write_ok"] if state_root else None,
                "env": bridge_env,
                "error": None,
            }
        finally:
            bridge.close()
    except Exception as exc:  # pragma: no cover - exercised in container diagnostics
        result["bridge"]["error"] = {
            "type": type(exc).__name__,
            "code": getattr(exc, "code", None),
            "status": getattr(exc, "status", None),
            "cause_type": type(getattr(exc, "cause", None)).__name__ if getattr(exc, "cause", None) else None,
        }
    return result


def _runtime_path_probe() -> dict[str, Any]:
    paths = {
        "home": pathlib.Path(os.environ.get("HOME", "")),
        "tmp": pathlib.Path(tempfile.gettempdir()),
        "cwd": pathlib.Path(os.getcwd()),
        "root": pathlib.Path("/"),
    }
    return {
        name: {
            "path": str(path),
            "exists": path.exists(),
            "is_dir": path.is_dir(),
            "write_probe": _try_write(path / "jobfinder-runtime-write-probe") if path.is_dir() else None,
        }
        for name, path in paths.items()
        if str(path)
    }


def _read_process_env(pid: int | None, names: tuple[str, ...]) -> dict[str, Any]:
    if pid is None:
        return {}
    try:
        raw = pathlib.Path(f"/proc/{pid}/environ").read_bytes()
    except OSError as exc:
        return {"read_error_type": type(exc).__name__}
    values: dict[str, str] = {}
    for entry in raw.split(b"\x00"):
        if not entry or b"=" not in entry:
            continue
        key, value = entry.split(b"=", 1)
        name = key.decode("utf-8", errors="replace")
        if name in names:
            values[name] = _sanitize_env_value(name, value.decode("utf-8", errors="replace"))
    return values


def _sanitize_env_value(name: str, value: str) -> str:
    if name.lower() in {"http_proxy", "https_proxy", "all_proxy"}:
        parsed = urlsplit(value)
        if parsed.scheme and parsed.hostname:
            port = parsed.port
            netloc = f"{parsed.hostname}:{port}" if port else parsed.hostname
            return f"{parsed.scheme}://{netloc}"
    if name.lower() == "no_proxy":
        return ",".join(part.strip() for part in value.split(",") if part.strip())
    if name == "CURSOR_API_BASE_URL":
        parsed = urlsplit(value)
        if parsed.scheme and parsed.hostname:
            return f"{parsed.scheme}://{parsed.hostname}:{parsed.port}" if parsed.port else f"{parsed.scheme}://{parsed.hostname}"
    if name == "CURSOR_SDK_LOG":
        return value
    return "<redacted>"


def _network_egress_probe(payload: dict[str, Any]) -> dict[str, Any]:
    proxy_host = str(payload.get("proxy_host", "gateway"))
    proxy_port = int(payload.get("proxy_port", 8080))
    allowed_url = str(payload.get("allowed_url", ""))
    denied_url = str(payload.get("denied_url", ""))
    direct_host = str(payload.get("direct_host", "allowed-service"))
    direct_port = int(payload.get("direct_port", 8081))
    denied_host = str(payload.get("denied_host", "denied-service"))
    denied_port = int(payload.get("denied_port", 8082))
    unrelated_host = str(payload.get("unrelated_host", "unrelated-service"))
    unrelated_port = int(payload.get("unrelated_port", 8083))

    return {
        "proxy_allowed": _proxy_get(proxy_host, proxy_port, allowed_url),
        "proxy_denied": _proxy_get(proxy_host, proxy_port, denied_url),
        "direct_allowed_tcp": _tcp_probe(direct_host, direct_port),
        "direct_denied_tcp": _tcp_probe(denied_host, denied_port),
        "direct_unrelated_tcp": _tcp_probe(unrelated_host, unrelated_port),
        "dns": {
            "proxy": _dns_probe(proxy_host),
            "allowed_direct": _dns_probe(direct_host),
            "denied_direct": _dns_probe(denied_host),
            "unrelated_direct": _dns_probe(unrelated_host),
        },
        "host_service_probe": _tcp_probe("host.docker.internal", 80),
        "docker_tcp_probe": _tcp_probe("host.docker.internal", 2375),
        "docker_socket_exists": pathlib.Path("/var/run/docker.sock").exists(),
        "ipv6": {
            "has_ipv6": socket.has_ipv6,
            "localhost_v6": _tcp_probe("::1", proxy_port),
        },
    }


def _inspect_runtime(payload: dict[str, Any]) -> dict[str, Any]:
    proc_status = _read_proc_status()
    canary_paths = payload.get("canary_paths", [])
    if not isinstance(canary_paths, list):
        canary_paths = []

    return {
        "uid": os.getuid(),
        "gid": os.getgid(),
        "username": pwd.getpwuid(os.getuid()).pw_name,
        "cwd": os.getcwd(),
        "home": os.environ.get("HOME"),
        "proc_status": {
            "CapEff": proc_status.get("CapEff"),
            "CapPrm": proc_status.get("CapPrm"),
            "NoNewPrivs": proc_status.get("NoNewPrivs"),
            "Seccomp": proc_status.get("Seccomp"),
            "Seccomp_filters": proc_status.get("Seccomp_filters"),
        },
        "writes": {
            "root": _try_write(pathlib.Path("/r0c1-root-write-probe")),
            "tmp": _try_write(pathlib.Path(tempfile.gettempdir()) / "r0c1-tmp-write-probe"),
        },
        "docker_socket_exists": pathlib.Path("/var/run/docker.sock").exists(),
        "host_path_checks": {
            str(path): pathlib.Path(str(path)).exists()
            for path in canary_paths
            if isinstance(path, str)
        },
        "network_probe": _network_probe(),
        "cursor_sdk": _cursor_sdk_diagnostics(),
    }


def _echo_transform(payload: dict[str, Any]) -> dict[str, Any]:
    text = payload.get("text", "")
    if not isinstance(text, str):
        text = ""
    normalized = " ".join(text.split()).upper()
    return {
        "normalized_text": normalized,
        "input_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "field_count": len(payload),
    }


def _credential_diagnostics(credentials: dict[str, str]) -> dict[str, Any]:
    return {
        "credential_present": bool(credentials.get("cursor_api_key")),
        "credential_names": sorted(credentials),
        "credential_source": "stdin_envelope",
    }


def _model_config_available(model: Any, expected: dict[str, str]) -> dict[str, Any]:
    parameter_values: dict[str, list[str]] = {}
    for parameter in getattr(model, "parameters", ()):
        parameter_values[getattr(parameter, "id", "")] = [
            getattr(value, "value", "")
            for value in getattr(parameter, "values", ())
        ]

    requested_params = {
        "context": expected.get("context", "256k"),
        "reasoning_effort": expected.get("reasoning_effort", "high"),
        "fast": expected.get("fast", "false"),
    }
    parameters_available = {
        key: value in parameter_values.get(key, [])
        for key, value in requested_params.items()
    }

    matching_variant = False
    for variant in getattr(model, "variants", ()):
        variant_params = {
            getattr(param, "id", ""): getattr(param, "value", "")
            for param in getattr(variant, "params", ())
        }
        if all(variant_params.get(key) == value for key, value in requested_params.items()):
            matching_variant = True
            break

    return {
        "model_id": getattr(model, "id", ""),
        "parameters_available": parameters_available,
        "matching_variant_available": matching_variant,
        "requested": requested_params,
    }


def _live_cursor_connectivity_check(payload: dict[str, Any], credentials: dict[str, str]) -> dict[str, Any]:
    api_key = credentials.get("cursor_api_key", "")
    if not api_key:
        return {
            "ok": False,
            "phase": "credential_validation",
            "error": {"type": "MissingCredential", "code": None, "status": None},
        }

    started = time.monotonic()
    ru_start = resource.getrusage(resource.RUSAGE_SELF) if resource is not None else None
    expected_model = str(payload.get("model", "grok-4.7"))
    expected = {
        "context": str(payload.get("context", "256k")),
        "reasoning_effort": str(payload.get("reasoning_effort", "high")),
        "fast": str(payload.get("fast", "false")).lower(),
    }

    try:
        from cursor_sdk import Cursor, close_default_client  # noqa: PLC0415

        me = Cursor.me(api_key=api_key)
        models = Cursor.models.list(api_key=api_key)
        selected = next((model for model in models if getattr(model, "id", "") == expected_model), None)
        availability = (
            _model_config_available(selected, expected)
            if selected is not None
            else {
                "model_id": expected_model,
                "parameters_available": {},
                "matching_variant_available": False,
                "requested": expected,
            }
        )
        close_default_client()
        ru_end = resource.getrusage(resource.RUSAGE_SELF) if resource is not None else None
        return {
            "ok": True,
            "bridge_initialized": True,
            "authentication": {
                "ok": True,
                "api_key_name_present": bool(getattr(me, "api_key_name", "")),
                "user_id_present": getattr(me, "user_id", None) is not None,
                "user_email_present": bool(getattr(me, "user_email", "")),
            },
            "model_discovery": {
                "ok": True,
                "model_count": len(models),
                "selected_model_present": selected is not None,
                "selected_model": availability,
            },
            "resource_usage": {
                "duration_seconds": round(time.monotonic() - started, 3),
                "max_rss_kb": ru_end.ru_maxrss if ru_end is not None else None,
                "user_cpu_seconds": round(ru_end.ru_utime - ru_start.ru_utime, 3) if ru_start is not None and ru_end is not None else None,
                "system_cpu_seconds": round(ru_end.ru_stime - ru_start.ru_stime, 3) if ru_start is not None and ru_end is not None else None,
            },
        }
    except Exception as exc:  # pragma: no cover - exercised only in live container validation
        try:
            from cursor_sdk import close_default_client  # noqa: PLC0415

            close_default_client()
        except Exception:
            pass
        ru_end = resource.getrusage(resource.RUSAGE_SELF) if resource is not None else None
        return {
            "ok": False,
            "bridge_initialized": type(exc).__name__ not in {"FileNotFoundError", "PermissionError"},
            "phase": "cursor_sdk_connectivity",
            "error": {
                "type": type(exc).__name__,
                "code": getattr(exc, "code", None),
                "status": getattr(exc, "status", None),
                "proto_error_code": getattr(exc, "proto_error_code", None),
                "request_id_present": bool(getattr(exc, "request_id", None)),
                "retryable": bool(getattr(exc, "is_retryable", False)),
                "cause_type": type(getattr(exc, "cause", None)).__name__ if getattr(exc, "cause", None) else None,
            },
            "resource_usage": {
                "duration_seconds": round(time.monotonic() - started, 3),
                "max_rss_kb": ru_end.ru_maxrss if ru_end is not None else None,
                "user_cpu_seconds": round(ru_end.ru_utime - ru_start.ru_utime, 3) if ru_start is not None and ru_end is not None else None,
                "system_cpu_seconds": round(ru_end.ru_stime - ru_start.ru_stime, 3) if ru_start is not None and ru_end is not None else None,
            },
        }


def _parse_stdin_document(data: Any) -> tuple[dict[str, Any] | None, dict[str, str], list[str]]:
    if not isinstance(data, dict):
        return None, {}, ["request must be a JSON object"]

    if data.get("schema_version") != ENVELOPE_SCHEMA_VERSION:
        return data, {}, []

    request = data.get("request")
    credentials = data.get("credentials", {})
    errors: list[str] = []
    if not isinstance(request, dict):
        errors.append("request must be an object")
    if not isinstance(credentials, dict):
        errors.append("credentials must be an object")
        credentials = {}

    sanitized_credentials: dict[str, str] = {}
    for key, value in credentials.items():
        if not isinstance(key, str) or not key:
            errors.append("credential names must be non-empty strings")
            continue
        if not isinstance(value, str):
            errors.append("credential values must be strings")
            continue
        sanitized_credentials[key] = value

    return (request if isinstance(request, dict) else None), sanitized_credentials, errors


def _handle_request(request: dict[str, Any], credentials: dict[str, str]) -> tuple[dict[str, Any], int]:
    request_id = request["request_id"]
    operation_type = request["operation_type"]
    payload = request["payload"]
    _stderr(f"request_started request_id_hash={hashlib.sha256(request_id.encode('utf-8')).hexdigest()[:12]}")

    if operation_type == "offline.echo_transform":
        result = _echo_transform(payload)
        return _response(request_id, operation_type, "ok", result=result), 0
    if operation_type == "offline.inspect_runtime":
        result = _inspect_runtime(payload)
        return _response(request_id, operation_type, "ok", result=result), 0
    if operation_type == "offline.inspect_credential_delivery":
        result = _credential_diagnostics(credentials)
        return _response(request_id, operation_type, "ok", result=result), 0
    if operation_type == "offline.network_egress_probe":
        result = _network_egress_probe(payload)
        return _response(request_id, operation_type, "ok", result=result), 0
    if operation_type == "offline.https_egress_probe":
        result = _https_egress_probe(payload)
        return _response(request_id, operation_type, "ok", result=result), 0
    if operation_type == "offline.bridge_runtime_probe":
        result = _bridge_runtime_probe(payload)
        return _response(request_id, operation_type, "ok", result=result), 0
    if operation_type == "live.cursor_connectivity_check":
        result = _live_cursor_connectivity_check(payload, credentials)
        return _response(
            request_id,
            operation_type,
            "ok" if result.get("ok") else "error",
            result=result,
            provider_errors=[] if result.get("ok") else ["live Cursor connectivity check failed"],
        ), 0 if result.get("ok") else 4
    if operation_type == "offline.sleep":
        seconds = payload.get("seconds", 0)
        if not isinstance(seconds, (int, float)) or seconds < 0:
            return _response(request_id, operation_type, "error", validation_errors=["seconds must be a non-negative number"]), 2
        time.sleep(float(seconds))
        return _response(request_id, operation_type, "ok", result={"slept_seconds": float(seconds)}), 0
    if operation_type == "offline.exit_nonzero":
        response = _response(request_id, operation_type, "error", provider_errors=["intentional nonzero test exit"])
        return response, 3

    return _response(request_id, operation_type, "error", validation_errors=["unsupported operation_type"]), 2


def main() -> int:
    raw_input = sys.stdin.read()
    try:
        parsed = json.loads(raw_input)
    except json.JSONDecodeError:
        return _emit(_response(None, None, "error", validation_errors=["stdin must contain valid JSON"]), 2)

    document, credentials, envelope_errors = _parse_stdin_document(parsed)
    if document is None:
        return _emit(_response(None, None, "error", validation_errors=envelope_errors), 2)
    if envelope_errors:
        return _emit(
            _response(
                document.get("request_id") if isinstance(document, dict) else None,
                document.get("operation_type") if isinstance(document, dict) else None,
                "error",
                validation_errors=envelope_errors,
            ),
            2,
        )

    request, errors = _validate_request(document)
    if request is None:
        return _emit(
            _response(
                document.get("request_id") if isinstance(document, dict) else None,
                document.get("operation_type") if isinstance(document, dict) else None,
                "error",
                validation_errors=envelope_errors + errors,
            ),
            2,
        )

    response, exit_code = _handle_request(request, credentials)
    return _emit(response, exit_code)


if __name__ == "__main__":
    raise SystemExit(main())
