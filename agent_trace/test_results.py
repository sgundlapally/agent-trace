"""Recognize test commands and read their results."""

import re

# The runner must be the command itself, so `cat pytest.ini` does not count.
TEST_COMMAND = re.compile(
    r"(?:^|[;&|]\s*)(?:\w+=\S+\s+)*(?:\S*/)?(?:python[\d.]*\s+-m\s+(?:unittest|pytest)|pytest|py\.test)(?=\s|$)"
)
UNITTEST_RAN = re.compile(r"^Ran (\d+) tests? in", re.M)
UNITTEST_END = re.compile(r"^(OK|FAILED|NO TESTS RAN)\b(.*)$", re.M)
PYTEST_END = re.compile(r"^=*\s*((?:\d+ \w+(?:, )?)+|no tests ran) in [\d.]+s", re.M)


def is_test_command(command):
    return bool(TEST_COMMAND.search(command or ""))


def parse(output, exit_code=None, command=""):
    """Return (status, summary).

    The summary printed by the test runner wins over the exit code. During our
    capture test, `unittest; other_command` exited 0 even though a test failed.
    """
    output = output or ""
    ran = UNITTEST_RAN.findall(output)
    ends = UNITTEST_END.findall(output)
    if ran and ends:
        word, rest = ends[-1]
        summary = f"{ran[-1]} tests: {word}{rest}"
        if word == "FAILED":
            return "failed", summary
        return ("ok" if word == "OK" and ran[-1] != "0" else "unknown"), summary

    found = PYTEST_END.findall(output)
    if found:
        summary = found[-1]
        if re.search(r"\d+ (failed|errors?)", summary):
            return "failed", summary
        return ("ok" if "passed" in summary else "unknown"), summary

    # No summary. Trust the exit code only for a single, simple command.
    simple = not re.search(r"[;|&]", command)
    if simple and exit_code is not None:
        return ("ok" if exit_code == 0 else "failed"), f"exit code {exit_code}"
    return "unknown", "could not read the test result"
