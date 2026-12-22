"""release.yml creates drafts by default: a published release emails every repo watcher (owner report, 2026-10-30)."""
import pathlib
import unittest

WORKFLOW = pathlib.Path(__file__).resolve().parents[1] / ".github" / "workflows" / "release.yml"


class TestReleaseIsDraftByDefault(unittest.TestCase):
    def test_draft_input_defaults_to_true_and_is_passed_to_gh(self):
        text = WORKFLOW.read_text(encoding="utf-8")
        block = text.split("      draft:", 1)[1].split("permissions:", 1)[0]
        self.assertIn("default: true", block)
        self.assertIn("DRAFT: ${{ inputs.draft }}", text)          # through the environment, never pasted into the script (AUD-18)
        self.assertIn('"$DRAFT" = "true"', text)
        self.assertIn("--draft", text)


class TestStatusNote(unittest.TestCase):
    def test_the_note_is_an_optional_input_passed_through_the_environment(self):
        text = WORKFLOW.read_text(encoding="utf-8")
        block = text.split("      status_note:", 1)[1].split("      draft:", 1)[0]
        self.assertIn('default: ""', block)
        self.assertIn("STATUS_NOTE: ${{ inputs.status_note }}", text)
        self.assertNotIn("${{ inputs.status_note }}\"", text.split("run: |", 2)[-1])   # never expanded inside the script body
        self.assertIn('NOTES="$NOTES"', text)


class TestInputsAreCheckedAndNeverPastedIntoTheShell(unittest.TestCase):
    """Audit 2026-12-09 (AUD-18): a candidate must point at one fixed commit, and the free-form inputs must not run as shell text."""

    def test_no_input_is_expanded_inside_a_script_line(self):
        import re
        text = WORKFLOW.read_text(encoding="utf-8")
        for number, line in enumerate(text.splitlines(), 1):
            if "${{ inputs." in line and not re.match(r"^\s+[A-Za-z_]+: \$\{\{ inputs\.[a-z_]+ \}\}\s*$", line):
                self.fail(f"line {number} pastes an input into a script: {line.strip()}")

    def test_the_ref_must_be_a_full_sha_and_the_release_targets_it(self):
        text = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("grep -qE '^[0-9a-f]{40}$'", text)
        self.assertIn('--target "$SHA"', text)
        self.assertIn('test "$(git rev-parse HEAD)" = "$SHA"', text)
        self.assertNotIn("default: main", text)

    def test_the_tag_must_look_like_a_candidate_tag(self):
        text = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("cartogen-ai-v[0-9]+", text)


if __name__ == "__main__":
    unittest.main()


class TestChecksumFileMatchesWhereItIsChecked(unittest.TestCase):
    """rc23 dispatch, 2026-12-22: the build job wrote 'HASH  dist/cartogen_ai_v1.20.0.zip' and the publish job ran `cd dist && sha256sum -c`,
    which looked for dist/dist/... and failed, so no release was created. The line must name the bare file, written from inside dist/."""

    def test_sha256_txt_is_written_from_inside_dist_and_checked_there(self):
        text = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn('(cd dist && sha256sum "$(basename "$ZIP")") | tee dist/SHA256.txt', text)
        self.assertNotIn('sha256sum "$ZIP" | tee dist/SHA256.txt', text)
        self.assertIn("(cd dist && sha256sum -c SHA256.txt)", text)
