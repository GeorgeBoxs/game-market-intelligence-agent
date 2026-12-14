"""Read-only product research on local builds. References are hints, never runtime evidence."""

import hashlib
import os
import plistlib
import re
import stat
import struct
import zipfile
import zlib
from contextlib import ExitStack
from pathlib import Path
from typing import BinaryIO
from xml.etree import ElementTree
from xml.parsers.expat import ExpatError

from .models import ProviderError

_MIB = 1024 * 1024
_MAX_BYTES = 2 * 1024 * _MIB
_MAX_PARTS = 32
_MAX_ENTRIES = 32_768
_MAX_MANIFEST = 2 * _MIB
_MAX_SAMPLE = 64 * _MIB
_CHUNK = 256 * 1024
_INVALID = "Use a readable local APK, matching split APKs with one base, or a single IPA."
_MISMATCH = "The build does not match the selected app or contains inconsistent APK parts."

# Only these closed labels can leave the scanner. Avoid generic terms like 'time' or 'item'.
_SIGNALS = {
    "movement_cost": ("movecost", "movementcost", "move_cost", "costpermove"),
    "resource_gain": ("resourcegain", "gainresource", "addresource", "resource_reward"),
    "crafting": ("crafting", "craftrecipe", "craftitem"),
    "upgrades": ("upgradecost", "upgradelevel", "upgrade_cost"),
    "energy": ("maxenergy", "energycost", "energyregen", "energy_cost", "staminacost"),
    "timer": ("cooldown", "countdowntimer", "speeduptimer"),
    "rewarded_ads": ("rewardedvideo", "rewardedad", "rewarded_ad"),
    "store": ("inapppurchase", "purchaseproduct", "shopoffer", "starterpack", "iapmanager"),
    "currency": ("softcurrency", "hardcurrency", "addcoins", "coinbalance", "gemcost"),
    "map_generation": ("generatemap", "mapgenerator", "newmap", "proceduralmap"),
    "daily_reward": ("dailyreward", "daily_reward", "loginbonus"),
    "battle_pass": ("battlepass", "seasonpass", "battle_pass"),
    "inventory": ("inventoryslot", "inventoryitem", "inventorymanager"),
    "tutorial": ("tutorialstep", "tutorialmanager", "tutorialcomplete", "tutorial_start"),
    "quests": ("questreward", "questmanager", "dailyquest", "completequest"),
    "social": ("guildmember", "clanchat", "invitefriend", "friendrequest"),
    "random_reward": ("lootbox", "gachadraw", "randomreward", "loottable"),
}
_SDKS = {
    "Google Mobile Ads": ("com.google.android.gms.ads.", "googlemobileads", "gadmobileads"),
    "Unity Ads": ("com.unity3d.ads.", "unityengine.advertisements", "unityads.framework"),
    "AppLovin": ("com.applovin.", "applovinsdk"),
    "AppsFlyer": ("com.appsflyer.", "appsflyerlib"),
    "Firebase Analytics": ("com.google.firebase.analytics", "firebaseanalytics"),
    "Adjust": ("com.adjust.sdk.", "adjustsdk"),
    "ironSource": ("com.ironsource.", "ironsourcesdk"),
    "Facebook SDK": ("com.facebook.appevents", "com.facebook.facebooksdk", "fbsdkcorekit"),
    "Unity IAP": ("unityengine.purchasing", "unity.purchasing"),
    "Google Play Billing": ("com.android.billingclient.", "com.android.vending.billing"),
}
_MARKERS = {
    label: tuple(word.encode() for word in words) for label, words in (_SIGNALS | _SDKS).items()
}


def _match(data: bytes, found: set[str]) -> None:
    data = data.lower().replace(b"/", b".")
    for label, tokens in _MARKERS.items():
        if label not in found and any(token in data for token in tokens):
            found.add(label)


def _pool_text(pool: bytes, index: int) -> str:
    """Read just one bounded Android string pool entry (UTF-8 or UTF-16LE)."""
    header = struct.unpack_from("<H", pool, 2)[0]
    count, _, flags, start = struct.unpack_from("<4I", pool, 8)
    if header < 28 or index >= count or not header + 4 * count <= start < len(pool):
        raise ValueError
    pos = start + struct.unpack_from("<I", pool, header + index * 4)[0]
    if flags & 0x100:
        pos += 2 if pool[pos] & 0x80 else 1  # UTF-16 code unit count
        length = pool[pos]
        pos += 1
        if length & 0x80:
            length = ((length & 0x7F) << 8) | pool[pos]
            pos += 1
        encoding = "utf-8"
    else:
        length = 2 * struct.unpack_from("<H", pool, pos)[0]
        pos += 2
        encoding = "utf-16-le"
    if length > 1024 or pos + length > len(pool):
        raise ValueError
    return pool[pos : pos + length].decode(encoding)


def _android_root(data: bytes) -> dict[str, str]:
    """Read only the manifest root and selected attributes, including binary Android XML."""
    if data.lstrip().startswith(b"<"):
        if b"<!" in data.upper() or b"\0" in data:
            raise ValueError
        root = ElementTree.fromstring(data)
        if root.tag != "manifest":
            raise ValueError
        attrs = {}
        for key, value in root.attrib.items():
            field = key.removeprefix("{http://schemas.android.com/apk/res/android}")
            if field in {"package", "split", "versionCode", "versionName"}:
                if field in attrs or len(value) > 1024:
                    raise ValueError
                attrs[field] = value
        return attrs

    kind, pos, total = struct.unpack_from("<HHI", data)
    if kind != 3 or pos < 8 or total != len(data):
        raise ValueError
    pool = b""
    while pos < total:
        kind, header, size = struct.unpack_from("<HHI", data, pos)
        if not 8 <= header <= size <= total - pos:
            raise ValueError
        if kind == 1:
            pool = data[pos : pos + size]
        if kind == 0x102:  # RES_XML_START_ELEMENT_TYPE
            node = data[pos + header : pos + size]
            name, start, stride, count = struct.unpack_from("<IHHH", node, 4)
            if _pool_text(pool, name) != "manifest" or min(start, stride) < 20:
                raise ValueError
            if count > 128 or start + count * stride > len(node):
                raise ValueError
            attrs = {}
            for offset in range(start, start + count * stride, stride):
                key, raw, value_type, value = struct.unpack_from("<II3xBI", node, offset + 4)
                key = _pool_text(pool, key)
                if key not in {"package", "versionCode", "versionName", "split"}:
                    continue
                if key in attrs:
                    raise ValueError
                if raw != 0xFFFFFFFF or value_type == 3:
                    attrs[key] = _pool_text(pool, value if raw == 0xFFFFFFFF else raw)
                elif value_type in (16, 17):
                    attrs[key] = str(value)
                elif key != "versionName":  # A resource reference may need resources.arsc.
                    raise ValueError
            return attrs
        pos += size
    raise ValueError


def _fingerprint(stream: BinaryIO, remaining: int) -> tuple[bytes, os.stat_result]:
    info = os.fstat(stream.fileno())
    if not stat.S_ISREG(info.st_mode) or info.st_size < 22:
        raise ProviderError(_INVALID)
    if info.st_size > remaining:
        raise ProviderError("Builds must be at most 2 GiB in total.")

    # Bound directory allocations before ZipFile opens the archive. Classic ZIP only.
    tail_size = 65_535 + 22 + 20  # maximum comment, end record and ZIP64 locator
    stream.seek(max(0, info.st_size - tail_size))
    tail = stream.read(tail_size)
    pos = tail.rfind(b"PK\x05\x06")
    if pos < 0 or tail[pos - 20 : pos - 16] == b"PK\x06\x07":
        raise ValueError
    count, directory_bytes, _, comment = struct.unpack_from("<HIIH", tail, pos + 10)
    if pos + 22 + comment != len(tail) or count > _MAX_ENTRIES or directory_bytes > 4 * _MIB:
        raise ValueError

    digest = hashlib.sha256()
    stream.seek(0)
    left = info.st_size
    while left:
        chunk = stream.read(min(_MIB, left))
        if not chunk:
            raise ProviderError(_INVALID)
        digest.update(chunk)
        left -= len(chunk)
    return digest.digest(), info


def _readable(entry: zipfile.ZipInfo) -> bool:
    return not entry.flag_bits & 1 and entry.compress_type in {
        zipfile.ZIP_STORED,
        zipfile.ZIP_DEFLATED,
    }


def _manifest(archive: zipfile.ZipFile, store: str, app_id: str, found: set[str]) -> dict:
    entries = archive.infolist()
    if len(entries) > _MAX_ENTRIES or len({e.filename for e in entries}) != len(entries):
        raise ProviderError(_INVALID)
    if store == "android":
        entry = archive.getinfo("AndroidManifest.xml")
    else:
        (entry,) = [
            e for e in entries if re.fullmatch(r"Payload/[^/]+\.app/Info\.plist", e.filename)
        ]
    if not _readable(entry) or entry.file_size > _MAX_MANIFEST:
        raise ProviderError(_INVALID)
    with archive.open(entry) as source:
        data = source.read(_MAX_MANIFEST)
    if len(data) != entry.file_size:
        raise ProviderError(_INVALID)
    if store == "android":
        attrs = _android_root(data)
        if attrs.get("package") != app_id:
            raise ProviderError(_MISMATCH)
        _match(data.replace(b"\0", b""), found)
        return attrs
    info = plistlib.loads(data)
    if (
        not isinstance(info, dict)
        or not isinstance(info.get("CFBundleIdentifier"), str)
        or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.-]{0,254}", info["CFBundleIdentifier"])
    ):
        raise ProviderError(_INVALID)
    if not app_id.isdecimal() and info["CFBundleIdentifier"] != app_id:
        raise ProviderError(_MISMATCH)
    # Presence of configuration keys is a hint only. Their values may be sensitive.
    if "GADApplicationIdentifier" in info:
        found.add("Google Mobile Ads")
    if "FacebookAppID" in info:
        found.add("Facebook SDK")
    return {"versionName": info.get("CFBundleShortVersionString")}


def _sample(archive: zipfile.ZipFile, found: set[str], budget: int) -> int:
    # Inspect Unity metadata first so a large localization file cannot exhaust the sample.
    def priority(entry: zipfile.ZipInfo) -> int:
        name = entry.filename.lower()
        if name.rsplit("/", 1)[-1] in {"global-metadata.dat", "assembly-csharp.dll"}:
            return 0
        if re.fullmatch(r"classes[0-9]*\.dex", name):
            return 1
        if name.startswith(("assets/", "payload/")) and name.endswith((".json", ".csv", ".xml")):
            return 2
        return 3

    ordered = sorted(((priority(e), e) for e in archive.infolist()), key=lambda pair: pair[0])
    for rank, entry in ordered:
        name = entry.filename.lower()
        leaf = name.rsplit("/", 1)[-1]
        if leaf in {"libunity.so", "unityframework", "globalgamemanagers", "assembly-csharp.dll"}:
            found.add("Unity")
        if leaf in {"libil2cpp.so", "global-metadata.dat"}:
            found.add("IL2CPP")
        if leaf in {
            "assembly-csharp.dll",
            "libmonobdwgc-2.0.so",
            "libmono.so",
            "libmonosgen-2.0.so",
        }:
            found.add("Mono")
        if "/frameworks/" in name:
            _match(name.encode(), found)
        if not budget or rank == 3 or not _readable(entry):
            continue
        with archive.open(entry) as source:
            overlap = b""
            while budget:
                chunk = source.read(min(_CHUNK, budget))
                if not chunk:
                    break
                budget -= len(chunk)
                _match(overlap + chunk, found)
                overlap = chunk[-64:]
    return budget


def inspect_build(paths: list[Path], store: str, app_id: str) -> dict:
    """Summarize declared identity and sampled references, without extracting any files."""
    suffix = {"android": ".apk", "ios": ".ipa"}.get(store)
    if not suffix or not 1 <= len(paths) <= (_MAX_PARTS if store == "android" else 1):
        raise ProviderError(_INVALID)
    if not isinstance(app_id, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,254}", app_id):
        raise ProviderError(_INVALID)
    found = set()
    budget = _MAX_SAMPLE
    manifests = []
    try:
        with ExitStack() as stack:
            parts = {}
            remaining = _MAX_BYTES
            for path in paths:
                if (
                    not isinstance(path, Path)
                    or path.suffix.lower() != suffix
                    or not path.is_file()
                ):
                    raise ProviderError(_INVALID)
                stream = stack.enter_context(path.open("rb"))
                digest, info = _fingerprint(stream, remaining)
                remaining -= info.st_size
                if digest in parts:
                    raise ProviderError(_MISMATCH)
                parts[digest] = stream, info
            # A stable order also keeps sampled references independent of CLI argument order.
            for digest in sorted(parts):
                stream, info = parts[digest]
                with zipfile.ZipFile(stream) as archive:
                    manifests.append(_manifest(archive, store, app_id, found))
                    budget = _sample(archive, found, budget)
                final = os.fstat(stream.fileno())
                if final.st_size != info.st_size or final.st_mtime_ns != info.st_mtime_ns:
                    raise ProviderError(_INVALID)
    except (
        OSError,
        EOFError,
        ValueError,
        RuntimeError,
        TypeError,
        LookupError,
        OverflowError,
        struct.error,
        zipfile.BadZipFile,
        zlib.error,
        ElementTree.ParseError,
        plistlib.InvalidFileException,
        ExpatError,
    ):
        raise ProviderError(_INVALID) from None

    splits = {m.get("split", "") for m in manifests}
    codes = {m.get("versionCode") for m in manifests}
    versions = {m["versionName"] for m in manifests if isinstance(m.get("versionName"), str)}
    if (
        "" not in splits
        or len(splits) != len(paths)
        or len(codes) != 1
        or len(versions) > 1
        or (len(paths) > 1 and None in codes)
    ):
        raise ProviderError(_MISMATCH)
    version = next(iter(versions), "")
    if not re.fullmatch(
        r"[0-9]{1,10}(?:\.[0-9]{1,10}){0,4}(?:-?(?:alpha|beta|rc)[0-9]{0,4})?", version
    ):
        version = None
    backends = found & {"Mono", "IL2CPP"}
    fingerprint = (
        next(iter(parts)) if len(parts) == 1 else hashlib.sha256(b"".join(sorted(parts))).digest()
    )
    return {
        "sha256": fingerprint.hex(),
        "parts": len(parts),
        "version": version,
        "identity_verified": store == "android" or not app_id.isdecimal(),
        "coverage": "partial" if budget < _MAX_SAMPLE or found else "unknown",
        "engine": "Unity" if "Unity" in found or "IL2CPP" in found else "unknown",
        "backend": next(iter(backends)) if len(backends) == 1 else "unknown",
        "signals": sorted(found.intersection(_SIGNALS)),
        "sdks": sorted(found.intersection(_SDKS)),
    }
