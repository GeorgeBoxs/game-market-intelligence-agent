"""Small synthetic packages only. No third-party binaries, devices or credentials."""

import hashlib
import json
import plistlib
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from chartharbor import build_inventory as inventory
from chartharbor.models import ProviderError

_APP = "org.example.game"


def manifest(app=_APP, version="1.2.3", code=42, split=""):
    return (
        f'<manifest package="{app}" xmlns:android="http://schemas.android.com/apk/res/android" '
        f'android:versionName="{version}" android:versionCode="{code}" split="{split}"/>'
    )


def binary_manifest(utf8):
    # Minimal Android XML string pool and start node. Exercise typed values without raw text.
    words = ["manifest", "package", _APP, "versionCode", "versionName", "1.2.3", "split", "lang"]
    offsets, strings = b"", b""
    for word in words:
        offsets += struct.pack("<I", len(strings))
        if utf8:
            strings += bytes([len(word), len(word)]) + word.encode() + b"\0"
        else:
            strings += struct.pack("<H", len(word)) + word.encode("utf-16-le") + b"\0\0"
    strings += b"\0" * (-len(strings) % 4)
    start = 28 + len(offsets)
    pool = (
        struct.pack(
            "<HH6I", 1, 28, start + len(strings), len(words), 0, 0x100 if utf8 else 0, start, 0
        )
        + offsets
        + strings
    )
    missing = 0xFFFFFFFF
    attrs = b"".join(
        struct.pack("<IIIHBBI", missing, key, missing, 8, 0, kind, value)
        for key, kind, value in [(1, 3, 2), (3, 16, 42), (4, 3, 5), (6, 3, 7)]
    )
    node = (
        struct.pack(
            "<HH5I6H", 0x102, 16, 36 + len(attrs), 1, missing, missing, 0, 20, 20, 4, 0, 0, 0
        )
        + attrs
    )
    return struct.pack("<HHI", 3, 8, 8 + len(pool + node)) + pool + node


class InventoryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def archive(self, name, entries):
        path = self.root / name
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
            for entry, payload in entries.items():
                archive.writestr(entry, payload)
        return path

    def test_inventory_is_closed_and_path_free(self):
        apk = self.archive(
            "private.apk",
            {
                "AndroidManifest.xml": manifest(),
                "lib/arm64-v8a/libunity.so": b"",
                "lib/arm64-v8a/libil2cpp.so": b"",
                "assets/bin/Data/Managed/Metadata/global-metadata.dat": b"MoveCost\0private-symbol\0HardCurrency\0DailyReward",
                "classes2.dex": b"Lcom/google/android/gms/ads/RewardedAd; com.adjust.sdk.Abcd",
                "assets/private.json": '{"upgradeCost":100, "private-key":"sensitive"}',
                "../unrelated.txt": "QuestManager",
            },
        )
        result = inventory.inspect_build([apk], "android", _APP)
        self.assertEqual(
            result,
            {
                "sha256": hashlib.sha256(apk.read_bytes()).hexdigest(),
                "version": "1.2.3",
                "coverage": "partial",
                "engine": "Unity",
                "backend": "IL2CPP",
                "identity_verified": True,
                "parts": 1,
                "signals": [
                    "currency",
                    "daily_reward",
                    "movement_cost",
                    "rewarded_ads",
                    "upgrades",
                ],
                "sdks": ["Adjust", "Google Mobile Ads"],
            },
        )
        self.assertEqual(list(self.root.iterdir()), [apk])

    def test_binary_manifest_and_order_independent_set(self):
        base = self.archive(
            "base.apk",
            {
                "AndroidManifest.xml": manifest(),
                "lib/x86/libunity.so": b"",
                "assets/bin/Data/Managed/Assembly-CSharp.dll": b"CraftRecipe",
            },
        )
        for utf8 in (False, True):
            with self.subTest(utf8=utf8):
                split = self.archive(
                    "language.apk",
                    {
                        "AndroidManifest.xml": binary_manifest(utf8),
                        "assets/strings.json": b"energy_cost",
                    },
                )
                result = inventory.inspect_build([base, split], "android", _APP)
                self.assertEqual(result, inventory.inspect_build([split, base], "android", _APP))
                self.assertEqual(result["backend"], "Mono")
                self.assertEqual(result["parts"], 2)
                self.assertEqual(result["signals"], ["crafting", "energy"])

    def test_mixed_missing_and_duplicate_parts_fail_closed(self):
        base = self.archive("base.apk", {"AndroidManifest.xml": manifest()})
        split = self.archive("feature.apk", {"AndroidManifest.xml": manifest(split="feature")})
        for attrs in [
            manifest("other.app", split="alpha"),
            manifest(code=22, split="alpha"),
            manifest(version="1.2.4", split="alpha"),
            manifest(split="feature"),
            manifest(),
        ]:
            other = self.archive("other.apk", {"AndroidManifest.xml": attrs, "classes.dex": b"abc"})
            with self.subTest(attrs=attrs), self.assertRaises(ProviderError):
                inventory.inspect_build([base, split, other], "android", _APP)
        for parts in ([], [split], [base, base], [base] * 33):
            with self.subTest(parts=len(parts)), self.assertRaises(ProviderError):
                inventory.inspect_build(parts, "android", _APP)
        with self.assertRaises(ProviderError):
            inventory.inspect_build([base], "android", "another.app")

    def test_sampling_limit_and_chunk_boundary(self):
        apk = self.archive(
            "private.apk",
            {
                "AndroidManifest.xml": manifest(version="private-value"),
                "classes.dex": b"x" * 60 + b"MapGenerator" + b"x" * 128 + b"LoginBonus",
            },
        )
        with patch.object(inventory, "_CHUNK", 64), patch.object(inventory, "_MAX_SAMPLE", 128):
            result = inventory.inspect_build([apk], "android", _APP)
        self.assertIsNone(result["version"])
        self.assertEqual(result["signals"], ["map_generation"])

    def test_unity_metadata_precedes_large_assets_and_sdk_mentions_stay_distinct(self):
        apk = self.archive(
            "app.apk",
            {
                "AndroidManifest.xml": manifest(),
                "assets/background.json": b"x" * 2048 + b"LoginBonus",
                "assets/bin/Data/Managed/Metadata/global-metadata.dat": b"QuestReward",
                "classes.dex": b"Lcom/unity3d/ads/UnityAds;",
            },
        )
        with patch.object(inventory, "_MAX_SAMPLE", 64):
            result = inventory.inspect_build([apk], "android", _APP)
        self.assertEqual(result["sdks"], ["Unity Ads"])
        self.assertEqual(result["signals"], ["quests"])
        self.assertEqual(result["coverage"], "partial")

    def test_ipa_numeric_store_id_is_unverified(self):
        for fmt in (plistlib.FMT_XML, plistlib.FMT_BINARY):
            info = plistlib.dumps(
                {
                    "CFBundleIdentifier": _APP,
                    "CFBundleShortVersionString": "1.7",
                    "GADApplicationIdentifier": "private-value",
                },
                fmt=fmt,
            )
            ipa = self.archive(
                "app.ipa",
                {
                    "Payload/Private.app/Info.plist": info,
                    "Payload/Private.app/Frameworks/UnityFramework.framework/UnityFramework": b"",
                    "Payload/Private.app/Data/Managed/Metadata/global-metadata.dat": b"UnityEngine.Purchasing\0Cooldown",
                },
            )
            result = inventory.inspect_build([ipa], "ios", "123")
            self.assertEqual(result["version"], "1.7")
            self.assertEqual(result["backend"], "IL2CPP")
            self.assertEqual(result["sdks"], ["Google Mobile Ads", "Unity IAP"])
            self.assertNotIn("private-value", json.dumps(result))
            self.assertEqual(result["signals"], ["timer"])
            self.assertFalse(result["identity_verified"])
            self.assertNotIn(_APP, json.dumps(result))
            self.assertTrue(inventory.inspect_build([ipa], "ios", _APP)["identity_verified"])
            with self.assertRaises(ProviderError):
                inventory.inspect_build([ipa], "ios", "different.app")

    def test_metadata_only_and_rejected_inputs(self):
        apk = self.archive("other.apk", {"AndroidManifest.xml": manifest()})
        result = inventory.inspect_build([apk], "android", _APP)
        self.assertEqual(result["coverage"], "unknown")
        self.assertEqual(result["signals"], [])
        for limit in ("_MAX_MANIFEST", "_MAX_ENTRIES", "_MAX_BYTES"):
            with patch.object(inventory, limit, 0), self.assertRaises(ProviderError):
                inventory.inspect_build([apk], "android", _APP)
        bad = self.root / "private-bad.apk"
        bad.write_bytes(b"not an archive")
        for path in [
            bad,
            self.root / "private-missing.apk",
            self.archive("private.apk", {}),
            self.archive("private-binary.apk", {"AndroidManifest.xml": b"\x03\0"}),
            self.archive("private-xml.apk", {"AndroidManifest.xml": "<manifest>"}),
        ]:
            with self.assertRaises(ProviderError) as error:
                inventory.inspect_build([path], "android", _APP)
            self.assertNotIn("private", str(error.exception))
