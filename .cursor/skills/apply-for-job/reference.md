# Apply-for-job reference

## Lifecycle

| State | Meaning | Next command |
| --- | --- | --- |
| `job_retrieved` | Posting saved. Default resume not yet tailored. | Write `resume.md`, then `mark-resume-generated`. |
| `resume_generated` | Markdown resume exists. PDF not yet current. | `render-pdf`. |
| `awaiting_resume_approval` | PDF validated. Work stops. | `approve-resume` after an explicit user approval. |
| `resume_approved` | Approval matches the current PDF hash. | `transition --state application_in_progress`. |
| `application_in_progress` | Form work is allowed. | Continue, or `awaiting_user_input`, or `awaiting_submission_approval`. |
| `awaiting_user_input` | A required answer is missing. | Return to `application_in_progress` after the user answers. |
| `awaiting_submission_approval` | Form is ready. Work stops before submit. | `approve-submission`, then `record-submission`. |
| `submitted` | Confirmation was visible. | Stop. Do not submit again. |
| `submission_unverified` | Submit was attempted without confirmation. | Stop. Do not retry automatically. |
| `blocked` | Manual action or a failed dependency. | `resume-blocked` after the user clears it. |
| `cancelled` | The user stopped the application. | Stop. |

`resume_approved`, `submitted`, and `submission_unverified` are set only by `approve-resume` and `record-submission`. `transition` cannot skip into them.

## Artifacts

```text
Jobs Applied/<job-name>-<application-id>/
├── job-description.md
├── job-details.json
├── resume.md
├── resume-review.md
├── phillip-lundquist-<application-id>.pdf
└── application.md
```

`job-description.md` contains the employer, position, original URL, retrieval date, and the retrieved posting under `## Retrieved job description`. Analysis does not go in that section.

`resume-review.md` uses these headings:

- Qualification analysis
- Relevant resume evidence
- Major modifications
- Required qualification gaps
- Preferred qualification gaps
- Unsupported qualifications
- Information requiring confirmation
- Integrity validation
- Independent evaluation
- Recommendations

`application.md` records questions, proposed answers, the chosen salary expectation and its basis, confirmations, progress, submission approval, the result, and any confirmation details.

Generated resumes list email first and LinkedIn second. They omit the phone number. A required phone field on an employer form stops for the user. An optional phone field stays blank.

## job-details.json

Unknown values are JSON `null`. The script rejects credential-like keys.

Required fields: `application_id`, `employer`, `job_title`, `job_requisition_id`, `original_posting_url`, `application_url`, `location`, `employment_type`, `compensation`, `date_created`, `date_last_updated`, `state`, `resume_source_path`, `resume_source_sha256`, `generated_resume_path`, `generated_resume_sha256`, `resume_approval_status`, `resume_approval_timestamp`, `submission_approval_status`, `submission_approval_timestamp`, `submission_status`, `submission_timestamp`, `confirmation_reference`.

Also stored: `workplace`, `posting_date`, `generated_pdf_path`, `generated_pdf_sha256`, `approved_pdf_sha256`, `approved_application_sha256`, `confirmation_message`, `blocked_from_state`, `block_reason`.

Approval statuses are `not_requested`, `pending`, `approved`, and `invalidated`. Submission status is `not_submitted`, `submitted`, or `unverified`.

## Commands

Run from the repository root:

```text
python .cursor/skills/apply-for-job/scripts/apply_for_job.py <command>
```

| Command | Use |
| --- | --- |
| `validate-url` | Accept only HTTP or HTTPS, with no embedded credentials. |
| `normalize-title` | Build the Windows-safe job slug. |
| `find-duplicates` | Match posting URL, employer plus requisition id, or employer plus title. |
| `init` | Create the folder after a real description is available. |
| `update-fields` | Set known posting fields. Unsupported keys fail. |
| `record-source-resume` | Hash `Documentation/current-resume.md` without writing it. |
| `mark-resume-generated` | Hash `resume.md`. A changed hash invalidates resume approval. |
| `render-pdf` | Write and validate the PDF. Move to `awaiting_resume_approval` when approval is not current. |
| `approve-resume` | Bind approval to the current PDF hash. |
| `transition` | Move only through allowed states. |
| `approve-submission` | Bind submission approval to the current `application.md` hash. |
| `note-application-changed` | Drop submission approval after an edit. |
| `record-submission` | Record `--verified` or `--unverified`. |
| `block`, `resume-blocked`, `status` | Persist and recover. |

Exit code 2 is a workflow error. Exit code 3 is a duplicate match. Neither creates a new folder.

## Resume integrity

Preserve employer names, titles, dates, and supported accomplishments from `Documentation/current-resume.md`.

Never add a technology, metric, team size, management claim, certification, degree, or project outcome that the default resume or an explicit user confirmation does not support. Record confirmations in `resume-review.md` and `application.md`.

## PDF

The generator is `.cursor/skills/apply-for-job/scripts/pdf_resume.py`. It uses standard Helvetica fonts, one column, 0.75 inch margins, and selectable text. It does not use images, icons, skill bars, or a second column. Page count follows the content. Validation fails when text cannot be extracted, a page is blank, or source words are missing. The PDF hash is the hash of the file bytes.

## Recovery

Read `job-details.json` after a new conversation, a closed browser, a resume edit, a login wall, or a failed submit. Repeat the current gate. Do not recreate the folder or allocate a new id for the same application.

## Errors

| Situation | Action |
| --- | --- |
| Invalid, expired, or incomplete posting | Stop. Do not create a folder. |
| Duplicate application | Show the existing folder and state. Wait for authorization. |
| Missing or thin default resume | Stop. |
| PDF validation failure | Keep `resume.md`. Do not approve it. |
| Login, CAPTCHA, MFA, or unsupported upload | `block`, explain the manual step, then wait. |
| Missing sensitive answer | `awaiting_user_input`. |
| Unconfirmed submit | `submission_unverified`. Do not retry. |
