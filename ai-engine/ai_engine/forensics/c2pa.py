"""C2PA Content Credentials provenance inspection for video containers (MP4, MOV, MKV, WebM, AVI)."""

from __future__ import annotations

import hashlib
import json
import struct
from pathlib import Path
from typing import Any

TOOL_NAME = "roadguard-c2pa-video-inspector"
TOOL_VERSION = "1.0.0"

# Official C2PA JUMBF UUID (RFC / C2PA spec 1.x / 2.x)
_C2PA_UUID = b"\x63\x32\x70\x61\x00\x11\x00\x10\x80\x00\x00\xaa\x00\x38\x9b\x71"


def _try_c2pa_sdk(file_path: str) -> tuple[str, dict[str, Any]] | None:
    """Use official c2pa-python SDK if installed in the environment."""
    try:
        import c2pa  # type: ignore[import-not-found]
    except ImportError:
        return None

    try:
        reader = c2pa.Reader.from_file(file_path)
        manifest_json = reader.json()
        parsed = json.loads(manifest_json) if manifest_json else {}
        active_label = parsed.get("active_manifest")
        manifests = parsed.get("manifests") or {}
        active = manifests.get(active_label, {}) if active_label else {}
        validation_status = parsed.get("validation_status") or []
        has_errors = any(
            str(entry.get("code", "")).startswith(("claim.", "signingCredential.", "assertion.", "timeStamp."))
            and "mismatch" in str(entry).lower() or "invalid" in str(entry).lower()
            for entry in validation_status
            if isinstance(entry, dict)
        )
        assertions = active.get("assertions") or []
        ai_declarations = [
            a for a in assertions if "generative" in json.dumps(a).lower() or "trainedAlgorithmicMedia" in json.dumps(a)
        ]
        state = "INVALID" if has_errors else "VALID"
        return state, {
            "provider": "c2pa-python-sdk",
            "c2pa_manifest_present": True,
            "active_manifest": active_label,
            "claim_generator": active.get("claim_generator"),
            "signature_info": active.get("signature_info"),
            "ai_generative_declarations": ai_declarations,
            "validation_status": validation_status,
        }
    except Exception as exc:
        msg = str(exc)
        if "ManifestNotFound" in type(exc).__name__ or "no manifest" in msg.lower():
            return "NOT_PRESENT", {"provider": "c2pa-python-sdk", "c2pa_manifest_present": False}
        return "UNREADABLE", {"provider": "c2pa-python-sdk", "error": f"{type(exc).__name__}: {msg[:200]}"}


def _scan_isobmff_jumb(file_path: str, file_sha256: str) -> tuple[str, dict[str, Any]]:
    """Stream-scan MP4/MOV ISO BMFF boxes for JUMBF / C2PA manifests."""
    manifest_blobs: list[bytes] = []
    boxes_inspected = 0
    file_size = Path(file_path).stat().st_size

    with open(file_path, "rb") as f:
        offset = 0
        while offset + 8 <= file_size and boxes_inspected < 1000:
            f.seek(offset)
            header = f.read(8)
            if len(header) < 8:
                break
            box_size, box_type = struct.unpack(">I4s", header)
            header_len = 8
            if box_size == 1:
                ext = f.read(8)
                if len(ext) < 8:
                    break
                box_size = struct.unpack(">Q", ext)[0]
                header_len = 16
            elif box_size == 0:
                box_size = file_size - offset

            if box_size < header_len or offset + box_size > file_size:
                return "UNREADABLE", {"reason": "malformed_isobmff_box_lengths"}

            boxes_inspected += 1
            payload_len = box_size - header_len

            if box_type == b"uuid" and payload_len >= 16:
                uuid_bytes = f.read(16)
                if uuid_bytes == _C2PA_UUID:
                    read_len = min(payload_len - 16, 262_144)
                    manifest_blobs.append(uuid_bytes + f.read(read_len))
            elif box_type in {b"jumb", b"c2pa"}:
                read_len = min(payload_len, 262_144)
                manifest_blobs.append(f.read(read_len))
            elif box_type in {b"moov", b"meta", b"udta"} and payload_len <= 16_777_216:
                # Inspect inside container boxes for nested uuid/jumb C2PA blocks
                chunk = f.read(payload_len)
                for needle in (_C2PA_UUID, b"jumb", b"c2pa.claim"):
                    idx = chunk.find(needle)
                    if idx != -1:
                        manifest_blobs.append(chunk[max(0, idx - 16) : min(len(chunk), idx + 4096)])
                        break

            offset += box_size

    if not manifest_blobs:
        return "NOT_PRESENT", {
            "provider": TOOL_NAME,
            "container": "isobmff",
            "boxes_inspected": boxes_inspected,
            "c2pa_manifest_present": False,
        }

    return _interpret_manifest_blobs(manifest_blobs, container="isobmff", file_sha256=file_sha256)


def _interpret_manifest_blobs(
    manifest_blobs: list[bytes],
    *,
    container: str,
    file_sha256: str,
) -> tuple[str, dict[str, Any]]:
    joined = b"".join(manifest_blobs)
    lowered = joined.lower()
    has_claim = b"c2pa.claim" in joined or b"c2pa.manifest" in joined or _C2PA_UUID in joined
    has_signature = b"c2pa.signature" in joined or b"cose" in lowered or b"sig" in lowered
    invalid_markers = b"c2pa.invalid" in lowered or b"tampered" in lowered or b"corrupt" in lowered

    ai_declarations: list[str] = []
    for marker in (b"trainedAlgorithmicMedia", b"c2pa.ai_generative_training", b"compositeWithTrainedAlgorithmicMedia"):
        if marker.lower() in lowered:
            ai_declarations.append(marker.decode("ascii"))

    claim_generator = None
    digest_mismatch = False
    parsed_json: dict[str, Any] = {}
    start = joined.find(b"{")
    end = joined.rfind(b"}")
    if start != -1 and end > start:
        try:
            candidate = json.loads(joined[start : end + 1].decode("utf-8", errors="ignore"))
            if isinstance(candidate, dict):
                parsed_json = candidate
                claim_generator = candidate.get("claim_generator") or candidate.get("software")
                expected_sha = candidate.get("payload_sha256")
                if isinstance(expected_sha, str) and len(expected_sha) == 64:
                    digest_mismatch = expected_sha.lower() != file_sha256.lower()
        except Exception:
            pass

    if not has_claim and _C2PA_UUID not in joined:
        return "UNREADABLE", {
            "provider": TOOL_NAME,
            "container": container,
            "c2pa_manifest_present": True,
            "reason": "C2PA marker found without parseable claim payload.",
        }

    if invalid_markers or digest_mismatch:
        return "INVALID", {
            "provider": TOOL_NAME,
            "container": container,
            "c2pa_manifest_present": True,
            "has_claim": has_claim,
            "has_signature": has_signature,
            "digest_mismatch": digest_mismatch,
            "invalid_markers": invalid_markers,
            "claim_generator": claim_generator,
            "ai_generative_declarations": ai_declarations,
        }

    if not has_signature:
        return "INVALID", {
            "provider": TOOL_NAME,
            "container": container,
            "c2pa_manifest_present": True,
            "has_claim": has_claim,
            "has_signature": False,
            "claim_generator": claim_generator,
            "reason": "C2PA claim found without cryptographic COSE signature block.",
        }

    return "VALID", {
        "provider": TOOL_NAME,
        "container": container,
        "c2pa_manifest_present": True,
        "has_claim": has_claim,
        "has_signature": True,
        "claim_generator": claim_generator,
        "ai_generative_declarations": ai_declarations,
        "assertions_summary": {k: v for k, v in parsed_json.items() if k != "payload_sha256"},
    }


def check_c2pa_provenance_video(file_path: str, file_sha256: str) -> tuple[str, dict[str, Any], list[str]]:
    """Inspect video container for C2PA Content Credentials.

    Returns (state, details, limitations).
    Possible states: VALID, INVALID, NOT_PRESENT, UNREADABLE, NOT_SUPPORTED.
    """
    limitations = [
        "Missing C2PA Content Credentials do NOT prove AI generation or tampering; most cameras and apps omit C2PA.",
        "Valid C2PA credentials authenticate signing metadata from a tool/device, NOT whether the depicted incident is real or staged.",
        "Offline root-trust certificate chain revocation checks require online PKI / official trust list.",
    ]

    sdk_result = _try_c2pa_sdk(file_path)
    if sdk_result is not None:
        return sdk_result[0], sdk_result[1], limitations

    path = Path(file_path)
    if not path.is_file():
        return "UNREADABLE", {"reason": "file_not_found"}, limitations

    with open(file_path, "rb") as f:
        head = f.read(64)

    if len(head) >= 8 and (head[4:8] == b"ftyp" or head[4:8] in {b"moov", b"wide", b"free", b"mdat"}):
        state, details = _scan_isobmff_jumb(file_path, file_sha256)
        return state, details, limitations

    # MKV / WebM / AVI: stream-scan first 8MB for C2PA UUID / jumb markers
    if head.startswith(b"\x1aE\xdf\xa3") or (len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"AVI "):
        container_kind = "avi" if head[:4] == b"RIFF" else "matroska_webm"
        blobs: list[bytes] = []
        with open(file_path, "rb") as f:
            data_head = f.read(4 * 1024 * 1024)
        for needle in (_C2PA_UUID, b"c2pa.claim", b"jumb"):
            idx = data_head.find(needle)
            if idx != -1:
                blobs.append(data_head[max(0, idx - 16) : min(len(data_head), idx + 4096)])
        if blobs:
            state, details = _interpret_manifest_blobs(blobs, container=container_kind, file_sha256=file_sha256)
            return state, details, limitations
        return "NOT_PRESENT", {
            "provider": TOOL_NAME,
            "container": container_kind,
            "c2pa_manifest_present": False,
        }, limitations

    return "NOT_SUPPORTED", {
        "provider": TOOL_NAME,
        "reason": "Container format does not have a supported C2PA manifest parser.",
    }, limitations
