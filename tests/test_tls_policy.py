"""Fail when a file turns off TLS certificate verification."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Patterns are assembled so this file does not contain the banned text.
CHECKS = (
    (
        re.compile("verify" + r"[\"']?\s*[=:]\s*(?:" + "False" + r"|0)\b"),
        "delete the argument that disables certificate verification; Requests verifies certificates by default",
    ),
    (
        re.compile("disable" + "_warnings" + r"\b"),
        "delete the urllib3 warning silencer; install the PiKVM CA instead",
    ),
    (
        # The flag alone or behind others that take no value, such as -fsS.
        # A command may continue on the next line after a backslash.
        re.compile(
            r"\bcurl\b(?:\\\n|[^\n])*?\s(?:-[0-9aBfgGiIjJlLMNOpqRsSvVZ#]*"
            + "k"
            + "|--"
            + "insecure"
            + r"\b)"
        ),
        "delete the curl flag that skips certificate verification",
    ),
    (
        re.compile("--no-check-" + "certificate" + r"\b"),
        "delete the wget flag that skips certificate verification",
    ),
    (
        re.compile(r"\bCERT_" + "NONE" + r"\b"),
        "delete the SSL mode that skips certificate verification",
    ),
    (
        re.compile("check_" + "hostname" + r"\s*=\s*" + "False" + r"\b"),
        "delete the setting that skips the hostname check",
    ),
    (
        re.compile("_create_" + "unverified_context" + r"\b"),
        "use ssl.create_default_context(), which verifies certificates",
    ),
)


def violations_in_text(name, text):
    found = []
    for pattern, message in CHECKS:
        for match in pattern.finditer(text):
            number = text.count("\n", 0, match.start()) + 1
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
        url = "https://pikvm.example.net/api/switch"
        for sample in (
            "urllib3." + "disable_" + "warnings(urllib3.exceptions.InsecureRequestWarning)",
            "requests.get(url, verify=" + "False)",
            "requests.get(url, verify=" + "0)",
            "options = {'verify': " + "False}",
            "curl -" + f"k {url}",
            "curl -fsS" + f"kL {url}",
            f"curl {url} -s" + "k",
            "curl --fail \\\n  -" + f"k {url}",
            "curl --fail --" + f"insecure {url}",
            "wget --no-check-" + f"certificate {url}",
            "context.verify_mode = ssl.CERT_" + "NONE",
            "context.check_" + "hostname = False",
            "context = ssl._create_" + "unverified_context()",
        ):
            with self.subTest(sample=sample):
                found = violations_in_text("sample.py", f"first line\n{sample}\n")
                self.assertEqual(len(found), 1)
                self.assertTrue(found[0].startswith("sample.py:2: "))

    def test_detector_accepts_verified_requests(self):
        url = "https://pikvm.example.net/api/switch"
        for sample in (
            "requests.get(url, verify=True)",
            "requests.get(url, verify=ca_file)",
            f"curl --keepalive-time 2 --cacert ca.pem {url}",
            f"curl -fsS -o /tmp/pi-k {url}",
            f"curl {url}\ngrep -" + "k word file",
        ):
            with self.subTest(sample=sample):
                self.assertEqual(violations_in_text("sample.py", sample), [])


if __name__ == "__main__":
    unittest.main()
