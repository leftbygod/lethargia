import hashlib
import io
import json
import unittest
from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path
import hub_update as update


class Response(io.BytesIO):
    url = "https://github.com/"


class AppUpdate(unittest.TestCase):
    def setUp(self):
        self.data = b"sample"
        self.url = f"https://github.com/{update.REPO}/releases/download/v0.1.1/{update.ASSET}"
        self.asset = dict(browser_download_url=self.url, state="uploaded",
                          name=update.ASSET, size=len(self.data),
                          digest="sha256:" + hashlib.sha256(self.data).hexdigest())
        self.release = dict(tag_name="v0.1.1", assets=[self.asset], draft=False, prerelease=False)

    def test_channel_blocks_public_updates_before_version_checks(self):
        with TemporaryDirectory() as tmp, patch.object(update, "BASE", Path(tmp)), \
                patch.object(update, "SANDBOX", False), patch.object(update, "urlopen") as network:
            marker = Path(tmp) / "_internal/channel.txt"
            marker.parent.mkdir()
            (Path(tmp) / "version.txt").write_text("0.1.6.15")
            marker.write_text("Alpha")
            for tag in ("v0.1.6.14", "v0.1.6.15", "v999.0.0"):
                self.assertIsNone(update.select(dict(self.release, tag_name=tag), update.installed()))
            self.assertIsNone(update.check())
            update.offer(None, None)
            with self.assertRaises(PermissionError):
                update.download(None)
            with self.assertRaises(PermissionError):
                update.launch(None, None)
            network.assert_not_called()
            marker.write_text("Stable")
            (Path(tmp) / "version.txt").write_text("0.1.0")
            network.return_value = Response(json.dumps(self.release).encode())
            self.assertEqual(update.check()[0], "0.1.1")

    def test_only_new_stable_releases(self):
        self.assertIsNone(update.select(self.release, "0.1.1"))
        self.assertIsNone(update.select(self.release, "0.1.10"))
        self.assertIsNone(update.select(dict(self.release, prerelease=True), "0.1.0"))
        self.assertIsNone(update.select(dict(self.release, draft=True), "0.1.0"))
        self.assertEqual(update.select(self.release, "0.1.0")[0], "0.1.1")

    def test_release_and_build_versions(self):
        for tag, current, expected in [
            ("v0.1.6", "0.1.5", True),
            ("v0.1.6", "0.1.5.2", True),
            ("v0.1.6", "0.1.6.0", False),
            ("v0.1.6.0", "0.1.6", False),
            ("v0.1.6.1", "0.1.6.0", True),
            ("v0.1.6.1", "0.1.6", True),
            ("v0.1.6", "0.1.6.1", False),
            ("v0.1.6.10", "0.1.6.2", True),
        ]:
            with self.subTest(tag=tag, current=current):
                asset = dict(self.asset, browser_download_url=self.url.replace("v0.1.1/", tag + "/"))
                release = dict(self.release, tag_name=tag, assets=[asset])
                result = update.select(release, current)
                self.assertEqual(result[0] if result else None, tag[1:] if expected else None)
        for invalid in ("0.1", "0.1.6.01", "0.1.6.1.0", "0.1.6-beta"):
            with self.assertRaises(ValueError):
                update.version(invalid)

    def test_skip_intermediate_versions(self):
        asset = dict(self.asset, browser_download_url=self.url.replace("v0.1.1/", "v0.1.10/"))
        latest = dict(self.release, tag_name="v0.1.10", assets=[asset])
        self.assertEqual(update.select(latest, "0.1.1")[0], "0.1.10")
        self.assertEqual(update.select(latest, "0.1.9")[0], "0.1.10")
        self.assertIsNone(update.select(latest, "0.1.10"))

    def test_reject_wrong_asset(self):
        for field, value in [("browser_download_url", "https://example.org/setup.exe"),
                             ("size", -1), ("digest", None), ("state", "open")]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                update.select(dict(self.release, assets=[dict(self.asset, **{field: value})]), "0.1.0")

    def test_download(self):
        info = update.select(self.release, "0.1.0")
        with TemporaryDirectory() as tmp, patch.object(update.tempfile, "tempdir", tmp):
            with patch.object(update, "urlopen", return_value=Response(self.data)):
                self.assertEqual(update.download(info).read_bytes(), self.data)
            for data in [b"short", b"sampleX", b"broken"]:
                with patch.object(update, "urlopen", return_value=Response(data)), self.assertRaises(ValueError):
                    update.download(info)
