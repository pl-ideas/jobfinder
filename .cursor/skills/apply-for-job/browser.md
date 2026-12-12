# Browser capabilities

This file records the Cursor browser tools available in this workspace and the limits the application workflow must respect. A local synthetic form is the only page used to check them during implementation. Do not submit a real application as a test.

## Verified from the installed tool schemas

The `cursor-ide-browser` server exposes:

- `browser_navigate` for HTTP and HTTPS navigation.
- `browser_snapshot` for the accessibility tree.
- `browser_fill` and `browser_type` for text fields.
- `browser_click` and `browser_press_key` for buttons and keys.
- `browser_select_option` for select controls.
- `browser_scroll` for long forms.
- `browser_cdp` for read-only page inspection.

`browser_fill` sets a string value. It has no file-path argument. The server instructions deny filesystem-backed file-input commands, cookie and storage commands, downloads, and target management. There is no upload tool in the schema.

The browser does not provide a saved session that survives a new Cursor conversation. After a restart, open the application URL again and continue from `job-details.json`. Do not store cookies or tokens to recreate the session.

## Manual stops

Stop and use `block` for login, account creation, CAPTCHA, MFA, email or identity verification, payment, a legal signature, or a control the browser cannot operate. Ask the user to do that step. Continue with `resume-blocked` only after the user says it is done.

Do not create an employer account unless the user explicitly authorizes that account on that site. Do not type credentials. Do not bypass site controls.

## Form rules

Complete name, contact, history, and screening answers from the approved resume or from answers the user supplied for this application. Ask for anything else listed in `SKILL.md`.

On a multi-step form, stay on the current step until required fields are satisfied. A button named Continue, Next, Finish, or Review is a submission action when it would transmit the finished application. Do not click it before submission approval.

## Upload

Prefer setting the file input only when a supported browser command can do it. Compare the selected filename with `phillip-lundquist-<application-id>.pdf` and compare the local file hash with `approved_pdf_sha256`. If upload is unsupported, stop. The user uploads that exact file. Do not paste a different resume or generate a second PDF.

## Synthetic fixture

`.cursor/skills/apply-for-job/tests/fixtures/synthetic-application.html` is a local three-step form. Its Continue button submits the local page. Use it only to check automation. It is not an employer application.

Live verification against that fixture is recorded below after the implementation check.

## Live check

Checked on 2026-11-30 against `http://127.0.0.1:8765/synthetic-application.html`. No employer site was opened and no employer account was created.

| Check | Result |
| --- | --- |
| Navigation | The local form loaded. |
| Text fields | Name, email, and the screening answer were filled. |
| Required field | Next stayed on the questions step while the required answer was empty. |
| Multi-step form | Contact, questions, and review appeared in order. Review showed the entered name and answer. |
| PDF upload | `browser_fill` refused the file input because it is not a text field. `DOM.setFileInputFiles` returned: `CDP method 'DOM.setFileInputFiles' is not allowed`. The review step showed `No file selected`. |
| Submission confirmation | The local Submit button revealed `SYNTHETIC-CONFIRMATION-1001`. The Continue button on that fixture also submits, which is why an ambiguous label must be inspected before it is clicked. |
| Approval gates | These are enforced by the local script, not by the browser. The unit tests cover them. |

Upload of the approved PDF is a manual step until Cursor exposes a supported file-input command.
