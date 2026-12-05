"""Fail when a noqa names a rule ruff.toml does not enable."""

import re
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NOQA = re.compile(r"#\s*noqa(?::\s*([^#\n]+))?", re.IGNORECASE)
CODE = re.compile(r"\b([A-Z]{1,4}[0-9]{3,4})\b")


def selected_prefixes():
    config = tomllib.loads((ROOT / "ruff.toml").read_text(encoding="utf-8"))
    return tuple(config["lint"]["select"])


def noqa_violations(path, text, prefixes):
    violations = []
    for number, line in enumerate(text.splitlines(), start=1):
        match = NOQA.search(line)
        if not match:
            continue
        raw = match.group(1)
        location = f"{path}:{number}"
        if raw is None or not raw.strip():
            violations.append(
                f"{location}: bare noqa silences every rule; delete it or name an enabled rule"
            )
            continue
        codes = CODE.findall(raw.split("-", 1)[0])
        if not codes:
            violations.append(
                f"{location}: noqa does not name a rule; delete it or name an enabled rule"
            )
            continue
        for code in codes:
            if any(code.startswith(prefix) for prefix in prefixes):
                continue
            enabled = ", ".join(prefixes)
            violations.append(
                f"{location}: noqa {code} is not enabled in ruff.toml select ({enabled}); "
                "delete the suppression or enable the rule"
            )
    return violations


class NoqaMatchesEnabledRules(unittest.TestCase):
    def test_python_noqa_codes_are_enabled(self):
        prefixes = selected_prefixes()
        violations = []
        for path in sorted(ROOT.rglob("*.py")):
            relative = path.relative_to(ROOT)
            parts = relative.parts
            if parts[0] == ".github" and len(parts) > 1 and parts[1] == "scripts":
                continue
            if any(part.startswith(".") and part != ".github" for part in parts):
                continue
            violations.extend(
                noqa_violations(
                    relative.as_posix(), path.read_text(encoding="utf-8"), prefixes
                )
            )
        self.assertEqual(violations, [])


if __name__ == "__main__":
    unittest.main()
