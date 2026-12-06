"""Fail when a file turns off TLS certificate verification."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Patterns are assembled so this file does not contain the banned text.
CHECKS = (
    (
        re.compile("verify" + r"\s*=\s*" + "False" + r"\b"),
        "delete the argument that disables certificate verification; Requests verifies certificates by default",
    ),
    (
        re.compile("disable" + "_warnings" + r"\b"),
        "delete the urllib3 warning silencer; install the PiKVM CA instead",
    ),
    (
        re.compile(r"\bcurl\b(?:\s+\S+)*\s+" + "-" + "k" + r"\b"),
        "delete the curl flag that skips certificate verification",
    ),
    (
        re.compile(r"\bcurl\b(?:\s+\S+)*\s+--" + "insecure" + r"\b"),
        "delete the curl flag that skips certificate verification",
    ),
    (
        re.compile(r"\bCERT_" + "NONE" + r"\b"),
        "delete the SSL mode that skips certificate verification",
    ),
)


def violations_in_text(name, text):
    found = []
    for number, line in enumerate(text.splitlines(), start=1):
        for pattern, message in CHECKS:
            if pattern.search(line):
                found.append(f"{name}:{number}: {message}")
    return found


def repository_violations():
    found = []
    for path in sorted(ROOT.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(ROOT)
        if any(part.startswith(".") or part in {"venv", "__pycache__"} for part in relative.parts):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        found.extend(violations_in_text(relative.as_posix(), text))
    return found


class TLSVerificationStaysOn(unittest.TestCase):
    def test_repository_does_not_disable_tls_verification(self):
        self.assertEqual(repository_violations(), [])

    def test_detector_rejects_disabled_verification(self):
        sample = "\n".join(
            [
                "urllib3." + "disable_" + "warnings(urllib3.exceptions.InsecureRequestWarning)",
                "requests.get(url, verify=" + "False)",
                "curl -" + "k https://pikvm.example.net/api/switch",
                "curl --fail --" + "insecure https://pikvm.example.net/api/switch",
                "context.verify_mode = ssl.CERT_" + "NONE",
            ]
        )
        self.assertEqual(len(violations_in_text("sample.py", sample)), 5)


if __name__ == "__main__":
    unittest.main()
