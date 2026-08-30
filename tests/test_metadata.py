"""Tests for release and integration metadata."""

import json
from pathlib import Path
from unittest import TestCase

ROOT = Path(__file__).parents[1]
COMPONENT = ROOT / "custom_components" / "drone_met"


class MetadataTests(TestCase):
    """Keep public naming and release metadata internally consistent."""

    def test_manifest_and_hacs_metadata(self) -> None:
        """Expose one name, domain, version, and repository identity."""
        manifest = json.loads((COMPONENT / "manifest.json").read_text())
        hacs = json.loads((ROOT / "hacs.json").read_text())

        self.assertEqual(manifest["domain"], "drone_met")
        self.assertEqual(manifest["name"], "DroneMet")
        self.assertEqual(manifest["version"], "0.2.0-beta.7")
        self.assertEqual(hacs["name"], "DroneMet")
        self.assertEqual(hacs["homeassistant"], "2026.8.0")
        self.assertIn("/ha-dronemet", manifest["documentation"])
        self.assertIn("/ha-dronemet/issues", manifest["issue_tracker"])

    def test_translation_titles(self) -> None:
        """Use the same integration title in strings and translations."""
        strings = json.loads((COMPONENT / "strings.json").read_text())
        english = json.loads((COMPONENT / "translations" / "en.json").read_text())

        self.assertEqual(strings["title"], "DroneMet")
        self.assertEqual(english["title"], "DroneMet")
