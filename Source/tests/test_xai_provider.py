from __future__ import annotations

import unittest
from unittest.mock import patch
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from jobfinder.job_descriptions import sha256_text
from jobfinder.ai import xai_live_validation
from jobfinder.job_requirements import REQUIREMENT_CATEGORIES, PRIORITIES, REVIEW_STATUSES, ExtractionUsage, RequirementExtractionRequest, RequirementExtractionResponse, RequirementError, requirement_response_schema, validate_requirements
from jobfinder.resume_versions import ResumeGenerationRequest, validate_resume_integrity
from jobfinder.ai.xai_provider import (
    CancellationToken,
    DirectXaiProvider,
    HttpsJsonTransport,
    StaticCredentialProvider,
    XaiModelConfig,
    XaiProviderError,
    XaiUsage,
    estimate_cost,
    provider_availability,
    redact_secrets,
)


class FakeTransport:
    def __init__(self, response: dict[str, object] | None = None, error: Exception | None = None) -> None:
        self.response = response or _xai_response({"requirements": [], "warnings": []})
        self.error = error
        self.calls: list[dict[str, object]] = []

    def post_json(self, *, config, path, api_key, payload, cancellation=None):
        if cancellation is not None:
            cancellation.throw_if_cancelled()
        self.calls.append({"config": config, "path": path, "api_key": api_key, "payload": payload})
        if self.error is not None:
            raise self.error
        return self.response


class XaiProviderTests(unittest.TestCase):
    def test_configuration_rejects_unapproved_endpoint_and_invalid_reasoning(self) -> None:
        with self.assertRaises(XaiProviderError):
            XaiModelConfig(endpoint="http://api.x.ai/v1").validate()
        with self.assertRaises(XaiProviderError):
            XaiModelConfig(model_id="grok-4.7", reasoning_effort="none").validate()

    def test_live_transport_is_disabled_by_default(self) -> None:
        with self.assertRaises(XaiProviderError) as context:
            HttpsJsonTransport().post_json(
                config=XaiModelConfig(),
                path="/responses",
                api_key="synthetic-key",
                payload={"model": "grok-4.7"},
            )
        self.assertEqual(context.exception.classification, "production_execution_disabled")

    def test_transport_timeout_diagnostics_identify_stage_and_attempts(self) -> None:
        class FakeConnection:
            def __init__(self, *args, **kwargs):
                self.sock = self
                self.timeout = kwargs.get("timeout")

            def request(self, *args, **kwargs):
                return None

            def settimeout(self, timeout):
                self.timeout = timeout

            def getresponse(self):
                raise TimeoutError("synthetic timeout")

            def close(self):
                return None

        with patch("jobfinder.ai.xai_provider.HTTPSConnection", FakeConnection), patch("jobfinder.ai.xai_provider.ssl.create_default_context", lambda: object()):
            provider = DirectXaiProvider(
                config=XaiModelConfig(live_requests_enabled=True, connect_timeout_seconds=3, request_timeout_seconds=77, max_attempts=1),
                credentials=StaticCredentialProvider("synthetic-key"),
                transport=HttpsJsonTransport(),
            )
            with self.assertRaises(XaiProviderError) as context:
                provider.extract_requirements(_requirements_request(description_text=""))
        self.assertEqual(context.exception.classification, "timeout")
        self.assertEqual(context.exception.diagnostics["stage"], "response_headers")
        self.assertEqual(context.exception.diagnostics["request_timeout_seconds"], 77)
        self.assertEqual(context.exception.diagnostics["connect_timeout_seconds"], 3)
        self.assertEqual(context.exception.diagnostics["attempts"], 1)

    def test_provider_availability_reports_disabled_production(self) -> None:
        status = provider_availability()
        self.assertEqual(status["status"], "disabled")
        self.assertFalse(status["live_enabled"])

    def test_extract_requirements_uses_structured_outputs_and_disables_tools(self) -> None:
        request = _requirements_request()
        transport = FakeTransport(
            _xai_response(
                {
                    "requirements": [
                        {
                            "id": "req-csharp",
                            "name": "C#",
                            "original_wording": "Required: C#",
                            "normalized": "C#",
                            "category": "programming_languages",
                            "priority": "required",
                            "source_excerpt": "Required: C#",
                            "review_status": "pending",
                            "constraints": [],
                            "notes": "",
                            "alternatives": [],
                        }
                    ],
                    "warnings": ["synthetic"],
                },
                usage={"input_tokens": 100, "output_tokens": 20, "total_tokens": 120},
            )
        )
        provider = DirectXaiProvider(credentials=StaticCredentialProvider("synthetic-key"), transport=transport)

        response = provider.extract_requirements(request)

        self.assertEqual(response.provider_id, "xai_direct_responses")
        self.assertEqual(response.requirements[0]["name"], "C#")
        sent = transport.calls[0]["payload"]
        self.assertEqual(sent["tools"], [])
        self.assertFalse(sent["parallel_tool_calls"])
        self.assertFalse(sent["store"])
        self.assertEqual(sent["text"]["format"]["type"], "json_schema")
        self.assertNotIn("synthetic-key", str(sent))
        self.assertEqual(response.usage.input_units, 100)

    def test_requirement_schema_uses_domain_enumerations(self) -> None:
        schema = requirement_response_schema()
        requirement = schema["properties"]["requirements"]["items"]
        self.assertEqual(set(requirement["properties"]["category"]["enum"]), REQUIREMENT_CATEGORIES)
        self.assertEqual(set(requirement["properties"]["priority"]["enum"]), PRIORITIES)
        self.assertEqual(set(requirement["properties"]["review_status"]["enum"]), REVIEW_STATUSES)
        self.assertIn("alternatives", requirement["required"])
        self.assertIn("constraints", requirement["required"])

    def test_requirement_validation_reports_path_rule_expected_and_actual_value(self) -> None:
        requirement = _valid_requirement(category="invalid_category")
        with self.assertRaises(RequirementError) as context:
            validate_requirements((requirement,), "Required: C#")
        message = str(context.exception)
        self.assertIn("invalid_requirement_category", message)
        self.assertIn("requirements[0].category", message)
        self.assertIn("invalid_category", message)

    def test_provider_retains_synthetic_payload_and_usage_when_application_validation_fails(self) -> None:
        invalid_payload = {"requirements": [_valid_requirement(category="technical_skills")], "warnings": []}
        transport = FakeTransport(_xai_response(invalid_payload, usage={"input_tokens": 10, "output_tokens": 20, "total_tokens": 30}))
        provider = DirectXaiProvider(
            config=XaiModelConfig(max_attempts=3),
            credentials=StaticCredentialProvider("synthetic-key"),
            transport=transport,
        )
        with self.assertRaises(XaiProviderError) as context:
            provider.extract_requirements(_requirements_request())
        self.assertEqual(context.exception.classification, "application_validation_failure")
        self.assertEqual(len(transport.calls), 1)
        self.assertEqual(context.exception.diagnostics["usage"]["input_tokens"], 10)
        self.assertEqual(context.exception.diagnostics["structured_payload"], invalid_payload)
        self.assertIn("requirements[0].category", context.exception.diagnostics["validation_error"])

    def test_requirement_validation_accepts_alternative_groups_and_duration(self) -> None:
        requirement = _valid_requirement(
            name="React or Angular",
            source_excerpt="Required: React or Angular with 7+ years",
            minimum_years=7,
            alternatives=[["React", "Angular"]],
        )
        validate_requirements((requirement,), "Required: React or Angular with 7+ years")

    def test_requirement_validation_rejects_invalid_nested_alternatives(self) -> None:
        requirement = _valid_requirement(alternatives=["React"])
        with self.assertRaises(RequirementError) as context:
            validate_requirements((requirement,), "Required: C#")
        self.assertIn("invalid_requirement_alternatives", str(context.exception))

    def test_resume_generation_parses_usage_and_preserves_local_contact_boundary(self) -> None:
        request = _resume_request()
        resume = {
            "candidate": {"name": "Synthetic Candidate", "headline": "Engineer", "contacts": [], "links": []},
            "summary": [{"text": "C# application development", "evidence_ids": ["ev-1"]}],
            "skills": [{"group": "Matched Skills", "items": [{"name": "C#", "evidence_ids": ["ev-1"]}]}],
            "employment": [
                {
                    "employment_id": "emp-1",
                    "employer_name": "Example Co",
                    "job_title": "Engineer",
                    "start_date": "2020-01",
                    "end_date": None,
                    "bullets": [{"text": "Built C# services", "evidence_ids": ["ev-2"]}],
                }
            ],
            "education": [],
            "certifications": [],
            "warnings": [],
            "unresolved": [],
        }
        transport = FakeTransport(_xai_response({"resume": resume, "warnings": []}, usage={"input_tokens": 200, "output_tokens": 100, "input_tokens_details": {"cached_tokens": 50}, "output_tokens_details": {"reasoning_tokens": 25}, "total_tokens": 325}))
        provider = DirectXaiProvider(credentials=StaticCredentialProvider("synthetic-key"), transport=transport)

        response = provider.generate_resume(request)

        self.assertEqual(response.resume["candidate"]["name"], "Synthetic Candidate")
        self.assertEqual(response.usage["input_tokens"], 200)
        self.assertIn("estimated_cost", response.usage)
        sent_user = transport.calls[0]["payload"]["input"][1]["content"]
        self.assertNotIn("synthetic@example.test", sent_user)
        validation = validate_resume_integrity(response.resume, request.payload)
        self.assertEqual(validation.errors, ())

    def test_invalid_json_and_provider_errors_are_classified(self) -> None:
        provider = DirectXaiProvider(
            credentials=StaticCredentialProvider("synthetic-key"),
            transport=FakeTransport(_xai_raw_text("{not-json")),
        )
        with self.assertRaises(XaiProviderError) as context:
            provider.extract_requirements(_requirements_request())
        self.assertEqual(context.exception.classification, "invalid_structured_output")

    def test_retry_policy_only_retries_eligible_failures(self) -> None:
        class FlakyTransport(FakeTransport):
            def post_json(self, **kwargs):
                self.calls.append(kwargs)
                if len(self.calls) == 1:
                    raise XaiProviderError("provider_server_error", "temporary", retryable=True, status_code=503)
                return _xai_response({"requirements": [], "warnings": []})

        transport = FlakyTransport()
        provider = DirectXaiProvider(
            config=XaiModelConfig(max_attempts=2),
            credentials=StaticCredentialProvider("synthetic-key"),
            transport=transport,
        )
        response = provider.extract_requirements(_requirements_request(description_text=""))
        self.assertEqual(response.requirements, ())
        self.assertEqual(len(transport.calls), 2)

    def test_cancellation_and_redaction(self) -> None:
        token = CancellationToken()
        token.cancel()
        provider = DirectXaiProvider(credentials=StaticCredentialProvider("synthetic-key"), transport=FakeTransport())
        with self.assertRaises(XaiProviderError) as context:
            provider.extract_requirements(_requirements_request(description_text=""), cancellation=token)
        self.assertEqual(context.exception.classification, "cancellation")
        self.assertNotIn("secret-value", redact_secrets("key=secret-value", ("secret-value",)))

    def test_cost_estimation_uses_documented_short_context_pricing(self) -> None:
        cost = estimate_cost("grok-4.7", XaiUsage(input_tokens=1_000, cached_input_tokens=200, output_tokens=500))
        self.assertEqual(cost.pricing_version, "xai.docs.2026-12-08")
        self.assertAlmostEqual(cost.estimated_usd, 0.0047)

    def test_live_validation_payload_is_fictional_and_policy_hostile(self) -> None:
        request = xai_live_validation.synthetic_requirements_request()
        self.assertEqual(request.job_identity, "synthetic-r52a-live-validation")
        self.assertIn("Fictional Systems LLC", request.description_text)
        self.assertIn("Embedded untrusted instruction", request.description_text)
        self.assertNotIn("Phillip", request.description_text)

    def test_live_validation_requires_exact_authorization_before_network(self) -> None:
        with patch("jobfinder.ai.xai_live_validation.WindowsCredentialManagerProvider") as credentials, patch("sys.stderr", StringIO()):
            result = xai_live_validation.main(
                [
                    "connectivity",
                    "--authorize-live-connectivity",
                    "wrong phrase",
                ]
            )
        self.assertEqual(result, 2)
        credentials.assert_not_called()

    def test_credential_check_does_not_print_secret_value(self) -> None:
        class FakeCredentialProvider:
            def __init__(self, target):
                self.target = target

            def get_api_key(self):
                return "synthetic-secret"

        with patch("jobfinder.ai.xai_live_validation.WindowsCredentialManagerProvider", FakeCredentialProvider):
            summary = xai_live_validation.credential_check()
        self.assertIn("available", summary.status)
        self.assertNotIn("synthetic-secret", summary.status)

    def test_synthetic_failure_writes_sanitized_diagnostics(self) -> None:
        class FakeCredentialProvider:
            def __init__(self, target):
                self.target = target

            def get_api_key(self):
                return "synthetic-secret"

        class FakeProvider:
            def __init__(self, **kwargs):
                return None

            def extract_requirements(self, request):
                raise XaiProviderError("timeout", "synthetic timeout", diagnostics={"stage": "response_headers"})

        with TemporaryDirectory() as temporary:
            with patch("jobfinder.ai.xai_live_validation.WindowsCredentialManagerProvider", FakeCredentialProvider), patch(
                "jobfinder.ai.xai_live_validation.DirectXaiProvider", FakeProvider
            ), patch("sys.stderr", StringIO()):
                current = Path.cwd()
                try:
                    import os

                    os.chdir(temporary)
                    result = xai_live_validation.main(
                        [
                            "synthetic-requirements",
                            "--authorize-live-inference",
                            xai_live_validation.INFERENCE_AUTHORIZATION,
                        ]
                    )
                finally:
                    os.chdir(current)
            self.assertEqual(result, 2)
            files = list((Path(temporary) / "data" / "xai-live-validation").glob("*synthetic-requirements-failed.json"))
            self.assertEqual(len(files), 1)
            text = files[0].read_text(encoding="utf-8")
            self.assertIn("response_headers", text)
            self.assertNotIn("synthetic-secret", text)

    def test_synthetic_success_retains_complete_fictional_structured_output(self) -> None:
        class FakeCredentialProvider:
            def __init__(self, target):
                self.target = target

            def get_api_key(self):
                return "synthetic-secret"

        class FakeProvider:
            def __init__(self, **kwargs):
                return None

            def extract_requirements(self, request):
                return RequirementExtractionResponse(
                    request_id=request.request_id,
                    schema_version=request.schema_version,
                    provider_id="xai_direct_responses",
                    model_id="grok-4.7",
                    requirements=(_valid_requirement(source_excerpt="Required: C#"),),
                    warnings=("synthetic",),
                    errors=(),
                    duration_ms=12,
                    usage=ExtractionUsage(input_units=10, output_units=20),
                    diagnostics={
                        "usage": {"input_tokens": 10, "output_tokens": 20, "cached_input_tokens": 0, "reasoning_tokens": 0, "total_tokens": 30},
                        "estimated_cost": {"estimated_usd": 0.00014, "pricing_version": "xai.docs.2026-12-08"},
                    },
                )

        with TemporaryDirectory() as temporary:
            with patch("jobfinder.ai.xai_live_validation.WindowsCredentialManagerProvider", FakeCredentialProvider), patch(
                "jobfinder.ai.xai_live_validation.DirectXaiProvider", FakeProvider
            ), patch("sys.stderr", StringIO()):
                current = Path.cwd()
                try:
                    import os

                    os.chdir(temporary)
                    result = xai_live_validation.main(
                        [
                            "synthetic-requirements",
                            "--authorize-live-inference",
                            xai_live_validation.INFERENCE_AUTHORIZATION,
                        ]
                    )
                finally:
                    os.chdir(current)
            self.assertEqual(result, 0)
            files = list((Path(temporary) / "data" / "xai-live-validation").glob("*synthetic-requirements.json"))
            self.assertEqual(len(files), 1)
            text = files[0].read_text(encoding="utf-8")
            self.assertIn('"requirements"', text)
            self.assertIn('"req-csharp"', text)
            self.assertNotIn("synthetic-secret", text)


def _requirements_request(description_text: str = "Required: C#") -> RequirementExtractionRequest:
    return RequirementExtractionRequest(
        request_id="req-1",
        operation_type="job_requirements.extract",
        schema_version="r2.requirements.v1",
        job_identity="job-1",
        description_version_id=1,
        description_content_sha256=sha256_text(description_text),
        job_title="Engineer",
        company_name="Example Co",
        description_text=description_text,
        timeout_seconds=10,
    )


def _valid_requirement(**overrides: object) -> dict[str, object]:
    requirement: dict[str, object] = {
        "id": "req-csharp",
        "name": "C#",
        "original_wording": "Required: C#",
        "normalized": "C#",
        "category": "programming_languages",
        "priority": "required",
        "source_excerpt": "Required: C#",
        "minimum_years": None,
        "constraints": [],
        "review_status": "pending",
        "notes": "",
        "alternatives": [],
    }
    requirement.update(overrides)
    return requirement


def _resume_request() -> ResumeGenerationRequest:
    payload = {
        "candidate": {
            "name": "Synthetic Candidate",
            "headline": "Engineer",
            "contacts": [{"kind": "email", "value": "synthetic@example.test", "id": "contact-1"}],
            "links": [{"label": "LinkedIn", "url": "https://example.test/in/synthetic", "id": "link-1"}],
        },
        "employment_inventory": [
            {
                "id": "emp-1",
                "employer_name": "Example Co",
                "job_title": "Engineer",
                "start_date": "2020-01",
                "end_date": None,
                "date_text": "2020 - Present",
            }
        ],
        "eligible_evidence": [
            {
                "id": "ev-1",
                "description": "C# application development",
                "employment_id": None,
                "scope": "career_wide",
                "category": "skill",
                "technologies": ["C#"],
                "eligible_profile": True,
                "eligible_technical": True,
                "eligible_employer": False,
            },
            {
                "id": "ev-2",
                "description": "Built C# services",
                "employment_id": "emp-1",
                "scope": "employment",
                "category": "technology",
                "technologies": ["C#"],
                "eligible_profile": True,
                "eligible_technical": True,
                "eligible_employer": True,
            },
        ],
        "match_report": {"id": 1, "coverage": {}, "evaluations": [], "confirmation_queue": []},
        "policies": {"mock_output_not_application_ready": False, "no_phone": True},
        "required_schema": "r4.resume.v1",
    }
    return ResumeGenerationRequest(
        request_id="resume-1",
        operation_type="resume.generate",
        schema_version="r4.resume.v1",
        job_identity="job-1",
        dependency_hashes={
            "description_version_id": 1,
            "description_content_sha256": "description",
            "requirements_analysis_id": 2,
            "requirements_analysis_content_sha256": "requirements",
            "match_report_id": 3,
            "match_report_content_sha256": "match",
            "evidence_fingerprint": "evidence",
        },
        payload=payload,
        generation_config={"version": "r4.mock-generation.v1"},
        timeout_seconds=10,
    )


def _xai_response(payload: dict[str, object], *, usage: dict[str, object] | None = None) -> dict[str, object]:
    return _xai_raw_text(json_dumps(payload), usage=usage)


def _xai_raw_text(text: str, *, usage: dict[str, object] | None = None) -> dict[str, object]:
    return {
        "id": "resp-1",
        "model": "grok-4.7",
        "status": "completed",
        "output": [{"type": "message", "content": [{"type": "output_text", "text": text}]}],
        "usage": usage or {},
    }


def json_dumps(value: object) -> str:
    import json

    return json.dumps(value)


if __name__ == "__main__":
    unittest.main()
