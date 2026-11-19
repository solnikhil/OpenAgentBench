# Security policy

## Reporting a vulnerability

Please report security problems privately. Do not open a public issue,
pull request or discussion for them.

- Preferred: GitHub private vulnerability reporting, from the repository's
  **Security** tab, **Report a vulnerability**.
- Email: `<MAINTAINER-SECURITY-CONTACT: to be set by the maintainer>`

Include the affected commit, the command you ran, what happened, and what
you expected. A minimal reproduction with offline fixtures (`mock:reference`
or a scripted plan) is ideal. Do not include real credentials, personal data
or paid-provider output in a report.

The maintainer will acknowledge the report and agree a disclosure date
with you once the issue is understood.

## In scope

- Escape from the browser containment (bubblewrap, the unprivileged runner
  account) described in [docs/ISOLATION.md](docs/ISOLATION.md).
- Any path by which a model, task fixture or web page can reach the host
  shell, network, real filesystem or real accounts.
- Credentials or personal data written to run artifacts, logs, recordings or
  reports, or committed to the repository.
- Leakage of hidden grading material (checks, references, controls, user
  policies, event schedules, private held-out tasks) into model or human
  solver context.
- Grader or harness defects that let an agent obtain a passing score without
  doing the task. These affect benchmark integrity rather than host safety,
  but please report them privately as well.

## Out of scope

- Behaviour of the synthetic fixtures themselves. Inboxes, banks, shops and
  web pages are simulations with no real-world effect.
- Vulnerabilities in third-party model providers or their APIs.
- Findings that need an operator to disable the documented sandbox or run a
  browser condition outside it.

## Supported versions

Only the latest commit on `main` is supported. Historical frozen task
manifests are kept for reproduction and do not receive fixes in place;
corrections ship as new task versions.
