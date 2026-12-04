"""Fail CI on incomplete test reports or unsuccessful required jobs."""

import argparse
from pathlib import Path
from xml.etree import ElementTree


def check_test_report(path: Path) -> None:
    try:
        report = ElementTree.parse(path).getroot()
    except (OSError, ElementTree.ParseError):
        raise SystemExit("The test report is missing or invalid.") from None
    if report.tag not in {"testsuite", "testsuites"}:
        raise SystemExit("The test report is not JUnit XML.")
    cases = list(report.iter("testcase"))
    if not cases:
        raise SystemExit("The test report contains no tests.")
    if any(report.find(f".//{outcome}") is not None for outcome in ("skipped", "failure", "error")):
        raise SystemExit("The test report contains skipped, failed or errored tests.")
    print(f"Verified {len(cases)} tests with no skips, failures or errors.")


def main() -> None:
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("junit").add_argument("report", type=Path)
    commands.add_parser("eligible").add_argument("results", nargs=2)
    args = parser.parse_args()
    if args.command == "junit":
        check_test_report(args.report)
    elif args.results != ["success", "success"]:
        raise SystemExit("Release eligibility requires both required jobs to succeed.")
    else:
        print("Both required CI jobs succeeded.")


if __name__ == "__main__":
    main()
