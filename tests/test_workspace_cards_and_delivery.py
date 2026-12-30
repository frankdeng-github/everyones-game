import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "tools" / "assets"))

import delivery_manifest as dm
import workspace_cards as wc


class TestWorkspaceCardsAndDelivery(unittest.TestCase):
    def test_validate_workspace_and_sample_cards(self) -> None:
        ws_path = REPO_ROOT / "sample_project" / "workspace" / "workspace.json"
        ws_data = json.loads(ws_path.read_text(encoding="utf-8"))
        self.assertTrue(wc.validate_workspace_registry(ws_data)["ok"])

        bad_ws = {**ws_data, "unknown_field": 123}
        self.assertFalse(wc.validate_workspace_registry(bad_ws)["ok"])

        listed = wc.list_cards(REPO_ROOT / "sample_project")
        self.assertTrue(listed["ok"])
        card_ids = {c["card_id"] for c in listed["cards"]}
        self.assertIn("brief", card_ids)
        self.assertIn("visual-review", card_ids)

        for card_id in ("brief", "visual-review"):
            res = wc.read_card(REPO_ROOT / "sample_project", card_id, "2026-12-30_smelter-hub")
            self.assertTrue(res["ok"], msg=res)
            self.assertTrue(wc.validate_card_document(res["card"])["ok"])

    def test_card_validation_rejects_bad_inputs(self) -> None:
        base = {
            "format": "eg-card",
            "version": 1,
            "template": "gallery",
            "title": "Test",
            "items": [{"id": "item_1", "title": "One", "status": "candidate"}],
        }
        self.assertTrue(wc.validate_card_document(base)["ok"])
        self.assertFalse(wc.validate_card_document({**base, "extra": True})["ok"])
        self.assertFalse(wc.validate_card_document({**base, "template": "invalid"})["ok"])
        self.assertFalse(wc.validate_card_document({**base, "items": [{"id": "bad id!"}]})["ok"])
        self.assertFalse(
            wc.validate_card_document({
                **base,
                "items": [{"id": "dup"}, {"id": "dup"}],
            })["ok"]
        )
        self.assertFalse(
            wc.validate_card_document({
                **base,
                "items": [{"id": "a", "url": "https://user:pass@example.com/x"}],
            })["ok"]
        )
        self.assertFalse(
            wc.validate_card_document({
                **base,
                "items": [{"id": "a", "image": "../escape.png"}],
            })["ok"]
        )
        self.assertFalse(
            wc.validate_card_document({
                **base,
                "items": [{"id": "a", "image": ".hidden/img.png"}],
            })["ok"]
        )

    def test_upsert_optimistic_lock_and_backup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "proj"
            (proj / "workspace").mkdir(parents=True)
            (proj / "workspace" / "workspace.json").write_text(
                json.dumps({"format": "eg-workspace", "version": 1, "updated": "2026-01-01"}),
                encoding="utf-8",
            )
            card = {
                "format": "eg-card",
                "version": 1,
                "template": "gallery",
                "title": "V1",
                "items": [{"id": "c1", "status": "candidate"}],
            }
            r1 = wc.upsert_card(proj, "gallery", "2026-12-30_step", card)
            self.assertTrue(r1["ok"], msg=r1)
            etag1 = r1["etag"]

            # Conflict with wrong etag
            r_conflict = wc.upsert_card(
                proj,
                "gallery",
                "2026-12-30_step",
                {**card, "title": "V2"},
                expected_etag="sha256:0000",
            )
            self.assertFalse(r_conflict["ok"])
            self.assertEqual(r_conflict["error"], "conflict")
            self.assertEqual(r_conflict["current_etag"], etag1)

            # Succeed with matching etag and create backup
            r2 = wc.upsert_card(
                proj,
                "gallery",
                "2026-12-30_step",
                {**card, "title": "V2"},
                expected_etag=etag1,
            )
            self.assertTrue(r2["ok"], msg=r2)
            backups = list((proj / ".studio" / "card-backups").glob("gallery_*.card.json"))
            self.assertEqual(len(backups), 1)
            receipts = list((proj / ".studio" / "card-backups").glob("gallery_*.receipt.json"))
            self.assertEqual(len(receipts), 1)

    def test_delivery_manifest_build_and_verify(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "proj"
            card_dir = proj / "workspace" / "2026-12-30_step"
            card_dir.mkdir(parents=True)
            (card_dir / "input.png").write_bytes(b"png-bytes")
            (card_dir / "output.glb").write_bytes(b"glb-bytes")

            plan = {
                "step_id": "2026-12-30_step",
                "approval_state": "visual_accepted",
                "inputs": ["input.png"],
                "outputs": [{"path": "output.glb", "role": "model", "asset_id": "smelter"}],
                "provenance": {"provider": "local", "model": "voxel-v1", "receipt_id": "rcpt_1"},
            }
            built = dm.build_delivery_manifest(card_dir, plan, proj)
            self.assertTrue(built["ok"], msg=built)

            # Refuses overwrite unless overwrite=True
            refused = dm.build_delivery_manifest(card_dir, plan, proj)
            self.assertFalse(refused["ok"])

            manifest_path = card_dir / "delivery.manifest.json"
            verified = dm.verify_delivery_manifest(manifest_path, proj)
            self.assertTrue(verified["ok"], msg=verified)
            self.assertTrue(verified["integrity_verified"])
            self.assertTrue(verified["visual_approved"])
            self.assertFalse(verified["engine_ready"])
            self.assertEqual(verified["approval_state"], "visual_accepted")

            # Tamper output -> integrity_verified False
            (card_dir / "output.glb").write_bytes(b"tampered")
            tampered = dm.verify_delivery_manifest(manifest_path, proj)
            self.assertFalse(tampered["ok"])
            self.assertFalse(tampered["integrity_verified"])
            self.assertFalse(tampered["visual_approved"])
            self.assertFalse(tampered["engine_ready"])

            # Reject secret prefix or URL in provenance
            bad_plan = {
                **plan,
                "provenance": {"provider": "https://evil.example", "model": "sk-12345"},
            }
            bad_built = dm.build_delivery_manifest(card_dir, bad_plan, proj, overwrite=True)
            self.assertFalse(bad_built["ok"])


if __name__ == "__main__":
    unittest.main()
