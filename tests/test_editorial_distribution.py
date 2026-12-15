from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from sync_editorial import (PRIVATE_CHIEF_NOTE, ADAPTERS, DOWNSTREAM_FILES, NAMES,
                            PROVENANCE, SOURCE_ADAPTERS, TEAM_FILES, build, inventory, sha256)


class EditorialSyncTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.source = Path(self.temporary.name) / "source"
        self.target = Path(self.temporary.name) / "target"
        for name in NAMES:
            self.write(self.source, f"skills/{name}/SKILL.md", f"canonical role {name}\n")
        for relative in SOURCE_ADAPTERS:
            self.write(self.source, relative, "canonical environment guidance\n")
        for relative in ADAPTERS:
            self.write(self.target, relative, "reviewed team environment guidance\n")
        self.write(self.source, ".codex-plugin/plugin.json", json.dumps({
            "name": "flipbelt-editorial-office", "version": "0.1.0",
        }))
        for relative in TEAM_FILES:
            self.write(self.target, relative, "reviewed team metadata\n")
        self.write(self.source, "skills/flipbelt-reference-desk/references/term-library-private.md", "internal snapshot\n")
        self.write(self.source, "skills/flipbelt-editorial-chief/scripts/helper.py", "privileged helper\n")
        self.refresh_provenance()

    def write(self, root, relative, text):
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def refresh_provenance(self):
        files = {name: sha256(data) for name, data in inventory(self.source).items() if name != PROVENANCE}
        self.write(self.source, PROVENANCE, json.dumps({"distribution_files": files}))

    def test_sync_preserves_source_and_excludes_internal_material(self):
        before = inventory(self.source)
        build(self.source, self.target)
        self.assertEqual(inventory(self.source), before)
        self.assertFalse((self.target / "skills/flipbelt-reference-desk/references/term-library-private.md").exists())
        self.assertFalse((self.target / "skills/flipbelt-editorial-chief/scripts/helper.py").exists())
        provenance = json.loads((self.target / "SOURCE-PROVENANCE.json").read_text(encoding="utf-8"))
        self.assertNotIn(".codex-plugin/plugin.json", provenance["copied_files"])
        for relative, digest in provenance["copied_files"].items():
            self.assertEqual(sha256((self.target / relative).read_bytes()), digest)
        build(self.source, self.target, check=True)

    def test_unreviewed_extra_stops_before_any_write(self):
        self.write(self.target, "unexpected.md", "unreviewed file\n")
        before = inventory(self.target)
        with self.assertRaisesRegex(ValueError, "Stale downstream"):
            build(self.source, self.target)
        self.assertEqual(inventory(self.target), before)

    def test_administrator_sections_are_filtered_and_pinned_to_canonical_source(self):
        relative = f"skills/{NAMES[0]}/SKILL.md"
        self.write(self.source, relative,
                   f"# Chief\n{PRIVATE_CHIEF_NOTE}\n\n## " + "管理员" + " MCP\nprivate_write_tool\n\n## Team\nKeep guidance\n")
        self.refresh_provenance()
        build(self.source, self.target)
        content = (self.target / relative).read_text(encoding="utf-8")
        self.assertEqual(content, "# Chief\n## Team\nKeep guidance\n")
        provenance = json.loads((self.target / "SOURCE-PROVENANCE.json").read_text(encoding="utf-8"))
        self.assertNotIn(relative, provenance["copied_files"])
        self.assertEqual(provenance["filtered_skill_sources"][relative], sha256((self.source / relative).read_bytes()))
        build(self.source, self.target, check=True)

    def test_changed_upstream_adapter_requires_review(self):
        build(self.source, self.target)
        self.write(self.source, SOURCE_ADAPTERS[0], "new canonical guidance\n")
        self.refresh_provenance()
        before = inventory(self.target)
        with self.assertRaisesRegex(ValueError, "Upstream adapter changed"):
            build(self.source, self.target)
        self.assertEqual(inventory(self.target), before)

    def test_stale_admin_provenance_stops_before_any_write(self):
        self.write(self.source, f"skills/{NAMES[0]}/SKILL.md", "changed source role\n")
        before = inventory(self.target)
        with self.assertRaisesRegex(ValueError, "Private distribution provenance is stale"):
            build(self.source, self.target)
        self.assertEqual(inventory(self.target), before)

    def test_downstream_files_are_retained_without_claiming_admin_source(self):
        build(self.source, self.target)
        provenance = json.loads((self.target / PROVENANCE).read_text(encoding="utf-8"))
        self.assertEqual(set(provenance["downstream_owned_files"]), set(DOWNSTREAM_FILES))
        self.assertTrue(set(DOWNSTREAM_FILES).isdisjoint(provenance["adapted_source_files"]))

    def test_same_source_and_target_are_rejected(self):
        before = inventory(self.source)
        with self.assertRaisesRegex(ValueError, "separate directories"):
            build(self.source, self.source)
        self.assertEqual(inventory(self.source), before)


if __name__ == "__main__":
    unittest.main()
