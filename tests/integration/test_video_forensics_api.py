"""Integration tests for Video Authenticity & Forensics API, RLS, RBAC, and Duplicates."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import cv2
import numpy as np

POLICE = "ops@demo.roadguard.ai"
REVIEWER = "reviewer@demo.roadguard.ai"
AUDITOR = "auditor@demo.roadguard.ai"
ISOLATION = "ops@isolation.roadguard.ai"


def _make_sample_mp4(path: Path, *, offset: int = 0) -> bytes:
    rng = np.random.default_rng(100 + offset)
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 15.0, (256, 192))
    assert writer.isOpened()
    for i in range(18):
        frame = np.full((192, 256, 3), 60 + i * 3, dtype=np.uint8)
        frame = np.clip(frame.astype(np.int16) + rng.integers(-6, 6, frame.shape), 0, 255).astype(np.uint8)
        cv2.rectangle(frame, (20 + i * 8, 70), (60 + i * 8, 120), (30, 180, 220), -1)
        writer.write(frame)
    writer.release()
    return path.read_bytes()


def test_full_video_forensics_lifecycle_duplicates_rbac_and_isolation(client, login_as, tmp_path) -> None:
    clip_bytes = _make_sample_mp4(tmp_path / "incident_clip.mp4")

    login_as(POLICE)
    cameras = client.get("/api/v1/cameras").json()["data"]
    assert cameras
    camera_id = cameras[0]["id"]

    reported_dt = (datetime.now(UTC) - timedelta(days=2)).isoformat()
    # 1. Create upload URL with full incident/location/source provenance metadata
    up = client.post(
        "/api/v1/videos/upload-url",
        json={
            "filename": "saheed_nagar_clip.mp4",
            "content_type": "video/mp4",
            "file_size_bytes": len(clip_bytes),
            "camera_id": camera_id,
            "incident_category": "collision_candidate",
            "upload_source": "cctv_export",
            "reported_latitude": 20.2961,
            "reported_longitude": 85.8245,
            "reported_location_label": "Saheed Nagar Square",
            "reported_incident_at": reported_dt,
        },
    )
    assert up.status_code == 201, up.text
    video_id = up.json()["data"]["video_id"]

    put_resp = client.put(up.json()["data"]["upload_url"], content=clip_bytes, headers={"content-type": "video/mp4"})
    assert put_resp.status_code == 204, put_resp.text

    completed = client.post(f"/api/v1/videos/{video_id}/complete-upload")
    assert completed.status_code == 200, completed.text
    vdata = completed.json()["data"]
    original_sha = vdata["checksum_sha256"]
    assert original_sha
    assert vdata["uploaded_at"] is not None

    # 2. Run inline forensic verification explicitly
    analyze = client.post(
        f"/api/v1/videos/{video_id}/forensics/analyze",
        json={"force": True, "run_visual_check": False, "async_job": False},
    )
    assert analyze.status_code == 200, analyze.text

    bundle_resp = client.get(f"/api/v1/videos/{video_id}/forensics")
    assert bundle_resp.status_code == 200, bundle_resp.text
    bundle = bundle_resp.json()["data"]
    report = bundle["report"]
    checks = bundle["checks"]
    assert report["original_sha256"] == original_sha
    assert report["camera_id"] == camera_id
    assert len(checks) == 9
    check_types = {c["check_type"] for c in checks}
    assert {
        "video_metadata",
        "video_ai_generation",
        "video_temporal_consistency",
        "video_manipulation",
        "video_audio",
        "digital_provenance",
        "video_duplicate",
        "video_location_time",
        "video_source",
    }.issubset(check_types)

    # Confirm signed frame URL works if frames were extracted
    if report["extracted_frames"]:
        fno = report["extracted_frames"][0]["frame_number"]
        furl = client.get(f"/api/v1/videos/{video_id}/forensics/frames/{fno}/url")
        assert furl.status_code == 200, furl.text
        img_resp = client.get(furl.json()["data"]["url"])
        assert img_resp.status_code == 200

    # 3. Upload exact duplicate video and assert duplicate detection links earlier upload
    up2 = client.post(
        "/api/v1/videos/upload-url",
        json={
            "filename": "reupload_duplicate.mp4",
            "content_type": "video/mp4",
            "file_size_bytes": len(clip_bytes),
            "upload_source": "user_upload",
        },
    )
    assert up2.status_code == 201
    vid2 = up2.json()["data"]["video_id"]
    assert client.put(up2.json()["data"]["upload_url"], content=clip_bytes, headers={"content-type": "video/mp4"}).status_code == 204
    assert client.post(f"/api/v1/videos/{vid2}/complete-upload").status_code == 200
    assert (
        client.post(
            f"/api/v1/videos/{vid2}/forensics/analyze",
            json={"force": True, "run_visual_check": False, "async_job": False},
        ).status_code
        == 200
    )
    rep2 = client.get(f"/api/v1/videos/{vid2}/forensics").json()["data"]["report"]
    assert rep2["duplicate_match_kind"] == "exact_match"
    assert rep2["exact_duplicate_video_id"] == video_id
    assert rep2["camera_id"] is None  # NEVER fabricate camera ID for user upload

    # 4. RBAC: auditor must be blocked from submitting human review verdict (403)
    login_as(AUDITOR)
    denied = client.post(
        f"/api/v1/videos/{video_id}/forensics/review",
        json={"decision": "accepted", "notes": "Auditor should not be permitted to verify."},
    )
    assert denied.status_code == 403

    # 5. Reviewer submits valid verdict -> audit trail & review history recorded
    login_as(REVIEWER)
    rev = client.post(
        f"/api/v1/videos/{video_id}/forensics/review",
        json={"decision": "accepted", "notes": "Reviewed keyframes and camera telemetry; consistent."},
    )
    assert rev.status_code == 200, rev.text
    assert rev.json()["data"]["decision"] == "accepted"

    bundle_after = client.get(f"/api/v1/videos/{video_id}/forensics").json()["data"]
    assert bundle_after["report"]["human_verdict"] == "accepted"
    assert len(bundle_after["reviews"]) >= 1

    # Summary endpoint
    summ = client.get("/api/v1/videos/forensics/summary")
    assert summ.status_code == 200
    assert summ.json()["data"]["total_reports"] >= 2

    # 6. Cross-tenant RLS isolation: isolation tenant gets 404
    login_as(ISOLATION)
    iso_get = client.get(f"/api/v1/videos/{video_id}/forensics")
    assert iso_get.status_code == 404
    iso_rev = client.post(
        f"/api/v1/videos/{video_id}/forensics/review",
        json={"decision": "rejected", "notes": "Cross-tenant access attempt."},
    )
    assert iso_rev.status_code == 404
