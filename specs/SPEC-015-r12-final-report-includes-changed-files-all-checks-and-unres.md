# SPEC-015: R12 final report includes changed files all checks and unresolved issues

status: open
source: Assignment 3.E: report files changed, commands run with pass/fail, and limitations/unresolved issues
test: tests/test_cli.py::CliTests.test_report_contains_required_sections
run: PYTHONPATH=src:tests python3 -m unittest test_cli.CliTests.test_report_contains_required_sections
red_when_created: yes (exit 1)

## Behavior
render(report) outputs task, status, stopped reason, changed files, baseline and post-edit checks with pass/fail labels, and agent summary or early-stop fallback, preserving partial timeout output.

## Acceptance
- [ ] The run command above exits 0 (checked by spec.py done)
