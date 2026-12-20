"""The Jubal launcher is installed once and survives a path with spaces."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from support import ROOT, AppCase


NOTE = "Kommandot Jubal är klart. Öppna ett nytt terminalfönster så kan du starta genom att skriva Jubal."
PATH_LINE = 'export PATH="$HOME/.local/bin:$PATH"'


class LauncherTests(AppCase):
    def install(self, script: Path, home: Path) -> subprocess.CompletedProcess:
        env = os.environ.copy()
        env["HOME"] = str(home)
        return subprocess.run(
            ["bash", str(script), "--install-launcher"],
            text=True,
            capture_output=True,
            timeout=10,
            check=False,
            env=env,
        )

    def test_first_install_writes_launcher_and_path(self) -> None:
        home = self.root / "home"
        home.mkdir()
        result = self.install(ROOT / "Starta.command", home)
        self.assertEqual(result.returncode, 0)
        self.assertIn(NOTE, result.stdout)
        launcher = home / ".local" / "bin" / "Jubal"
        self.assertTrue(launcher.is_file())
        self.assertTrue(os.access(launcher, os.X_OK))
        text = launcher.read_text(encoding="utf-8")
        self.assertIn(str((ROOT / "Starta.command").resolve()), text)
        zshrc = (home / ".zshrc").read_text(encoding="utf-8")
        self.assertEqual(zshrc.count(PATH_LINE), 1)

    def test_second_run_is_quiet_and_does_not_duplicate_path(self) -> None:
        home = self.root / "home"
        home.mkdir()
        first = self.install(ROOT / "Starta.command", home)
        self.assertEqual(first.returncode, 0)
        second = self.install(ROOT / "Starta.command", home)
        self.assertEqual(second.returncode, 0)
        self.assertNotIn(NOTE, second.stdout)
        zshrc = (home / ".zshrc").read_text(encoding="utf-8")
        self.assertEqual(zshrc.count(PATH_LINE), 1)

    def test_launcher_quotes_a_path_with_spaces(self) -> None:
        home = self.root / "home"
        home.mkdir()
        folder = self.root / "Kameraklipp mapp"
        folder.mkdir()
        script = folder / "Starta.command"
        shutil.copy(ROOT / "Starta.command", script)
        script.chmod(0o755)
        result = self.install(script, home)
        self.assertEqual(result.returncode, 0)
        launcher = home / ".local" / "bin" / "Jubal"
        text = launcher.read_text(encoding="utf-8")
        self.assertIn("Kameraklipp", text)
        self.assertIn("Starta.command", text)
        probe = subprocess.run(
            ["bash", "-n", str(launcher)],
            text=True,
            capture_output=True,
            timeout=5,
            check=False,
        )
        self.assertEqual(probe.returncode, 0, probe.stderr)
        again_home = self.root / "home-again"
        again_home.mkdir()
        launched = subprocess.run(
            ["bash", str(launcher), "--install-launcher"],
            text=True,
            capture_output=True,
            timeout=10,
            check=False,
            env={**os.environ, "HOME": str(again_home)},
        )
        self.assertEqual(launched.returncode, 0, launched.stderr)
        self.assertTrue((again_home / ".local" / "bin" / "Jubal").is_file())
