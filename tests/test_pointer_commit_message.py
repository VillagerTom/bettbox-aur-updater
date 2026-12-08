"""Exercise the workflow's actual message builder without running the updater."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/update-aur.yaml"


def pointer_script():
    step = WORKFLOW.read_text().split(
        "      - name: Build parent pointer commit message\n", 1
    )[1].split("      - name: Update parent submodule pointers\n", 1)[0]
    return "\n".join(
        line[10:] for line in step.split("        run: |\n", 1)[1].splitlines()
    )


class PointerCommitMessageTests(unittest.TestCase):
    def check_message(self, rows, subject, *, force=False, inconsistent="false",
                      requests="", version="1.20.4pre1", manual=False):
        with tempfile.TemporaryDirectory() as directory:
            scratch = Path(directory)
            (scratch / "aur-committed.txt").write_text(rows)
            (scratch / "aur-mod-requests.txt").write_text(requests)
            env = {
                **os.environ,
                "FORCE": str(force).lower(),
                "VERSION": version,
                "INCONSISTENT": inconsistent,
                "GITHUB_EVENT_NAME": "workflow_dispatch" if manual else "schedule",
                "GITHUB_OUTPUT": str(scratch / "output"),
                "GIT_NAME": "Test Owner",
                "GIT_EMAIL": "owner@example.invalid",
            }
            script = pointer_script().replace("/tmp/aur-", f"{scratch}/aur-")
            subprocess.run(["bash", "-c", script], env=env, check=True)
            body = []
            for row in rows.splitlines():
                package, old, new, issue = row.split("\t")
                line = f"{package}: {old} -> {new}"
                if issue:
                    line += f" (with mod request #{issue})"
                body.append(line)
            expected_body = "\n".join(body) + "\n"
            message = scratch / "aur-commit-msg.txt"
            self.assertEqual(message.read_text(), subject + "\n\n" + expected_body)

            # Check Git's interpretation too: without the blank line Git folds
            # all package rows into %s and leaves %b empty.
            def git(*args):
                return subprocess.check_output(
                    ["git", "-C", directory, *args], env=env, text=True
                )

            git("init", "--quiet")
            git("-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null",
                "commit", "--quiet", "--allow-empty", "-F", str(message))
            self.assertEqual(git("log", "-1", "--format=%s"), subject + "\n")
            self.assertEqual(git("log", "-1", "--format=%b"), expected_body + "\n")
            if manual:
                self.assertEqual(
                    (scratch / "output").read_text(),
                    "committer-name=Test Owner\ncommitter-email=owner@example.invalid\n",
                )

    def test_version_move_and_consistency_subjects(self):
        for inconsistent, subject in (
            ("false", "Update to v1.20.4pre1"),
            ("stable", "fix: sync all packages to v1.20.4pre1 in stable channel"),
            ("pre", "fix: sync all packages to v1.20.4pre1 in pre channel"),
            ("both", "fix: sync all packages to v1.20.4pre1"),
        ):
            with self.subTest(inconsistent=inconsistent):
                self.check_message(
                    "bettbox-pre\t1.20.3-2\t1.20.4pre1-1\t\n",
                    subject, inconsistent=inconsistent,
                )

    def test_force_subject_keeps_pkgrel_body(self):
        self.check_message(
            "bettbox-pre\t1.20.4pre1-1\t1.20.4pre1-2\t8\n",
            "fix: force update source hashes of v1.20.4pre1", force=True,
        )

    def test_single_package_request(self):
        self.check_message(
            "bettbox-pre\t1.20.4pre1-1\t1.20.4pre1-2\t8\n",
            "fix(bettbox-pre): apply mod request #8 at v1.20.4",
            requests="8\t1.20.4\tbettbox-pre\n",
        )

    def test_requests_at_one_or_multiple_releases(self):
        for second_version, suffix in (("1.20.4", " at v1.20.4"), ("1.20.3", "")):
            with self.subTest(second_version=second_version):
                self.check_message(
                    "bettbox-pre\t1.20.4pre1-1\t1.20.4pre1-2\t8\n"
                    "bettbox\t1.20.3-1\t1.20.3-2\t9\n",
                    "fix: apply mod requests #8, #9" + suffix,
                    requests=f"8\t1.20.4\tbettbox-pre\n9\t{second_version}\tbettbox\n",
                )

    def test_version_move_with_request_and_manual_identity(self):
        self.check_message(
            "bettbox\t1.20.3-2\t1.20.4-1\t8\n"
            "bettbox-pre\t1.20.4pre1-2\t1.20.4-1\t\n",
            "Update to v1.20.4", version="1.20.4", manual=True,
            requests="8\t1.20.4\tbettbox\n",
        )


if __name__ == "__main__":
    unittest.main()
