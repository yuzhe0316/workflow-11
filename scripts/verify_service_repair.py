"""Offline service repair regressions. No profiles, account requests, or user databases."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workflow.model_hub import ModelHub
from workflow.provider import DemoProvider


OLD = "native-codex-0123456789abcdef"
NEW = "native-codex-fedcba9876543210"
MODEL = "gpt-test"


class FakeStore:
    def __init__(self):
        self.state = {}

    def read(self):
        return deepcopy(self.state)

    def update(self, change):
        snapshot = self.read()
        change(snapshot)
        self.state = snapshot


class ServiceRepair(unittest.TestCase):
    def setUp(self):
        self.store = FakeStore()
        self.hub = ModelHub(self.store, DemoProvider())
        self.allowed = {OLD: {"name": "Codex", "native": "codex"}}
        for hook in (patch("workflow.model_hub.drivers", return_value=self.allowed),
                     patch("workflow.model_hub.codex_catalog", return_value={}),
                     patch("workflow.model_hub._client", side_effect=AssertionError("unexpected model call"))):
            hook.start()
            self.addCleanup(hook.stop)
        self.original = self.add(OLD, make_default=True)["default"]

    def add(self, driver, model=MODEL, **opts):
        return self.hub.action(dict(action="save", transport="cli", name="Codex",
                                    driver=driver, model=model, **opts))

    def upgrade(self):
        self.allowed[NEW] = self.allowed.pop(OLD)

    def duplicate(self):
        self.upgrade()
        services = self.store.state["models"]["services"]
        services.append({**services[0], "id": "secondary", "driver": NEW, "name": "Copy"})
        return self.hub.public()["services"][0]["repair"]

    def test_merge_old_default_and_live_copy(self):
        plan = self.duplicate()
        self.assertEqual(plan, dict(keep=self.original, ids=[self.original, "secondary"], driver=NEW))
        before = self.hub.action(dict(action="bind", id="planning.pm", service="secondary",
                                      prompt="custom", memory="retain"))
        self.assertFalse(before["custom_ready"])
        self.assertEqual(before["services"][1]["repair"], plan)
        result = self.hub.action(dict(action="repair", id=self.original, repair=plan))
        service, = result["services"]
        self.assertEqual((service["id"], service["driver"]), (self.original, NEW))
        self.assertEqual(service["aliases"], ["secondary"])
        self.assertEqual(service["native"], "codex")
        self.assertNotIn("repair", service)
        self.assertTrue(result["custom_ready"])
        self.assertEqual(result["default"], self.original)
        self.assertEqual(self.store.state["models"]["bindings"]["planning.pm"],
                         dict(service=self.original, prompt="custom", memory="retain"))
        self.assertEqual(self.hub.for_run("secondary", MODEL).service_id, self.original)
        with self.assertRaises(ValueError):
            self.hub.action(dict(action="delete", id="secondary"))
        self.add(NEW, "another-model", id=self.original)
        with self.assertRaises(ValueError):
            self.hub.for_run("secondary", "another-model")

    def test_unconfirmed_or_outdated_repair_cannot_write(self):
        plan = self.duplicate()
        snapshot = self.store.read()
        for preview in (None, {**plan, "driver": OLD}, {**plan, "ids": [self.original]}):
            with self.assertRaises(ValueError):
                self.hub.action(dict(action="repair", id=self.original, repair=preview))
        self.allowed.clear()
        with self.assertRaises(ValueError):
            self.hub.action(dict(action="repair", id=self.original, repair=plan))
        self.assertEqual(snapshot, self.store.read())

    def test_same_name_other_models_and_custom_cli_remain_separate(self):
        self.upgrade()
        custom = "native-codex-0000000000000000"
        self.allowed[custom] = {"name": "Codex"}
        self.add(NEW, "other")
        self.add(custom)
        rows = self.hub.public()["services"]
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["model"], MODEL)
        self.assertEqual(rows[0]["repair"]["ids"], [self.original])
        self.assertEqual(rows[2]["native"], "")
        self.assertNotIn("repair", rows[2])
        with self.assertRaises(ValueError):
            self.add(NEW, id=rows[1]["id"])
        self.add(NEW)
        self.add(NEW)
        current = self.hub.public()["services"]
        self.assertEqual(current[1:], rows[1:])
        self.assertEqual(current[0]["driver"], NEW)
        self.assertNotIn("repair", current[0])

    def test_single_stale_binding_keeps_its_role_and_its_disabled_state(self):
        self.hub.action(dict(action="bind", id="planning.pm", service=self.original, memory="retain"))
        self.hub.action(dict(action="toggle", id=self.original, enabled=False))
        self.upgrade()
        plan = self.hub.public()["services"][0]["repair"]
        result = self.hub.action(dict(action="repair", id=self.original, repair=plan))
        service, = result["services"]
        self.assertEqual(service["driver"], NEW)
        self.assertFalse(service["enabled"])
        self.assertFalse(result["custom_ready"])
        self.assertNotIn("aliases", service)
        self.assertEqual(self.store.state["models"]["bindings"]["planning.pm"]["service"], self.original)

    def test_delete_nondefault_only_clears_explicit_reference(self):
        other = self.add(OLD, "other")["services"][-1]["id"]
        self.hub.action(dict(action="bind", id="planning.pm", service=other, memory="retain"))
        after = self.hub.action(dict(action="delete", id=other, replacement=""))
        self.assertEqual(after["default"], self.original)
        self.assertTrue(after["custom_ready"])
        self.assertEqual(self.store.state["models"]["bindings"]["planning.pm"],
                         {"service": "", "memory": "retain", "prompt": ""})

    def test_highest_priority_explicit_binding_if_no_default(self):
        self.duplicate()
        self.hub.action(dict(action="default", id=""))
        before = self.hub.action(dict(action="bind", id="planning.pm", service="secondary"))
        plan = before["services"][0]["repair"]
        self.assertEqual(plan["keep"], "secondary")
        after = self.hub.action(dict(action="repair", id=plan["keep"], repair=plan))
        self.assertEqual(after["services"][0]["aliases"], [self.original])
        self.assertFalse(after["default"])

    def test_reimport_same_model_preserves_disabled_state_and_default(self):
        self.hub.action(dict(action="toggle", id=self.original, enabled=False))
        self.upgrade()
        with patch("workflow.model_hub.import_fields", return_value=dict(
                transport="cli", name="new name", driver=NEW, model=MODEL)):
            result = self.hub.action(dict(action="import"))
        service, = result["services"]
        self.assertFalse(service["enabled"])
        self.assertEqual(service["name"], "Codex")
        self.assertEqual(result["default"], self.original)
        self.assertEqual(service["driver"], NEW)
        self.assertFalse(self.add(NEW)["services"][0]["enabled"])

    def test_delete_transfers_only_affected_roles(self):
        other = self.add(OLD, "other")["services"][-1]["id"]
        self.hub.action(dict(action="bind", id="planning.pm", service=self.original, prompt="keep"))
        before = self.hub.action(dict(action="bind", id="review.product", service=other, memory="keep"))
        with self.assertRaises(ValueError):
            self.hub.action(dict(action="delete", id=self.original))
        after = self.hub.action(dict(action="delete", id=self.original, replacement=other))
        self.assertEqual(after["default"], other)
        for old, new in zip(before["roles"], after["roles"]):
            self.assertEqual(new, {**old, "service": other} if old["id"] == "planning.pm" else old)
        cleared = self.hub.action(dict(action="delete", id=other, replacement=""))
        self.assertFalse(cleared["default"])
        self.assertFalse(cleared["services"])
        self.assertFalse(any(role["service"] for role in cleared["roles"]))
        self.assertEqual(self.store.state["models"]["bindings"]["review.product"]["memory"], "keep")

    def test_replacement_rejects_disabled_stale_same_and_missing(self):
        other = self.add(OLD, "other", enabled=False)["services"][-1]["id"]
        for destination in (other, self.original, "missing", None):
            with self.assertRaises(ValueError):
                self.hub.action(dict(action="delete", id=self.original, replacement=destination))
        self.hub.action(dict(action="toggle", id=other, enabled=True))
        self.upgrade()
        with self.assertRaises(ValueError):
            self.hub.action(dict(action="delete", id=self.original, replacement=other))
        self.assertEqual(len(self.hub.public()["services"]), 2)
        self.assertEqual(self.hub.public()["default"], self.original)

    def test_unchecking_default_only_applies_to_explicit_edit(self):
        self.assertEqual(self.add(OLD, make_default=False)["default"], self.original)
        self.assertEqual(self.add(OLD, id=self.original)["default"], self.original)
        self.assertFalse(self.add(OLD, id=self.original, make_default=False)["default"])


if __name__ == "__main__":
    unittest.main()
