from __future__ import annotations

import unittest
from unittest.mock import patch

from jobfinder.daily_jobs import DailyJobRecord
from jobfinder.job_description_acquisition import (
    FetchResponse,
    JobDescriptionAcquisitionError,
    acquire_job_description,
    fetch_public_text,
    resolve_public_host,
    validate_public_url,
)


def _job(job_url: str = "https://jobs.example/posting", application_url: str = "https://jobs.example/apply") -> DailyJobRecord:
    return DailyJobRecord(
        companyName="ExampleCo",
        jobTitle="Senior Software Engineer",
        jobUrl=job_url,
        applicationUrl=application_url,
        source="Synthetic",
        location="Remote",
    )


class JobDescriptionAcquisitionTests(unittest.TestCase):
    def test_reuses_stored_discovery_description_when_available(self) -> None:
        job = _job()
        object.__setattr__(
            job,
            "description",
            "Senior Software Engineer\n\nResponsibilities include Python services. Requirements include testing.",
        )

        result = acquire_job_description(job, fetcher=lambda url: self.fail(f"unexpected fetch {url}"))  # type: ignore[arg-type]

        self.assertEqual(result.status, "complete")
        self.assertEqual(result.method, "stored_discovery_description")
        self.assertIn("Responsibilities include Python", result.description_text)

    def test_extracts_schema_org_jobposting_description(self) -> None:
        html = """
        <html><head><script type="application/ld+json">
        {"@context":"https://schema.org","@type":"JobPosting","title":"Senior Software Engineer",
         "description":"<p>Responsibilities include building backend services.</p><p>Requirements include Python and tests.</p>"}
        </script></head><body></body></html>
        """

        result = acquire_job_description(_job(), fetcher=lambda url: FetchResponse(url=url, text=html))

        self.assertEqual(result.status, "complete")
        self.assertEqual(result.method, "schema_org_jobposting")
        self.assertEqual(result.completeness, "complete")
        self.assertIn("Requirements include Python", result.description_text)

    def test_extracts_greenhouse_public_endpoint_description(self) -> None:
        job = _job(job_url="https://boards.greenhouse.io/acme/jobs/123")
        payload = '{"title":"Platform Engineer","content":"<p>Responsibilities include APIs.</p><p>Requirements include observability experience.</p>"}'

        result = acquire_job_description(job, fetcher=lambda url: FetchResponse(url=url, text=payload, content_type="application/json"))

        self.assertEqual(result.status, "complete")
        self.assertEqual(result.method, "greenhouse_public_api")
        self.assertIn("Requirements include observability", result.description_text)

    def test_extracts_lever_public_endpoint_description(self) -> None:
        job = _job(job_url="https://jobs.lever.co/acme/platform-engineer")
        payload = """
        {
          "text": "Platform Engineer",
          "descriptionPlain": "Responsibilities include platform reliability.",
          "lists": [{"text": "Requirements", "content": ["Python", "Distributed systems"]}]
        }
        """

        result = acquire_job_description(job, fetcher=lambda url: FetchResponse(url=url, text=payload, content_type="application/json"))

        self.assertEqual(result.status, "complete")
        self.assertEqual(result.method, "lever_public_api")
        self.assertIn("Distributed systems", result.description_text)

    def test_generic_html_extraction_is_marked_partial(self) -> None:
        html = """
        <main>
          <h1>Software Engineer</h1>
          <p>Responsibilities include building internal developer tools and production services.</p>
          <p>Requirements include Python, testing, observability, and collaborative software delivery experience.</p>
        </main>
        """

        result = acquire_job_description(_job(), fetcher=lambda url: FetchResponse(url=url, text=html))

        self.assertEqual(result.status, "partial")
        self.assertEqual(result.completeness, "partial")
        self.assertEqual(result.method, "html_text")
        self.assertTrue(result.warnings)

    def test_unsafe_urls_are_rejected_before_fetch(self) -> None:
        job = _job(job_url="http://127.0.0.1/private", application_url="http://localhost/apply")
        calls: list[str] = []

        result = acquire_job_description(job, fetcher=lambda url: calls.append(url) or FetchResponse(url=url, text=""))

        self.assertEqual(result.status, "unavailable")
        self.assertEqual(calls, [])
        self.assertTrue(any("not allowed" in warning for warning in result.warnings))

    def test_public_url_validator_rejects_private_destinations(self) -> None:
        for url in (
            "file:///etc/passwd",
            "https://user:secret@example.com/job",
            "http://10.0.0.1/job",
            "http://169.254.169.254/latest/meta-data",
            "https://localhost/job",
            "https://jobs.example:444/job",
        ):
            with self.subTest(url=url):
                with self.assertRaises(JobDescriptionAcquisitionError):
                    validate_public_url(url)

    def test_hostname_resolution_rejects_private_ipv4_and_ipv6(self) -> None:
        records = [
            (None, None, None, "", ("10.0.0.5", 443)),
            (None, None, None, "", ("fd00::1", 443)),
        ]
        with patch("jobfinder.job_description_acquisition.socket.getaddrinfo", return_value=records):
            with self.assertRaisesRegex(JobDescriptionAcquisitionError, "non-public"):
                resolve_public_host("jobs.example", 443)

    def test_redirect_destination_is_validated_before_following(self) -> None:
        calls: list[str] = []

        def fake_open(url: str, *, timeout_seconds: int) -> "_FakeResponse":
            calls.append(url)
            return _FakeResponse(302, {"location": "http://127.0.0.1/private"}, [b""])

        with patch("jobfinder.job_description_acquisition._open_public_http_response", side_effect=fake_open):
            with self.assertRaisesRegex(JobDescriptionAcquisitionError, "not allowed"):
                fetch_public_text("https://jobs.example/posting")

        self.assertEqual(calls, ["https://jobs.example/posting"])

    def test_redirect_count_is_bounded(self) -> None:
        calls: list[str] = []

        def fake_open(url: str, *, timeout_seconds: int) -> "_FakeResponse":
            calls.append(url)
            return _FakeResponse(302, {"location": "/next"}, [b""])

        with patch("jobfinder.job_description_acquisition._open_public_http_response", side_effect=fake_open):
            with self.assertRaisesRegex(JobDescriptionAcquisitionError, "Redirect limit"):
                fetch_public_text("https://jobs.example/posting")

        self.assertEqual(len(calls), 6)

    def test_response_size_limit_is_enforced_while_reading(self) -> None:
        with patch(
            "jobfinder.job_description_acquisition._open_public_http_response",
            return_value=_FakeResponse(200, {"content-type": "text/html"}, [b"12345", b"678901"]),
        ):
            with self.assertRaisesRegex(JobDescriptionAcquisitionError, "size limit"):
                fetch_public_text("https://jobs.example/posting", max_bytes=10)

    def test_unsupported_content_type_is_rejected(self) -> None:
        with patch(
            "jobfinder.job_description_acquisition._open_public_http_response",
            return_value=_FakeResponse(200, {"content-type": "application/octet-stream"}, [b"not html"]),
        ):
            with self.assertRaisesRegex(JobDescriptionAcquisitionError, "content type"):
                fetch_public_text("https://jobs.example/posting")


class _FakeHeaders(dict[str, str]):
    def get(self, key: str, default: str | None = None) -> str | None:
        return super().get(key.lower(), default)


class _FakeResponse:
    def __init__(self, status: int, headers: dict[str, str], chunks: list[bytes]) -> None:
        self.status = status
        self.headers = _FakeHeaders({key.lower(): value for key, value in headers.items()})
        self._chunks = chunks

    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:  # type: ignore[no-untyped-def]
        return None

    def read(self, size: int = -1) -> bytes:
        if not self._chunks:
            return b""
        return self._chunks.pop(0)


if __name__ == "__main__":
    unittest.main()
