"""Run the installer in a throwaway home, with every system command replaced."""

import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMMANDS = {
    # Logs the call and keeps the service file instead of writing to /etc.
    "sudo": 'echo "$*" >> "$HOME/sudo.log"\n[ "$1" != tee ] || cat > "$HOME/unit"\n',
    "python3": "mkdir -p venv/bin\n: > venv/bin/activate\n",
    "pip": "exit 0\n",
}


class Installer(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="keybow-install-")
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        for name, body in COMMANDS.items():
            command = self.home / "bin" / name
            command.parent.mkdir(exist_ok=True)
            command.write_text(f"#!/bin/bash\n{body}", encoding="utf-8")
            command.chmod(0o755)
        for name in (
            ".env.example",
            "scripts/install.sh",
            "src/pikvm_keybow.py",
            "systemd/pikvm-keybow.service.template",
        ):
            copy = self.home / "repo" / name
            copy.parent.mkdir(parents=True, exist_ok=True)
            copy.write_bytes((ROOT / name).read_bytes())
        # The SPI device exists only on a Pi.
        script = self.home / "repo/scripts/install.sh"
        text = script.read_text(encoding="utf-8")
        self.assertIn("/dev/spidev0.0", text)
        script.write_text(text.replace("/dev/spidev0.0", str(script)), encoding="utf-8")
        self.env_file = self.home / "pikvm-ctrl/.env"

    def install(self):
        (self.home / "sudo.log").unlink(missing_ok=True)
        subprocess.run(
            ["bash", "-c", 'umask 022; exec bash "$HOME/repo/scripts/install.sh"'],
            check=True,
            capture_output=True,
            env={
                "HOME": str(self.home),
                "USER": "tester",
                "PATH": f"{self.home}/bin:/usr/bin:/bin",
            },
        )
        return (self.home / "sudo.log").read_text(encoding="utf-8").splitlines()

    def env_mode(self):
        return oct(self.env_file.stat().st_mode & 0o777)

    def test_only_the_user_can_read_the_password(self):
        self.install()
        self.assertEqual(self.env_mode(), "0o600")

    def test_second_run_keeps_the_settings_and_closes_an_open_file(self):
        self.install()
        self.env_file.write_text("PIKVM_PASS=synthetic\n", encoding="utf-8")
        self.env_file.chmod(0o644)
        self.install()
        self.assertEqual(self.env_file.read_text(encoding="utf-8"), "PIKVM_PASS=synthetic\n")
        self.assertEqual(self.env_mode(), "0o600")

    def test_running_service_restarts_with_the_new_files(self):
        calls = self.install()
        self.assertEqual(
            calls[-3:],
            [
                "tee /etc/systemd/system/pikvm-keybow.service",
                "systemctl daemon-reload",
                "systemctl try-restart pikvm-keybow",
            ],
        )
        self.assertTrue((self.home / "pikvm-ctrl/pikvm_keybow.py").is_file())
        unit = (self.home / "unit").read_text(encoding="utf-8")
        self.assertIn("\nUser=tester\n", unit)
        self.assertNotIn("{{", unit)


if __name__ == "__main__":
    unittest.main()
