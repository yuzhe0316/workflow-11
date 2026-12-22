"""Exercise Codex image transport against an isolated local stand-in, never a model."""
import base64
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch


PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
NAME = "private-reference.png"


def fake_codex(args):
    text = sys.stdin.read()
    payload = json.loads(text)["payload"]
    assert all(token not in text and token not in str(args) for token in (PNG, NAME, "_image_inputs"))
    assert args[-1] == "-" and args[args.index("--sandbox")+1] == "read-only"
    assert "--ephemeral" in args and "shell_tool" in args
    if "--image" in args:
        paths = args[args.index("--image")+1:args.index("--ignore-user-config")]
        assert paths == [f"reference-{n+1}.png" for n in range(payload["expected"])]
        for name in paths:
            assert Path(name).read_bytes() == base64.b64decode(PNG)
    else:
        assert not payload.get("expected")
    if payload.get("fail"):
        print(NAME, PNG, file=sys.stderr)
        sys.exit(1)
    print(json.dumps({"ok": True}))


if sys.argv[1:2] == ["fixture"]:
    fake_codex(sys.argv[2:])
    sys.exit()

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workflow import local_driver
from workflow.chat_attachments import prepare
from workflow.provider import ProviderError


class ImageTests(unittest.TestCase):
    def setUp(self):
        self.record = dict(native="codex", argv=[sys.executable, "-B", str(Path(__file__).resolve()), "fixture"])
        allowed = patch.object(local_driver, "drivers", return_value={"fake": self.record})
        allowed.start()
        self.addCleanup(allowed.stop)
        self.cli = local_driver.LocalDriver("fake", "default", codex=dict(permission="full", reasoning=""))
        self.image = prepare([dict(kind="image", name=NAME, data=PNG)], "@codex")[1][0]

    def send(self, **payload):
        return self.cli.generate("meeting.product", "test", {"kind": "conversation", **payload}, "balanced")

    def test_success_failure_and_cleanup(self):
        for count, fail in [(1, False), (2, False), (1, True)]:
            with self.subTest(count=count, fail=fail), patch.object(
                    local_driver.subprocess, "Popen", wraps=local_driver.subprocess.Popen) as spawn:
                payload = dict(expected=count, fail=fail, _image_inputs=[self.image] * count, message="a"*51000)
                if fail:
                    with self.assertRaises(ProviderError) as failure:
                        self.send(**payload)
                    self.assertIn("未正常退出", str(failure.exception))
                    self.assertNotIn(NAME, str(failure.exception))
                    self.assertNotIn(PNG, str(failure.exception))
                else:
                    response = self.send(**payload)
                    self.assertTrue(response["data"]["ok"])
                    self.assertEqual(response["usage"]["permission"], "structured")
                spawn.assert_called_once()
                self.assertFalse(Path(spawn.call_args.kwargs["cwd"]).exists())

    def test_refuse_before_launch(self):
        with patch.object(local_driver.subprocess, "Popen") as spawn:
            for images in ([], [self.image]*3, [dict(self.image, data="!")], [dict(self.image, mime="text/plain")]):
                with self.assertRaises(ProviderError):
                    self.send(_image_inputs=images)
            with self.assertRaises(ProviderError):
                self.send(kind="web_project", _image_inputs=[self.image])
            with self.assertRaises(ProviderError):
                local_driver.LocalDriver("fake", "default").generate("test", "", {
                    "kind": "conversation", "_image_inputs": [self.image]}, "balanced")
            self.record["native"] = "pi"
            with self.assertRaises(ProviderError):
                self.send(_image_inputs=[self.image])
            spawn.assert_not_called()

    def test_input_limits(self):
        self.assertTrue(self.send(references=[{"text": "a"*51000}])["data"]["ok"])
        with patch.object(local_driver.subprocess, "Popen") as spawn:
            with self.assertRaises(ProviderError):
                self.send(message="a"*51000)
            with self.assertRaises(ProviderError):
                self.send(references=[{"text": "a"*196608}])
            spawn.assert_not_called()


if __name__ == "__main__":
    unittest.main()
