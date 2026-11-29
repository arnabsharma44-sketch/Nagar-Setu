"""Backend service for Video Authenticity & Forensic Analysis persistence, matching, and review."""

from __future__ import annotations

import logging
import math
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.audit import record_audit
from app.core.config import settings
from app.core.errors import NotFound, PermissionDenied, ValidationError
from app.models import (
    AIJob,
    Camera,
    CameraConnectionLog,
    CameraConnectionStatus,
    DuplicateMatchKind,
    Incident,
    JobStatus,
    ProvenanceState,
    User,
    Video,
    VideoForensicsCheckResult,
    VideoForensicsOverallStatus,
    VideoForensicsReport,
    VideoForensicsReviewDecision,
    VideoReviewHistory,
    VideoVerificationResult,
)
from app.services.evidence_verification import compare_location_with_accuracy, verify_visual_location_consistency
from app.services.events import publish_event
from app.services.storage import build_storage_key, get_storage

logger = logging.getLogger("roadguard.video_forensics")

_ANALYSIS_VERSION = "1.0.0"


def _hamming_hex(a: str | None, b: str | None) -> int | None:
    if not a or not b or len(a) != len(b):
        return None
    try:
        return (int(a, 16) ^ int(b, 16)).bit_count()
    except ValueError:
        return None


def _compare_frame_hash_sets_db(query_hashes: list[dict], cand_hashes: list[dict], max_hamming: int) -> float:
    if not query_hashes or not cand_hashes:
        return 0.0
    cand_full = [h.get("dhash") for h in cand_hashes if isinstance(h, dict) and h.get("dhash")]
    cand_center = [h.get("center_dhash") for h in cand_hashes if isinstance(h, dict) and h.get("center_dhash")]
    if not cand_full and not cand_center:
        return 0.0

    matched = 0
    for q in query_hashes:
        if not isinstance(q, dict):
            continue
        qf = q.get("dhash")
        qc = q.get("center_dhash")
        hit = False
        if qf:
            for cf in cand_full:
                d = _hamming_hex(qf, cf)
                if d is not None and d <= max_hamming:
                    hit = True
                    break
        if not hit and qc:
            for cc in cand_center:
                d = _hamming_hex(qc, cc)
                if d is not None and d <= max_hamming:
                    hit = True
                    break
        if hit:
            matched += 1
    return round(matched / max(1, len(query_hashes)), 4)


def _detect_duplicates(
    session: Session,
    *,
    organization_id: uuid.UUID,
    video: Video,
    file_sha256: str | None,
    video_fingerprint: str | None,
    frame_phashes: list[dict],
    audio_fingerprint: str | None,
) -> tuple[DuplicateMatchKind, uuid.UUID | None, list[dict[str, Any]], str]:
    """Check SHA-256, multi-frame perceptual hashes, video fingerprint, and audio fingerprint."""
    exact_match_id: uuid.UUID | None = None
    similar: list[dict[str, Any]] = []

    if file_sha256:
        exact_rows = session.execute(
            select(Video)
            .where(
                Video.organization_id == organization_id,
                Video.id != video.id,
                Video.checksum_sha256 == file_sha256,
            )
            .order_by(Video.created_at.asc())
        ).scalars().all()
        if exact_rows:
            first = exact_rows[0]
            exact_match_id = first.id
            for row in exact_rows[:10]:
                similar.append(
                    {
                        "video_id": str(row.id),
                        "original_filename": row.original_filename,
                        "uploaded_at": (row.uploaded_at or row.created_at).isoformat(),
                        "match_type": "exact_sha256",
                        "similarity": 1.0,
                        "incident_id": str(row.incident_id) if row.incident_id else None,
                    }
                )

    other_reports = session.execute(
        select(VideoForensicsReport, Video)
        .join(Video, Video.id == VideoForensicsReport.video_id)
        .where(
            VideoForensicsReport.organization_id == organization_id,
            VideoForensicsReport.video_id != video.id,
        )
        .order_by(Video.created_at.asc())
        .limit(200)
    ).all()

    seen_ids = {item["video_id"] for item in similar}
    threshold = settings.video_forensics_duplicate_phash_threshold

    for rep, cand_video in other_reports:
        cid_str = str(cand_video.id)
        if cid_str in seen_ids:
            continue

        match_reasons: list[str] = []
        best_sim = 0.0

        # Perceptual frame match (resilient to cropping/resizing via center_dhash)
        if frame_phashes and rep.frame_phashes:
            frac = _compare_frame_hash_sets_db(frame_phashes, list(rep.frame_phashes), max_hamming=threshold)
            if frac >= 0.45:
                match_reasons.append(f"frame_perceptual_match({int(frac * 100)}%)")
                best_sim = max(best_sim, frac)

        # Temporal-spatial 128-bit video fingerprint match
        if video_fingerprint and rep.video_fingerprint:
            dist = _hamming_hex(video_fingerprint, rep.video_fingerprint)
            if dist is not None and dist <= 22:
                fp_sim = round(1.0 - dist / 128.0, 3)
                match_reasons.append(f"video_fingerprint({int(fp_sim * 100)}%)")
                best_sim = max(best_sim, fp_sim)

        # Audio fingerprint match
        if audio_fingerprint and rep.audio_fingerprint:
            adist = _hamming_hex(audio_fingerprint, rep.audio_fingerprint)
            if adist is not None and adist <= 10:
                asim = round(1.0 - adist / 64.0, 3)
                match_reasons.append(f"audio_fingerprint({int(asim * 100)}%)")
                best_sim = max(best_sim, asim)

        if match_reasons:
            seen_ids.add(cid_str)
            similar.append(
                {
                    "video_id": cid_str,
                    "original_filename": cand_video.original_filename,
                    "uploaded_at": (cand_video.uploaded_at or cand_video.created_at).isoformat(),
                    "match_type": "+".join(match_reasons),
                    "similarity": best_sim,
                    "incident_id": str(cand_video.incident_id) if cand_video.incident_id else None,
                }
            )

    if exact_match_id is not None:
        return (
            DuplicateMatchKind.EXACT_MATCH,
            exact_match_id,
            similar,
            f"Exact SHA-256 duplicate of earlier submission ({similar[0]['original_filename']}, uploaded {similar[0]['uploaded_at']}).",
        )
    if similar:
        return (
            DuplicateMatchKind.POSSIBLE_SIMILAR_FOOTAGE,
            None,
            similar,
            f"Found {len(similar)} visually/acoustically similar earlier submission(s) despite possible crop or recompression.",
        )
    if not file_sha256 and not video_fingerprint and not frame_phashes:
        return (
            DuplicateMatchKind.INSUFFICIENT_COMPARISON_DATA,
            None,
            [],
            "Insufficient hash or fingerprint data extracted for duplicate comparison.",
        )
    return (
        DuplicateMatchKind.NO_MATCH_IDENTIFIED,
        None,
        [],
        "No matching exact or perceptually similar video found among prior submissions in this organization.",
    )


def _map_check_result(raw: str) -> VideoForensicsCheckResult:
    valid = {e.value for e in VideoForensicsCheckResult}
    if raw in valid:
        return VideoForensicsCheckResult(raw)
    if raw == "PARTIALLY_VERIFIED":
        return VideoForensicsCheckResult.INCONCLUSIVE
    return VideoForensicsCheckResult.INCONCLUSIVE


def analyze_and_persist_video_forensics(
    session: Session,
    *,
    organization_id: uuid.UUID,
    video_id: uuid.UUID,
    local_video_path: str,
    ai_job_id: uuid.UUID | None = None,
    run_visual_check: bool = False,
    progress_cb: Any | None = None,
) -> VideoForensicsReport:
    """Execute the full forensic analysis over an immutable local file copy and persist results."""
    from ai_engine.forensics.pipeline import run_forensic_pipeline

    video = session.get(Video, video_id)
    if video is None or video.organization_id != organization_id:
        raise NotFound("Video not found.")

    started_at = datetime.now(UTC)

    report = session.execute(
        select(VideoForensicsReport).where(
            VideoForensicsReport.organization_id == organization_id,
            VideoForensicsReport.video_id == video.id,
        )
    ).scalar_one_or_none()
    if report is None:
        report = VideoForensicsReport(
            organization_id=organization_id,
            video_id=video.id,
            ai_job_id=ai_job_id,
            job_status=JobStatus.RUNNING,
            job_progress=5,
            analysis_started_at=started_at,
            analysis_version=_ANALYSIS_VERSION,
        )
        session.add(report)
        session.flush()
    else:
        report.ai_job_id = ai_job_id or report.ai_job_id
        report.job_status = JobStatus.RUNNING
        report.job_progress = 5
        report.analysis_started_at = started_at
        report.error_details = None
        session.flush()

    pipe = run_forensic_pipeline(
        local_video_path,
        file_sha256=video.checksum_sha256 or "",
        sample_frames=settings.video_forensics_sample_frames,
        onnx_model_path=settings.video_ai_model_path,
        progress_cb=progress_cb,
    )
    meta = pipe.metadata

    # Store extracted timeline/flagged PNG thumbnails in private object storage (never overwrites original video)
    storage = get_storage()
    frame_records: list[dict[str, Any]] = []
    middle_frame_bytes: bytes | None = None
    for idx, art in enumerate(pipe.extracted_frames):
        key = build_storage_key(
            str(organization_id),
            "forensics",
            str(video.id),
            "frames",
            f"frame_{art.frame_number}.png",
        )
        storage.put_bytes(key, art.png_bytes, "image/png")
        frame_records.append(
            {
                "frame_number": art.frame_number,
                "timestamp_seconds": art.timestamp_seconds,
                "is_flagged": art.is_flagged,
                "flag_reasons": art.flag_reasons,
                "storage_key": key,
            }
        )
        if idx == len(pipe.extracted_frames) // 2:
            middle_frame_bytes = art.png_bytes

    # Source & Registered Camera verification
    camera: Camera | None = None
    cam_loc_snapshot: dict[str, Any] | None = None
    cam_health_snapshot: dict[str, Any] | None = None
    camera_serial: str | None = None
    if video.camera_id:
        camera = session.get(Camera, video.camera_id)
        if camera is not None and camera.organization_id == organization_id:
            camera_serial = camera.roadguard_serial or camera.camera_code
            cam_loc_snapshot = {
                "camera_id": str(camera.id),
                "camera_code": camera.camera_code,
                "roadguard_serial": camera.roadguard_serial,
                "name": camera.name,
                "latitude": camera.latitude,
                "longitude": camera.longitude,
                "street_address": camera.street_address,
            }
            recent_logs = session.execute(
                select(CameraConnectionLog)
                .where(CameraConnectionLog.camera_id == camera.id)
                .order_by(CameraConnectionLog.tested_at.desc())
                .limit(3)
            ).scalars().all()
            cam_health_snapshot = {
                "connection_status": camera.connection_status.value,
                "source_type": camera.source_type.value,
                "ownership_authorized": camera.ownership_authorized,
                "is_enabled": camera.is_enabled,
                "last_seen_at": camera.last_seen_at.isoformat() if camera.last_seen_at else None,
                "frame_count": int(camera.frame_count or 0),
                "recent_tests": [
                    {
                        "status": log.test_status.value,
                        "tested_at": log.tested_at.isoformat(),
                        "error_code": log.error_code,
                    }
                    for log in recent_logs
                ],
            }

    # Uploader info
    uploader = session.get(User, video.uploaded_by)
    uploader_label = uploader.email if uploader else str(video.uploaded_by)

    # Duplicate checks
    dup_kind, exact_dup_id, similar_list, dup_explanation = _detect_duplicates(
        session,
        organization_id=organization_id,
        video=video,
        file_sha256=video.checksum_sha256,
        video_fingerprint=pipe.video_fingerprint,
        frame_phashes=pipe.frame_phashes,
        audio_fingerprint=pipe.audio.audio_fingerprint,
    )

    # Location & Time consistency comparison
    ref_lat = video.reported_latitude
    ref_lon = video.reported_longitude
    if (ref_lat is None or ref_lon is None) and camera and camera.latitude is not None and camera.longitude is not None:
        ref_lat, ref_lon = camera.latitude, camera.longitude

    compare_lat = meta.gps_latitude if meta.gps_latitude is not None else (
        camera.latitude if camera and camera.latitude is not None else None
    )
    compare_lon = meta.gps_longitude if meta.gps_longitude is not None else (
        camera.longitude if camera and camera.longitude is not None else None
    )

    loc_status_res, dist_m, loc_msg = compare_location_with_accuracy(
        compare_lat,
        compare_lon,
        video.reported_latitude,
        video.reported_longitude,
        tolerance_m=settings.video_forensics_location_tolerance_meters,
    )

    visual_check_info: dict[str, Any] | None = None
    if run_visual_check and middle_frame_bytes is not None:
        v_res, v_reason, v_data = verify_visual_location_consistency(
            middle_frame_bytes,
            "image/png",
            reported_location_label=video.reported_location_label,
        )
        visual_check_info = {
            "result": v_res.value,
            "reasoning": v_reason,
            "details": v_data,
        }

    # Timestamp delta computation with explicit UTC disclosure
    expected_time = video.reported_incident_at or video.recorded_at
    upload_clock = video.uploaded_at or video.created_at
    ts_delta_s: float | None = None
    time_issues: list[str] = []
    if meta.creation_time_parsed and expected_time:
        expected_utc = expected_time.astimezone(UTC) if expected_time.tzinfo else expected_time.replace(tzinfo=UTC)
        ts_delta_s = round((meta.creation_time_parsed - expected_utc).total_seconds(), 2)
        if abs(ts_delta_s) > settings.video_forensics_time_tolerance_seconds:
            days = abs(ts_delta_s) / 86400.0
            time_issues.append(
                f"Container creation_time differs from reported incident time by {days:.1f} day(s) (UTC assumed for naive container tags)."
            )
    if meta.creation_time_parsed and upload_clock:
        up_utc = upload_clock.astimezone(UTC) if upload_clock.tzinfo else upload_clock.replace(tzinfo=UTC)
        # Allow minor 10-minute clock skew ahead of server clock
        if (meta.creation_time_parsed - up_utc).total_seconds() > 600:
            time_issues.append(
                "Container creation_time is ahead of backend upload server clock (>10 min clock skew or edited metadata)."
            )

    # Clear previous checks on re-run
    session.execute(
        delete(VideoVerificationResult).where(VideoVerificationResult.report_id == report.id)
    )

    checks: list[VideoVerificationResult] = []

    # Check 1: Video Metadata & File Integrity
    meta_corrupt = bool(meta.errors and meta.duration_seconds is None)
    if meta_corrupt:
        meta_res = VideoForensicsCheckResult.INCONSISTENT
        meta_exp = f"FFprobe failed to parse valid video streams ({', '.join(meta.errors)})."
    elif meta.creation_time or meta.video_codec:
        meta_res = VideoForensicsCheckResult.INCONSISTENT if time_issues else VideoForensicsCheckResult.CONSISTENT
        meta_exp = (
            " ".join(time_issues)
            if time_issues
            else (
                f"Container {meta.container_format or 'unknown'} ({meta.video_codec or 'unknown'}, "
                f"{meta.width or '?'}x{meta.height or '?'} @ {meta.fps or '?'} fps [{meta.frame_rate_mode}]) "
                "parsed cleanly."
            )
        )
    else:
        meta_res = VideoForensicsCheckResult.INSUFFICIENT_EVIDENCE
        meta_exp = "Essential container metadata tags are absent; missing metadata does not prove tampering."

    checks.append(
        VideoVerificationResult(
            organization_id=organization_id,
            report_id=report.id,
            video_id=video.id,
            check_type="video_metadata",
            result=meta_res,
            explanation=meta_exp,
            confidence=0.85 if not meta_corrupt else 0.9,
            model_version=f"ffprobe ({meta.ffprobe_version or 'system'})",
            relevant_timestamps=[],
            supporting_data=meta.to_summary_dict(),
            limitations=[
                "Video metadata (creation_time, encoder, GPS) can be altered or stripped by re-muxing.",
                "Container timestamps without offset assume UTC unless camera/device timezone is embedded.",
            ],
        )
    )

    # Check 2: AI-Generated Video Screening
    checks.append(
        VideoVerificationResult(
            organization_id=organization_id,
            report_id=report.id,
            video_id=video.id,
            check_type="video_ai_generation",
            result=_map_check_result(pipe.ai_generation.status),
            explanation=pipe.ai_generation.explanation,
            confidence=pipe.ai_generation.confidence,
            model_version=f"{pipe.ai_generation.model_name} v{pipe.ai_generation.model_version}",
            relevant_timestamps=pipe.ai_generation.flagged_timestamps,
            supporting_data=pipe.ai_generation.supporting_data,
            limitations=pipe.ai_generation.limitations,
        )
    )

    # Check 3: Temporal Consistency
    checks.append(
        VideoVerificationResult(
            organization_id=organization_id,
            report_id=report.id,
            video_id=video.id,
            check_type="video_temporal_consistency",
            result=_map_check_result(pipe.manipulation.temporal_status),
            explanation=pipe.manipulation.temporal_explanation,
            confidence=pipe.manipulation.confidence,
            model_version="roadguard-pts-frame-sequence v1.0.0",
            relevant_timestamps=pipe.manipulation.flagged_timestamps,
            supporting_data={
                "frame_rate_mode": meta.frame_rate_mode,
                "pts_backwards_jumps": meta.packet_stats.pts_backwards_jumps,
                "pts_gap_timestamps": meta.packet_stats.pts_gap_timestamps,
            },
            limitations=[
                "Variable frame-rate (VFR) mobile footage or dropped CCTV packets can create irregular frame intervals.",
            ],
        )
    )

    # Check 4: Manipulation Analysis
    checks.append(
        VideoVerificationResult(
            organization_id=organization_id,
            report_id=report.id,
            video_id=video.id,
            check_type="video_manipulation",
            result=_map_check_result(pipe.manipulation.status),
            explanation=pipe.manipulation.explanation,
            confidence=pipe.manipulation.confidence,
            model_version="roadguard-temporal-manipulation-analyzer v1.0.0",
            relevant_timestamps=pipe.manipulation.flagged_timestamps,
            supporting_data=pipe.manipulation.supporting_data,
            limitations=pipe.manipulation.limitations,
        )
    )

    # Check 5: Audio Verification
    checks.append(
        VideoVerificationResult(
            organization_id=organization_id,
            report_id=report.id,
            video_id=video.id,
            check_type="video_audio",
            result=_map_check_result(pipe.audio.status),
            explanation=pipe.audio.explanation,
            confidence=pipe.audio.confidence,
            model_version="ffmpeg-pcm-audio-analyzer v1.0.0",
            relevant_timestamps=sorted(
                {*pipe.audio.silence_dropout_timestamps, *pipe.audio.background_shift_timestamps}
            ),
            supporting_data=pipe.audio.supporting_data,
            limitations=pipe.audio.limitations,
        )
    )

    # Check 6: C2PA Provenance Check
    c2pa_state_enum = (
        ProvenanceState(pipe.c2pa_state)
        if pipe.c2pa_state in {p.value for p in ProvenanceState}
        else ProvenanceState.NOT_SUPPORTED
    )
    if c2pa_state_enum == ProvenanceState.VALID:
        c2pa_res = VideoForensicsCheckResult.VERIFIED
        c2pa_exp = "Valid C2PA Content Credentials manifest verified structurally. Note: proves signing metadata, not factual truth of scene."
    elif c2pa_state_enum == ProvenanceState.INVALID:
        c2pa_res = VideoForensicsCheckResult.INCONSISTENT
        c2pa_exp = "C2PA Content Credentials manifest present but signature/claim or digest validation failed."
    elif c2pa_state_enum == ProvenanceState.UNREADABLE:
        c2pa_res = VideoForensicsCheckResult.INCONCLUSIVE
        c2pa_exp = "C2PA manifest markers encountered but container payload could not be parsed cleanly."
    elif c2pa_state_enum == ProvenanceState.NOT_SUPPORTED:
        c2pa_res = VideoForensicsCheckResult.NOT_AVAILABLE
        c2pa_exp = "Container does not support C2PA parsing in this analyzer."
    else:
        c2pa_res = VideoForensicsCheckResult.INSUFFICIENT_EVIDENCE
        c2pa_exp = "No C2PA Content Credentials present in container (common for standard CCTV and consumer phones; absence is not suspicious)."

    checks.append(
        VideoVerificationResult(
            organization_id=organization_id,
            report_id=report.id,
            video_id=video.id,
            check_type="digital_provenance",
            result=c2pa_res,
            explanation=c2pa_exp,
            confidence=0.9 if c2pa_state_enum in {ProvenanceState.VALID, ProvenanceState.INVALID} else None,
            model_version="roadguard-c2pa-video-inspector v1.0.0",
            relevant_timestamps=[],
            supporting_data={"state": c2pa_state_enum.value, **pipe.c2pa_details},
            limitations=pipe.c2pa_limitations,
        )
    )

    # Check 7: Duplicate Video Detection
    if dup_kind == DuplicateMatchKind.EXACT_MATCH:
        dup_res = VideoForensicsCheckResult.INCONSISTENT
        dup_conf = 0.99
    elif dup_kind == DuplicateMatchKind.POSSIBLE_SIMILAR_FOOTAGE:
        dup_res = VideoForensicsCheckResult.HUMAN_REVIEW_REQUIRED
        dup_conf = 0.78
    elif dup_kind == DuplicateMatchKind.NO_MATCH_IDENTIFIED:
        dup_res = VideoForensicsCheckResult.CONSISTENT
        dup_conf = 0.85
    else:
        dup_res = VideoForensicsCheckResult.INSUFFICIENT_EVIDENCE
        dup_conf = None

    checks.append(
        VideoVerificationResult(
            organization_id=organization_id,
            report_id=report.id,
            video_id=video.id,
            check_type="video_duplicate",
            result=dup_res,
            explanation=dup_explanation,
            confidence=dup_conf,
            model_version="sha256+dhash64+temporal-fp128+audio-fp64 v1.0.0",
            relevant_timestamps=[],
            supporting_data={
                "match_kind": dup_kind.value,
                "exact_duplicate_video_id": str(exact_dup_id) if exact_dup_id else None,
                "matches": similar_list,
            },
            limitations=[
                "Heavy temporal speed-up/slow-down (>2x) or severe cropping (>50%) can evade perceptual similarity matching.",
            ],
        )
    )

    # Check 8: Location & Time Verification
    loc_mismatch = loc_status_res.value == "MISMATCH_DETECTED"
    if loc_mismatch or time_issues:
        lt_res = VideoForensicsCheckResult.INCONSISTENT
        lt_parts = []
        if loc_mismatch:
            lt_parts.append(f"Location mismatch: {loc_msg}")
        lt_parts.extend(time_issues)
        lt_exp = " ".join(lt_parts)
    elif loc_status_res.value == "CONSISTENT":
        lt_res = VideoForensicsCheckResult.CONSISTENT
        lt_exp = f"Location consistent ({loc_msg})." + (
            f" Container timestamp within {abs(ts_delta_s or 0):.0f}s of reported time (UTC assumed)."
            if ts_delta_s is not None
            else ""
        )
    else:
        lt_res = VideoForensicsCheckResult.INSUFFICIENT_EVIDENCE
        lt_exp = f"{loc_msg} Visual landmark clues are advisory only unless legible signs exist."

    checks.append(
        VideoVerificationResult(
            organization_id=organization_id,
            report_id=report.id,
            video_id=video.id,
            check_type="video_location_time",
            result=lt_res,
            explanation=lt_exp,
            confidence=0.8 if (loc_status_res.value == "CONSISTENT" or loc_mismatch or time_issues) else None,
            model_version="wgs84-haversine+utc-delta v1.0.0",
            relevant_timestamps=[],
            supporting_data={
                "reported_latitude": video.reported_latitude,
                "reported_longitude": video.reported_longitude,
                "reported_location_label": video.reported_location_label,
                "extracted_gps_latitude": meta.gps_latitude,
                "extracted_gps_longitude": meta.gps_longitude,
                "camera_latitude": camera.latitude if camera else None,
                "camera_longitude": camera.longitude if camera else None,
                "location_delta_meters": dist_m,
                "reported_incident_at": expected_time.isoformat() if expected_time else None,
                "extracted_creation_time": meta.creation_time_parsed.isoformat() if meta.creation_time_parsed else None,
                "server_uploaded_at": upload_clock.isoformat() if upload_clock else None,
                "timestamp_delta_seconds": ts_delta_s,
                "timezone_assumption": "Naive container timestamps without offset assume UTC.",
                "visual_check": visual_check_info,
            },
            limitations=[
                "Embedded container GPS tags can be stripped or modified; visual landmarks are used only when legible signs exist.",
                "Naive container timestamps interpret local camera clock values assuming UTC unless offset is present.",
            ],
        )
    )

    # Check 9: Source & Camera Verification
    if camera is not None:
        cam_healthy = camera.connection_status not in {
            CameraConnectionStatus.RETIRED,
            CameraConnectionStatus.CONNECTION_ERROR,
        }
        src_res = (
            VideoForensicsCheckResult.VERIFIED
            if (camera.roadguard_serial and camera.ownership_authorized and cam_healthy)
            else VideoForensicsCheckResult.HUMAN_REVIEW_REQUIRED
        )
        src_exp = (
            f"Linked to registered camera {camera_serial} ({camera.name}, status={camera.connection_status.value}, "
            f"ownership_authorized={camera.ownership_authorized}). Recording SHA-256 recorded. "
            "Note: registration/RTSP does not guarantee footage was not altered offline after export."
        )
    else:
        src_res = VideoForensicsCheckResult.INSUFFICIENT_EVIDENCE
        src_exp = (
            f"Recorded as USER UPLOAD (source={video.upload_source}, uploader={uploader_label}). "
            "No registered camera ID attached; ROADGUARD AI never fabricates a camera ID for user uploads."
        )

    checks.append(
        VideoVerificationResult(
            organization_id=organization_id,
            report_id=report.id,
            video_id=video.id,
            check_type="video_source",
            result=src_res,
            explanation=src_exp,
            confidence=0.85 if camera and camera.roadguard_serial else None,
            model_version="roadguard-registry-provenance v1.0.0",
            relevant_timestamps=[],
            supporting_data={
                "upload_source": video.upload_source,
                "uploader": uploader_label,
                "camera": cam_loc_snapshot,
                "camera_health": cam_health_snapshot,
                "original_sha256": video.checksum_sha256,
            },
            limitations=[
                "RTSP stream registration or upload link does not cryptographically authenticate offline exported files unless C2PA hardware signing is active.",
            ],
        )
    )

    for chk in checks:
        session.add(chk)

    # Determine overall 7-category advisory status (never bare REAL/FAKE)
    if meta_corrupt or c2pa_state_enum == ProvenanceState.INVALID or loc_mismatch or time_issues or dup_kind != DuplicateMatchKind.NO_MATCH_IDENTIFIED:
        overall = VideoForensicsOverallStatus.HUMAN_REVIEW_REQUIRED
    elif pipe.ai_generation.status == "AI_INDICATORS_DETECTED":
        overall = VideoForensicsOverallStatus.AI_INDICATORS_DETECTED
    elif pipe.manipulation.status == "MANIPULATION_INDICATORS_DETECTED":
        overall = VideoForensicsOverallStatus.MANIPULATION_INDICATORS_DETECTED
    elif pipe.ai_generation.status == "INCONCLUSIVE" or pipe.manipulation.status == "INCONCLUSIVE":
        overall = VideoForensicsOverallStatus.INCONCLUSIVE
    elif (
        (camera is not None and src_res == VideoForensicsCheckResult.VERIFIED)
        or c2pa_state_enum == ProvenanceState.VALID
    ):
        overall = VideoForensicsOverallStatus.VERIFIED_SOURCE
    elif meta_res == VideoForensicsCheckResult.INSUFFICIENT_EVIDENCE:
        overall = VideoForensicsOverallStatus.INSUFFICIENT_EVIDENCE
    else:
        overall = VideoForensicsOverallStatus.NO_STRONG_INDICATORS

    finished_at = datetime.now(UTC)
    limitations_summary = [
        "All forensic indicators are advisory findings, not factual or legal proof.",
        "Probability scores and spectral/temporal heuristics cannot conclusively prove authenticity.",
        "Human verification is mandatory before accepting, rejecting, or confirming any incident.",
    ]

    report.job_status = JobStatus.SUCCEEDED
    report.job_progress = 100
    report.analysis_completed_at = finished_at
    report.overall_status = overall
    report.ffprobe_metadata = meta.to_summary_dict()
    report.original_sha256 = video.checksum_sha256
    report.video_fingerprint = pipe.video_fingerprint
    report.frame_phashes = pipe.frame_phashes
    report.audio_fingerprint = pipe.audio.audio_fingerprint
    report.duplicate_match_kind = dup_kind
    report.exact_duplicate_video_id = exact_dup_id
    report.similar_videos = similar_list
    report.c2pa_state = c2pa_state_enum
    report.c2pa_details = pipe.c2pa_details
    report.reported_latitude = video.reported_latitude
    report.reported_longitude = video.reported_longitude
    report.reported_location_label = video.reported_location_label
    report.reported_incident_at = expected_time
    report.extracted_gps_latitude = meta.gps_latitude
    report.extracted_gps_longitude = meta.gps_longitude
    report.extracted_creation_time = meta.creation_time_parsed
    report.timestamp_delta_seconds = ts_delta_s
    report.location_delta_meters = dist_m
    report.camera_id = camera.id if camera else None
    report.camera_serial_snapshot = camera_serial
    report.camera_location_snapshot = cam_loc_snapshot
    report.camera_health_snapshot = cam_health_snapshot
    report.extracted_frames = frame_records
    report.limitations = limitations_summary

    # Also update backwards-compatible JSONB on videos.verification_result
    video.duration_seconds = video.duration_seconds or meta.duration_seconds
    video.width = video.width or meta.width
    video.height = video.height or meta.height
    video.frame_rate = video.frame_rate or meta.fps
    video.verification_result = {
        "file_integrity": "invalid" if meta_corrupt else "valid",
        "metadata_status": "available" if meta.creation_time or meta.video_codec else "unavailable",
        "duration_seconds": meta.duration_seconds,
        "frame_rate": meta.fps,
        "resolution": f"{meta.width}x{meta.height}" if meta.width and meta.height else None,
        "has_audio": meta.has_audio,
        "codec": meta.video_codec,
        "container_format": meta.container_format,
        "manipulation_assessment": (
            "suspicious_indicators_detected"
            if pipe.manipulation.status == "MANIPULATION_INDICATORS_DETECTED"
            else "no_suspicious_indicator_detected"
        ),
        "manipulation_indicators": [f.code for f in pipe.manipulation.findings if f.severity != "info"],
        "ai_generated_screening": (
            "suspected"
            if pipe.ai_generation.status == "AI_INDICATORS_DETECTED"
            else "unlikely"
            if pipe.ai_generation.status == "CONSISTENT"
            else "inconclusive"
        ),
        "camera_source_verified": bool(camera is not None and src_res == VideoForensicsCheckResult.VERIFIED),
        "provenance_status": c2pa_state_enum.value,
        "overall_status": overall.value,
        "limitations": limitations_summary,
        "errors": meta.errors,
    }
    session.flush()
    return report


def get_forensics_report_bundle(
    session: Session, *, video_id: uuid.UUID
) -> tuple[Video, VideoForensicsReport | None, list[VideoVerificationResult], list[tuple[VideoReviewHistory, str | None]]]:
    video = session.get(Video, video_id)
    if video is None:
        raise NotFound("Video not found.")
    report = session.execute(
        select(VideoForensicsReport).where(VideoForensicsReport.video_id == video.id)
    ).scalar_one_or_none()
    if report is None:
        return video, None, [], []

    checks = list(
        session.execute(
            select(VideoVerificationResult)
            .where(VideoVerificationResult.report_id == report.id)
            .order_by(VideoVerificationResult.created_at.asc())
        ).scalars()
    )
    reviews_raw = session.execute(
        select(VideoReviewHistory)
        .where(VideoReviewHistory.report_id == report.id)
        .order_by(VideoReviewHistory.reviewed_at.desc())
    ).scalars().all()

    user_ids = {r.reviewer_id for r in reviews_raw}
    user_map: dict[uuid.UUID, str] = {}
    if user_ids:
        for u in session.execute(select(User).where(User.id.in_(user_ids))).scalars():
            user_map[u.id] = u.full_name or u.email

    reviews = [(r, user_map.get(r.reviewer_id)) for r in reviews_raw]
    return video, report, checks, reviews


def submit_forensics_review(
    session: Session,
    *,
    organization_id: uuid.UUID,
    actor_id: uuid.UUID,
    actor_label: str,
    permissions: frozenset[str],
    video_id: uuid.UUID,
    decision: VideoForensicsReviewDecision,
    notes: str,
    request_id: str | None,
) -> tuple[VideoForensicsReport, VideoReviewHistory]:
    if "evidence:verify" not in permissions and "incident:review" not in permissions:
        raise PermissionDenied("Your role does not permit reviewing video forensics evidence.")

    video = session.get(Video, video_id)
    if video is None or video.organization_id != organization_id:
        raise NotFound("Video not found.")

    report = session.execute(
        select(VideoForensicsReport).where(
            VideoForensicsReport.organization_id == organization_id,
            VideoForensicsReport.video_id == video.id,
        )
    ).scalar_one_or_none()
    if report is None:
        raise ValidationError(
            "Run forensic analysis before submitting a reviewer decision.",
            code="FORENSICS_NOT_RUN",
        )

    now = datetime.now(UTC)
    report.human_verdict = decision
    report.human_verdict_by = actor_id
    report.human_verdict_at = now
    report.human_verdict_notes = notes.strip()

    if decision == VideoForensicsReviewDecision.FLAG_AI_GENERATION:
        report.overall_status = VideoForensicsOverallStatus.AI_INDICATORS_DETECTED
    elif decision == VideoForensicsReviewDecision.FLAG_MANIPULATION:
        report.overall_status = VideoForensicsOverallStatus.MANIPULATION_INDICATORS_DETECTED
    elif decision == VideoForensicsReviewDecision.FLAG_LOCATION_MISMATCH:
        report.overall_status = VideoForensicsOverallStatus.HUMAN_REVIEW_REQUIRED

    review_row = VideoReviewHistory(
        organization_id=organization_id,
        report_id=report.id,
        video_id=video.id,
        reviewer_id=actor_id,
        decision=decision,
        notes=notes.strip(),
        reviewed_at=now,
    )
    session.add(review_row)
    session.flush()

    record_audit(
        session,
        organization_id=organization_id,
        actor_id=actor_id,
        actor_label=actor_label,
        action="video.forensics_reviewed",
        entity_type="video_forensics_report",
        entity_id=report.id,
        request_id=request_id,
        summary=f"Human reviewer decision '{decision.value}' recorded on video {video.original_filename}.",
        metadata={
            "video_id": str(video.id),
            "decision": decision.value,
            "note_len": len(notes.strip()),
        },
    )
    publish_event(
        organization_id=organization_id,
        event_type="video.forensics_reviewed",
        resource_type="video",
        resource_id=video.id,
        data={"video_id": str(video.id), "decision": decision.value},
    )
    return report, review_row
