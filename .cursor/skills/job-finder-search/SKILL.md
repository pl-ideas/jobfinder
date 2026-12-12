---
name: job-finder-search
description: >-
  Runs the Job Finder no-auth board scan five results pages deep and merges
  the jobs into the local stage-1 database. Use when the user types
  job-finder-search or invokes /job-finder-search.
disable-model-invocation: true
---

# Job Finder search

Run the existing board scan. Do not reimplement discovery, change ranking, or scan sites through the browser.

## Command

From the repository `Source` directory:

```powershell
python -m jobfinder.cli discover-job-boards --limit-per-query 100 --search-pages 5
```

Wait until the process exits. The scan contacts live job boards and can take a long time. Do not stop it for being slow, and do not run a second scan while it is still going.

Use a different `--search-pages` or `--limit-per-query` value only when the same request gives that number.

## Scope

This is the same command as a direct `discover-job-boards` run. It scans the implemented boards that are on `Documentation/job-board-sites-no-auth.md`, requests up to five results pages per search term, and merges the kept jobs into:

```text
Job Database/01-job-board-results/jobs.json
```

Do not run the auth-board command, company-site verification, career-page discovery, or verified-job discovery. Do not edit the JSON file by hand. If the command moves a board from the no-auth list to the auth list, leave that change in place.

Do not log in, submit an application, or store credentials. Do not modify `Documentation/current-resume.md` or the career-profile database.

## Report

After the command exits, report its result:

- Sites scanned
- Sites that stopped for authentication
- Sites that failed
- The output path
- The command's exit status

Quote the command's own summary. Do not invent job counts that it did not print.
