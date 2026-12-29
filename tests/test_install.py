"""Run the installer in a throwaway home, with every system command replaced."""

import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMMANDS = {
    # Logs the call and redirects the unit install target into $HOME/unit.
    "sudo": (
        'echo "$*" >> "$HOME/sudo.log"\n'
        'if [ "$1" = install ]; then\n'
        "    shift\n"
        "    args=()\n"
        '    while [ "$#" -gt 1 ]; do\n'
        '        args+=("$1")\n'
        "        shift\n"
        "    done\n"
        '    install "${args[@]}" "$HOME/unit"\n'
        "fi\n"
    ),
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
            shutil.copy2(ROOT / name, copy)
        # The SPI device exists only on a Pi; preserve the tracked executable mode.
        script = self.home / "repo/scripts/install.sh"
        mode = stat.S_IMODE(script.stat().st_mode)
        text = script.read_text(encoding="utf-8")
        self.assertIn("/dev/spidev0.0", text)
        script.write_text(text.replace("/dev/spidev0.0", str(script)), encoding="utf-8")
        script.chmod(mode)
        self.env_file = self.home / "pikvm-ctrl/.env"
        self.installed_script = self.home / "pikvm-ctrl/pikvm_keybow.py"
        self.unit_file = self.home / "unit"

    def run_install(self, umask="022", check=True):
        (self.home / "sudo.log").unlink(missing_ok=True)
        return subprocess.run(
            ["bash", "-c", f'umask {umask}; exec "$HOME/repo/scripts/install.sh"'],
            check=check,
            capture_output=True,
            text=True,
            env={
                "HOME": str(self.home),
                "USER": "tester",
                "PATH": f"{self.home}/bin:/usr/bin:/bin",
            },
        )

    def install(self, umask="022"):
        self.run_install(umask=umask, check=True)
        return (self.home / "sudo.log").read_text(encoding="utf-8").splitlines()

    def mode_of(self, path):
        return oct(stat.S_IMODE(path.stat().st_mode))

    def test_tracked_scripts_are_executable(self):
        for rel in (
            "scripts/install.sh",
            "src/pikvm_keybow.py",
            "scripts/key_test.py",
            "scripts/led_test.py",
        ):
            with self.subTest(path=rel):
                self.assertEqual(self.mode_of(ROOT / rel), "0o755")

    def test_only_the_user_can_read_the_password(self):
        self.install()
        self.assertEqual(self.mode_of(self.env_file), "0o600")

    def test_installed_file_modes_are_exact_under_permissive_and_restrictive_umask(
        self,
    ):
        for umask in ("000", "022", "077"):
            with self.subTest(umask=umask):
                self.env_file.unlink(missing_ok=True)
                self.installed_script.unlink(missing_ok=True)
                self.unit_file.unlink(missing_ok=True)
                self.install(umask=umask)
                self.assertEqual(self.mode_of(self.env_file), "0o600")
                self.assertEqual(self.mode_of(self.installed_script), "0o755")
                self.assertEqual(self.mode_of(self.unit_file), "0o644")

    def test_second_run_keeps_the_settings_and_closes_an_open_file(self):
        self.install()
        self.env_file.write_text("PIKVM_PASS=synthetic\n", encoding="utf-8")
        self.env_file.chmod(0o644)
        self.install()
        self.assertEqual(
            self.env_file.read_text(encoding="utf-8"), "PIKVM_PASS=synthetic\n"
        )
        self.assertEqual(self.mode_of(self.env_file), "0o600")

    def test_symlink_env_file_is_rejected(self):
        target = self.home / "outside-secret"
        target.write_text("untouched\n", encoding="utf-8")
        target.chmod(0o644)
        self.env_file.parent.mkdir(parents=True, exist_ok=True)
        self.env_file.symlink_to(target)
        result = self.run_install(check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("not a symlink", result.stderr)
        self.assertEqual(self.mode_of(target), "0o644")

    def test_running_service_restarts_with_the_new_files(self):
        calls = self.install()
        self.assertEqual(len(calls), 5)
        self.assertTrue(
            calls[-3].startswith("install -m 644 ")
            and calls[-3].endswith(" /etc/systemd/system/pikvm-keybow.service"),
            calls[-3],
        )
        self.assertEqual(
            calls[-2:],
            [
                "systemctl daemon-reload",
                "systemctl try-restart pikvm-keybow",
            ],
        )
        self.assertTrue(self.installed_script.is_file())
        self.assertEqual(self.mode_of(self.installed_script), "0o755")
        unit = self.unit_file.read_text(encoding="utf-8")
        self.assertIn("\nUser=tester\n", unit)
        self.assertIn("\nRestartPreventExitStatus=78\n", unit)
        self.assertNotIn("{{", unit)


if __name__ == "__main__":
    unittest.main()
