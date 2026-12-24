"""humanitarian-verification-manifest.json records a SHA-256 checksum for each of the three operational fixtures, so anyone can check that
the fixtures behind the golden suite were not changed. Nothing read those checksums before 2026-12-24; this test does.

Since 1.20.1 each checksum is written as "sha256:<64 lowercase hex digits>" (the digest form npm, OCI and Subresource Integrity use) instead
of bare upper-case hex: plugins.qgis.org's detect-secrets scan of the 1.20.0 upload reported the three bare values as "Hex High Entropy
String". The prefix keeps the value from looking like a bare hex token and says which hash it is.
"""
import hashlib
import json
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = os.path.join(ROOT, "tests", "fixtures", "humanitarian")


class TestVerificationManifest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(os.path.join(ROOT, "humanitarian-verification-manifest.json"), encoding="utf-8") as fh:
            cls.digests = json.load(fh)["operational_fixtures"]

    def test_every_checksum_is_a_prefixed_sha256(self):
        self.assertEqual(len(self.digests), 3)
        for name, digest in self.digests.items():
            self.assertRegex(digest, r"^sha256:[0-9a-f]{64}$", name)

    def test_every_fixture_matches_its_checksum(self):
        for name, digest in self.digests.items():
            with open(os.path.join(FIXTURES, name), "rb") as fh:
                actual = hashlib.sha256(fh.read()).hexdigest()
            self.assertEqual(f"sha256:{actual}", digest, f"{name} changed, or the manifest's checksum is out of date")

    def test_the_manifest_names_exactly_the_shipped_fixtures(self):
        on_disk = {n for n in os.listdir(FIXTURES) if re.match(r"^fixture_.+\.json$", n)}
        self.assertEqual(set(self.digests), on_disk)


if __name__ == "__main__":
    unittest.main()
