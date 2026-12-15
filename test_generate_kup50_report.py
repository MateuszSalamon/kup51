import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import generate_kup50_report as kup50


class IntegrationBranchTests(unittest.TestCase):
    def make_repository(self, directory: str) -> Path:
        repository = Path(directory)
        subprocess.run(
            ["git", "init", "-q", "--initial-branch=master", str(repository)],
            check=True,
        )
        self.git(repository, "config", "user.name", "Report Author")
        self.git(repository, "config", "user.email", "author@example.test")
        return repository

    def git(self, repository: Path, *arguments: str, **environment: str) -> str:
        env = os.environ.copy()
        env.update(environment)
        result = subprocess.run(
            ["git", "-C", str(repository), *arguments],
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )
        return result.stdout.strip()

    def add_commit(
        self,
        repository: Path,
        filename: str,
        contents: str,
        message: str,
        timestamp: str = "2026-12-10T12:00:00+00:00",
    ) -> str:
        (repository / filename).write_text(contents, encoding="utf-8")
        self.git(repository, "add", filename)
        self.git(
            repository,
            "commit",
            "-m",
            message,
            GIT_AUTHOR_DATE=timestamp,
            GIT_COMMITTER_DATE=timestamp,
        )
        return self.git(repository, "rev-parse", "HEAD")

    def archived_baseline(self, archive_path: Path) -> str:
        with tarfile.open(archive_path, "r:gz") as archive:
            member = next(
                item
                for item in archive.getmembers()
                if "baseline-repozytoriow-" in item.name
            )
            baseline = archive.extractfile(member)
            self.assertIsNotNone(baseline)
            return baseline.read().decode("utf-8")

    def test_missing_secrets_config_preserves_unblocked_behavior(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "missing.json"
            self.assertEqual(kup50.load_blocked_values(config), ())

    def test_invalid_config_schema_fails_without_echoing_values(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "invalid.json"
            config.write_text('{"blocked_values":[null]}', encoding="utf-8")

            with self.assertRaises(kup50.Kup50Error) as raised:
                kup50.load_blocked_values(config)

        self.assertIn("Nieprawidłowa konfiguracja", str(raised.exception))

    def test_blocked_value_in_patch_prevents_all_output_files(self) -> None:
        secret = "synthetic-secret-value-for-test"
        with tempfile.TemporaryDirectory() as directory:
            repository = self.make_repository(directory)
            self.git(repository, "branch", "-M", "main")
            self.add_commit(repository, "private.txt", f"{secret}\n", "synthetic change")
            analysis = kup50.analyze_repository(repository, 2026, 12, ())
            output = Path(directory) / "output"

            with patch.object(Path, "write_text", autospec=True) as write_text:
                with self.assertRaises(kup50.Kup50Error) as raised:
                    kup50.write_outputs(
                        output,
                        (analysis,),
                        2026,
                        12,
                        blocked_values=(secret,),
                    )

            write_text.assert_not_called()

            self.assertNotIn(secret, str(raised.exception))
            self.assertEqual(
                [path for path in output.rglob("*") if path.is_file()],
                [],
            )

    def test_invalid_config_fails_cli_without_echoing_input(self) -> None:
        marker = "synthetic-invalid-config-marker"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script = root / "generate_kup50_report.py"
            shutil.copyfile(kup50.__file__, script)
            (root / ".kup50-secrets.json").write_text(
                f'{{"blocked_values":["{marker}",]}}',
                encoding="utf-8",
            )

            result = subprocess.run(
                [sys.executable, str(script), "12", "--year", "2026"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                check=False,
            )

        self.assertEqual(result.returncode, 1)
        self.assertIn("konfiguracja", result.stderr)
        self.assertNotIn(marker, result.stdout + result.stderr)

    def test_cli_loads_config_and_blocks_patch_before_publication(self) -> None:
        secret = "synthetic-cli-blocked-value"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script = root / "generate_kup50_report.py"
            shutil.copyfile(kup50.__file__, script)
            (root / ".kup50-secrets.json").write_text(
                f'{{"blocked_values":["{secret}"]}}',
                encoding="utf-8",
            )
            (root / "code").mkdir()
            repository = self.make_repository(str(root / "code" / "repo"))
            self.git(repository, "branch", "-M", "main")
            self.add_commit(
                repository,
                "private.txt",
                f"{secret}\n",
                "synthetic change",
            )

            result = subprocess.run(
                [sys.executable, str(script), "12", "--year", "2026"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                check=False,
            )

            self.assertEqual(result.returncode, 1)
            self.assertNotIn(secret, result.stdout + result.stderr)
            output = root / "2026" / "12"
            self.assertEqual(
                [path for path in output.rglob("*") if path.is_file()],
                [],
            )

    def test_ssh_remote_password_is_removed_but_username_remains(self) -> None:
        self.assertEqual(
            kup50.clean_remote_url("ssh://reporter:synthetic-password@example.test/repo"),
            "ssh://reporter@example.test/repo",
        )

    def test_local_develop_precedes_remote_main(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repository = self.make_repository(directory)
            commit = self.add_commit(repository, "file", "base", "base")
            self.git(repository, "update-ref", "refs/remotes/origin/main", commit)
            self.git(repository, "branch", "develop")

            selected = kup50.select_integration_ref(
                repository,
                (kup50.Remote("origin", "https://example.test/repo", ""),),
            )

        self.assertEqual(selected, "refs/heads/develop")

    def test_remote_main_precedes_local_master(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repository = self.make_repository(directory)
            commit = self.add_commit(repository, "file", "base", "base")
            self.git(repository, "remote", "add", "origin", "https://example.test/repo")
            self.git(repository, "update-ref", "refs/remotes/origin/main", commit)
            self.git(repository, "branch", "main")

            selected = kup50.select_integration_ref(
                repository,
                kup50.read_remotes(repository),
            )

        self.assertEqual(selected, "refs/remotes/origin/main")

    def test_local_master_is_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repository = self.make_repository(directory)
            self.add_commit(repository, "file", "base", "base")

            selected = kup50.select_integration_ref(repository, ())

        self.assertEqual(selected, "refs/heads/master")

    def test_missing_integration_branch_names_all_candidates(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repository = self.make_repository(directory)
            with self.assertRaises(kup50.Kup50Error) as raised:
                kup50.select_integration_ref(repository, ())

        for branch in ("develop", "main", "master"):
            self.assertIn(branch, str(raised.exception))

    def test_report_patch_and_baseline_use_main(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repository = self.make_repository(directory)
            self.git(repository, "branch", "-M", "main")
            self.add_commit(repository, "base.txt", "base\n", "base")
            self.git(repository, "checkout", "-b", "dev/feature")
            self.add_commit(repository, "feature.txt", "feature\n", "feature")
            self.git(repository, "checkout", "main")
            self.git(
                repository,
                "merge",
                "--no-ff",
                "-m",
                "Merge changes from dev/feature into main",
                "dev/feature",
                GIT_AUTHOR_DATE="2026-12-12T12:00:00+00:00",
                GIT_COMMITTER_DATE="2026-12-12T12:00:00+00:00",
            )
            merge_commit = self.git(repository, "rev-parse", "HEAD")
            self.add_commit(repository, "main.txt", "main\n", "main work")
            self.git(repository, "remote", "add", "origin", "https://example.test/repo")
            self.git(repository, "update-ref", "refs/remotes/origin/main", "HEAD")

            analysis = kup50.analyze_repository(repository, 2026, 12, ())
            report, archive, patches = kup50.write_outputs(
                Path(directory) / "output",
                (analysis,),
                2026,
                12,
            )
            report_text = report.read_text(encoding="utf-8")
            patch_text = patches[0].read_text(encoding="utf-8")
            baseline_text = self.archived_baseline(archive)

        self.assertIn("Gałąź integracyjna: origin/main", report_text)
        self.assertIn("[scalenie do main]", report_text)
        self.assertIn("# Scalono do: main", patch_text)
        self.assertIn("# Opis: main work\n# Gałęzie: main\n", patch_text)
        self.assertIn(
            f"{repository.name} | main | {merge_commit}",
            baseline_text,
        )

    def test_empty_month_baseline_uses_selected_branch(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repository = self.make_repository(directory)
            self.git(repository, "branch", "-M", "main")
            self.add_commit(repository, "file", "base", "base")

            analysis = kup50.analyze_repository(repository, 2025, 1, ())
            report, archive, _ = kup50.write_outputs(
                Path(directory) / "output",
                (analysis,),
                2025,
                1,
            )
            report_text = report.read_text(encoding="utf-8")
            baseline_text = self.archived_baseline(archive)

        self.assertEqual(
            analysis.baselines,
            (kup50.Baseline(repository=Path(directory).name, branch="main", commit=None),),
        )
        self.assertIn("Gałąź integracyjna: main", report_text)
        self.assertIn("main | BRAK", baseline_text)


if __name__ == "__main__":
    unittest.main()
