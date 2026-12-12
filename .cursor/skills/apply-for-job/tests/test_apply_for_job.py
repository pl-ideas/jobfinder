from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import workflow  # noqa: E402
from pdf_resume import extract_pdf_pages, render_resume_pdf, validate_resume_pdf  # noqa: E402
from workflow import DuplicateApplicationError, WorkflowError  # noqa: E402

REPO = Path(__file__).resolve().parents[4]
FIXTURES = Path(__file__).resolve().parent / "fixtures"
JOB_TEXT = (FIXTURES / "synthetic-job.txt").read_text(encoding="utf-8")
RESUME_TEXT = (FIXTURES / "synthetic-resume.md").read_text(encoding="utf-8")


class NamingTests(unittest.TestCase):
    def test_url_validation(self) -> None:
        self.assertEqual(
            workflow.canonical_url("HTTPS://Jobs.Example.com:443/roles/one/"),
            "https://jobs.example.com/roles/one",
        )
        for value in ("", "   ", "ftp://example.com/job", "https://", "javascript:alert(1)", "https://user:pass@example.com/job"):
            with self.assertRaises(WorkflowError):
                workflow.validate_job_url(value)

    def test_job_title_normalization_is_windows_safe(self) -> None:
        self.assertEqual(
            workflow.normalize_job_name("Senior Software Engineer"),
            "senior-software-engineer",
        )
        self.assertEqual(workflow.normalize_job_name("C# / .NET Engineer"), "c-net-engineer")
        self.assertEqual(workflow.normalize_job_name("..\\\\..\\\\Windows"), "windows")
        self.assertEqual(workflow.normalize_job_name("foo/../../secret"), "foo-secret")
        self.assertEqual(workflow.normalize_job_name("CON"), "job-con")
        self.assertEqual(workflow.normalize_job_name('senior: "staff" engineer'), "senior-staff-engineer")
        self.assertLessEqual(len(workflow.normalize_job_name("role " * 40)), 60)
        for value in ("", "   ", "***"):
            with self.assertRaises(WorkflowError):
                workflow.normalize_job_name(value)
        slug = workflow.normalize_job_name("Senior Software Engineer")
        self.assertNotIn("/", slug)
        self.assertNotIn("\\", slug)
        self.assertNotIn("..", slug)

    def test_application_id_and_pdf_name(self) -> None:
        application_id = workflow.new_application_id()
        self.assertRegex(application_id, r"^[0-9a-f]{8}$")
        self.assertEqual(
            workflow.resume_pdf_name("a8f42c91"),
            "phillip-lundquist-a8f42c91.pdf",
        )
        with self.assertRaises(WorkflowError):
            workflow.resume_pdf_name("../a8f42c91")


class ApplicationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self._temp_dir())
        self.jobs = self.root / "Jobs Applied"
        self.jobs.mkdir()
        docs = self.root / "Documentation"
        docs.mkdir()
        (docs / "current-resume.md").write_text("Synthetic default resume.\n" + ("Experience line.\n" * 20), encoding="utf-8")

    def _temp_dir(self) -> str:
        import tempfile

        self.addCleanup(lambda: None)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        return directory.name

    def _init(self, title: str = "Platform Engineer", url: str = "https://jobs.example.com/platform", **kwargs: object) -> Path:
        return workflow.init_application(
            self.jobs,
            job_title=title,
            original_posting_url=url,
            description=JOB_TEXT,
            retrieved_on="2026-11-30",
            repo_root=self.root,
            **kwargs,
        )

    def _write_resume(self, folder: Path, text: str = RESUME_TEXT) -> None:
        workflow.write_text(folder / "resume.md", text, self.root)
        workflow.mark_resume_generated(folder, self.root)

    def _ready_for_approval(self, folder: Path) -> None:
        self._write_resume(folder)
        workflow.render_application_pdf(folder, self.root)

    def test_invalid_description_creates_no_folder(self) -> None:
        with self.assertRaises(WorkflowError):
            workflow.init_application(
                self.jobs,
                job_title="Platform Engineer",
                original_posting_url="notaurl",
                description=JOB_TEXT,
                retrieved_on="2026-11-30",
                repo_root=self.root,
            )
        with self.assertRaises(WorkflowError):
            workflow.init_application(
                self.jobs,
                job_title="Platform Engineer",
                original_posting_url="https://jobs.example.com/platform",
                description="too short",
                retrieved_on="2026-11-30",
                repo_root=self.root,
            )
        self.assertEqual(list(self.jobs.iterdir()), [])

    def test_duplicate_detection_and_collision(self) -> None:
        with patch("workflow.new_application_id", return_value="a8f42c91"):
            first = self._init(employer="Example Systems", job_requisition_id="REQ-1")
        self.assertTrue(first.name.endswith("-a8f42c91"))
        matches = workflow.find_duplicates(
            self.jobs,
            original_posting_url="https://jobs.example.com/platform/",
            employer="example systems",
            job_requisition_id="req-1",
            job_title="Platform Engineer",
        )
        self.assertEqual(matches[0]["application_id"], "a8f42c91")
        with self.assertRaises(DuplicateApplicationError):
            self._init(employer="Example Systems", job_requisition_id="REQ-9")
        with patch("workflow.new_application_id", side_effect=["a8f42c91", "bbccddee"]):
            second = self._init(authorize_duplicate=True, employer="Other Org")
        self.assertTrue(second.name.endswith("-bbccddee"))
        self.assertNotEqual(workflow.load_details(first)["application_id"], workflow.load_details(second)["application_id"])

    def test_metadata_round_trip_uses_null_for_unknowns(self) -> None:
        folder = self._init()
        details = workflow.load_details(folder)
        self.assertIsNone(details["employer"])
        self.assertIsNone(details["compensation"])
        self.assertIsNone(details["confirmation_reference"])
        self.assertEqual(details["state"], "job_retrieved")
        description = (folder / "job-description.md").read_text(encoding="utf-8")
        self.assertIn("## Retrieved job description", description)
        self.assertIn("Example Systems is hiring", description)
        workflow.update_fields(folder, {"employer": "Example Systems", "compensation": None})
        reloaded = json.loads((folder / "job-details.json").read_text(encoding="utf-8"))
        self.assertEqual(reloaded["employer"], "Example Systems")
        self.assertIsNone(reloaded["compensation"])

    def test_state_transitions_and_recovery(self) -> None:
        folder = self._init()
        with self.assertRaises(WorkflowError):
            workflow.transition(folder, "resume_approved")
        with self.assertRaises(WorkflowError):
            workflow.transition(folder, "submitted")
        workflow.block_application(folder, "Login is required.")
        reloaded = workflow.load_details(folder)
        self.assertEqual(reloaded["state"], "blocked")
        self.assertEqual(reloaded["blocked_from_state"], "job_retrieved")
        workflow.resume_blocked(folder)
        self.assertEqual(workflow.load_details(folder)["state"], "job_retrieved")

    def test_resume_source_is_not_modified(self) -> None:
        master = REPO / "Documentation" / "current-resume.md"
        before = master.read_bytes()
        folder = self._init()
        recorded = workflow.record_source_resume(folder, REPO)
        self.assertEqual(recorded["resume_source_sha256"], workflow.sha256_bytes(before))
        self.assertEqual(master.read_bytes(), before)
        with self.assertRaises(WorkflowError):
            workflow.write_text(master, "replacement", REPO)
        self.assertEqual(master.read_bytes(), before)
        with self.assertRaises(WorkflowError):
            workflow.write_text(self.root / "data" / "jobfinder.sqlite3", "nope", self.root)

    def test_pdf_generation_validation_and_filename(self) -> None:
        folder = self._init()
        self._ready_for_approval(folder)
        details = workflow.load_details(folder)
        pdf_name = workflow.resume_pdf_name(str(details["application_id"]))
        pdf_path = folder / pdf_name
        self.assertEqual(details["generated_pdf_path"], pdf_name)
        self.assertEqual(details["generated_pdf_sha256"], workflow.sha256_file(pdf_path))
        self.assertEqual(details["state"], "awaiting_resume_approval")
        pages = extract_pdf_pages(pdf_path.read_bytes())
        text = "\n".join(pages)
        self.assertIn("Example Systems", text)
        self.assertIn("Platform Engineer", text)
        self.assertIn("Jan 2020", text)
        self.assertIn("Mar 2022", text)
        self.assertTrue(all(page.strip() for page in pages))

    def test_long_resume_has_no_blank_page(self) -> None:
        bullets = "\n".join(f"* Maintained service number {index} for the operations report." for index in range(80))
        markdown = RESUME_TEXT + "\n" + bullets + "\n"
        pdf = render_resume_pdf(markdown)
        pages = validate_resume_pdf(pdf, markdown)
        self.assertGreater(len(pages), 1)
        self.assertTrue(all(page.strip() for page in pages))

    def test_resume_approval_gate_and_invalidation(self) -> None:
        folder = self._init()
        self._ready_for_approval(folder)
        with self.assertRaises(WorkflowError):
            workflow.transition(folder, "application_in_progress")
        with self.assertRaises(WorkflowError):
            workflow.approve_resume(folder, "yes")
        approved = workflow.approve_resume(folder, "I approve this generated resume.")
        self.assertEqual(approved["state"], "resume_approved")
        self.assertEqual(approved["approved_pdf_sha256"], approved["generated_pdf_sha256"])
        workflow.transition(folder, "application_in_progress")
        revised = RESUME_TEXT.replace("daily status report", "weekly status report")
        workflow.write_text(folder / "resume.md", revised, self.root)
        changed = workflow.mark_resume_generated(folder, self.root)
        self.assertEqual(changed["resume_approval_status"], "invalidated")
        self.assertIsNone(changed["resume_approval_timestamp"])
        rendered = workflow.render_application_pdf(folder, self.root)
        self.assertEqual(rendered["state"], "awaiting_resume_approval")
        self.assertNotEqual(rendered["generated_pdf_sha256"], approved["approved_pdf_sha256"])
        with self.assertRaises(WorkflowError):
            workflow.transition(folder, "application_in_progress")

    def test_submission_gate_and_interrupted_reload(self) -> None:
        folder = self._init()
        self._ready_for_approval(folder)
        workflow.approve_resume(folder, "I approve this generated resume.")
        workflow.transition(folder, "application_in_progress")
        workflow.write_text(folder / "application.md", "Question: Why?\n\nAnswer: I write status reports.\n", self.root)
        workflow.transition(folder, "awaiting_user_input")
        self.assertEqual(workflow.load_details(folder)["state"], "awaiting_user_input")
        workflow.transition(folder, "application_in_progress")
        workflow.transition(folder, "awaiting_submission_approval")
        with self.assertRaises(WorkflowError):
            workflow.record_submission(folder, verified=True, confirmation_message="Received")
        workflow.approve_submission(folder, "I authorize submission of this application.")
        workflow.write_text(folder / "application.md", "Question: Why?\n\nAnswer: Revised answer.\n", self.root)
        workflow.note_application_changed(folder)
        with self.assertRaises(WorkflowError):
            workflow.record_submission(folder, verified=True, confirmation_message="Received")
        reloaded = workflow.load_details(folder)
        self.assertNotEqual(reloaded["submission_approval_status"], "approved")
        self.assertEqual(reloaded["state"], "awaiting_submission_approval")
        workflow.approve_submission(folder, "I authorize submission of this application.")
        recorded = workflow.record_submission(
            folder,
            verified=True,
            confirmation_reference="SYNTHETIC-CONFIRMATION-1001",
            confirmation_message="Synthetic confirmation page displayed the reference.",
        )
        self.assertEqual(recorded["state"], "submitted")
        with self.assertRaises(WorkflowError):
            workflow.record_submission(folder, verified=True, confirmation_message="Again")

    def test_unverified_submission_is_not_retried(self) -> None:
        folder = self._init()
        self._ready_for_approval(folder)
        workflow.approve_resume(folder, "I approve this generated resume.")
        workflow.transition(folder, "application_in_progress")
        workflow.write_text(folder / "application.md", "Draft answers.\n", self.root)
        workflow.transition(folder, "awaiting_submission_approval")
        workflow.approve_submission(folder, "I authorize submission of this application.")
        details = workflow.record_submission(folder, verified=False)
        self.assertEqual(details["state"], "submission_unverified")
        self.assertIsNone(details["confirmation_reference"])
        with self.assertRaises(WorkflowError):
            workflow.record_submission(folder, verified=True, confirmation_message="Later confirmation")

    def test_credentials_are_rejected(self) -> None:
        folder = self._init()
        details = workflow.load_details(folder)
        details["password"] = "secret"
        with self.assertRaises(WorkflowError):
            workflow.save_details(folder, details)
        stored = (folder / "job-details.json").read_text(encoding="utf-8")
        self.assertNotIn("secret", stored)

    def test_gitignore_excludes_application_artifacts(self) -> None:
        ignore = (REPO / ".gitignore").read_text(encoding="utf-8")
        self.assertIn("/Jobs Applied/", ignore)
        probe = "Jobs Applied/platform-engineer-a8f42c91/phillip-lundquist-a8f42c91.pdf"
        completed = subprocess.run(
            ["git", "check-ignore", "-q", "--", probe],
            cwd=REPO,
            check=False,
        )
        self.assertEqual(completed.returncode, 0)

    def test_cli_status(self) -> None:
        folder = self._init()
        result = subprocess.run(
            [sys.executable, str(SCRIPTS / "apply_for_job.py"), "status", "--application", str(folder)],
            cwd=REPO,
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["state"], "job_retrieved")
        self.assertIn("current-resume.md", payload["next_action"])


if __name__ == "__main__":
    unittest.main()
