"""Location-aware evidence ingestion, modular verification runner, and human review."""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime
from pathlib import PurePosixPath
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.api.deps import RequestContext
from app.core.audit import record_audit
from app.core.config import settings
from app.core.errors import NotFound, ValidationError
from app.models import (
    Camera,
    CaptureMethod,
    Evidence,
    EvidenceReviewHistory,
    EvidenceSourceType,
    EvidenceType,
    EvidenceVerificationCheck,
    Incident,
    ProvenanceState,
    VerificationCheckResult,
    VerificationCheckType,
)
from app.schemas.domain import EvidenceReviewRequest
from app.services.evidence_verification import (
    FILE_VALID,
    MANIP_SUSPICIOUS,
    check_c2pa_provenance,
    check_image_file,
    compare_location_with_accuracy,
    compute_perceptual_hash,
    extract_image_exif,
    hamming_distance_hex,
    verify_image,
    verify_visual_location_consistency,
)
from app.services.media_validation import check_size, sanitize_filename
from app.services.storage import build_storage_key, get_storage

_ALGORITHM_VERSION = "2.0.0"
_PHASH_DUPLICATE_THRESHOLD = 6
_ALLOWED_IMAGE_CONTENT_TYPES = {
    "image/jpeg",
    "image/jpg",
    "image/png",
    "image/webp",
    "image/heic",
    "image/heif",
}


def allocate_evidence_code(session: Session, organization_id: uuid.UUID) -> str:
    """Allocate an immutable EVD-YYYY-NNNNN identifier safely within a transaction."""
    year = datetime.now(UTC).year
    prefix = f"EVD-{year}-"
    if session.bind is not None and session.bind.dialect.name == "postgresql":
        lock_key = int.from_bytes(
            hashlib.sha256(f"{organization_id}:{prefix}".encode()).digest()[:8], "big", signed=True
        )
        session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": lock_key})

    existing_codes = session.execute(
        select(Evidence.evidence_code).where(
            Evidence.organization_id == organization_id,
            Evidence.evidence_code.like(f"{prefix}%"),
        )
    ).scalars().all()
    max_seq = 0
    for code in existing_codes:
        if not code:
            continue
        tail = code.removeprefix(prefix)
        if tail.isdigit():
            max_seq = max(max_seq, int(tail))
    return f"{prefix}{max_seq + 1:05d}"


def _parse_exif_timestamp(value: str | None) -> datetime | None:
    if not value:
        return None
    cleaned = value.strip()
    for fmt in ("%Y:%m:%d %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(cleaned, fmt).replace(tzinfo=UTC)
        except ValueError:
            continue
    return None


def _run_modular_checks(
    session: Session,
    *,
    organization_id: uuid.UUID,
    evidence: Evidence,
    raw_bytes: bytes,
    filename: str,
    content_type: str,
    reported_location_label: str | None = None,
    run_visual_check: bool = False,
) -> tuple[list[EvidenceVerificationCheck], VerificationCheckResult, dict[str, Any]]:
    """Run all 6 non-destructive verification checks on immutable bytes."""
    fc = check_image_file(raw_bytes, filename)
    exif = extract_image_exif(raw_bytes)
    legacy = verify_image(
        raw_bytes,
        filename,
        reported_lat=evidence.reported_latitude,
        reported_lon=evidence.reported_longitude,
        location_tolerance_m=settings.evidence_location_tolerance_meters,
    )

    checks: list[EvidenceVerificationCheck] = []

    # 1. File integrity & format check
    file_ok = fc.is_format_ok and fc.is_size_ok and fc.is_decodable
    checks.append(
        EvidenceVerificationCheck(
            organization_id=organization_id,
            evidence_id=evidence.id,
            check_type=VerificationCheckType.FILE_INTEGRITY,
            result=VerificationCheckResult.VERIFIED if file_ok else VerificationCheckResult.MISMATCH_DETECTED,
            reason=(
                f"Valid {fc.detected_format or 'unknown'} image ({fc.image_width}x{fc.image_height}, {fc.file_size_bytes} bytes)."
                if file_ok
                else f"File integrity failure: {', '.join(fc.issues) or 'unrecognized_or_corrupt'}."
            ),
            algorithm_version=_ALGORITHM_VERSION,
            supporting_data={
                "detected_format": fc.detected_format,
                "extension": fc.extension,
                "file_size_bytes": fc.file_size_bytes,
                "is_decodable": fc.is_decodable,
                "issues": fc.issues,
            },
        )
    )

    # 2. Metadata & manipulation integrity check
    timestamp_drift_hours: float | None = None
    exif_dt = _parse_exif_timestamp(exif.datetime_original or exif.create_date)
    if exif_dt and evidence.reported_incident_at:
        drift = abs((exif_dt - evidence.reported_incident_at.astimezone(UTC)).total_seconds()) / 3600.0
        timestamp_drift_hours = round(drift, 2)

    manip_flags = list(legacy.manipulation_indicators)
    if timestamp_drift_hours is not None and timestamp_drift_hours > 24.0:
        manip_flags.append(f"capture_vs_reported_time_drift_{timestamp_drift_hours}h")

    if legacy.manipulation_assessment == MANIP_SUSPICIOUS or manip_flags:
        meta_res = VerificationCheckResult.MISMATCH_DETECTED
        meta_reason = (
            f"Advisory metadata anomalies detected ({', '.join(manip_flags)}). Requires human inspection."
        )
    elif exif.datetime_original or exif.camera_make or exif.gps_latitude is not None:
        meta_res = VerificationCheckResult.CONSISTENT
        meta_reason = "EXIF camera/capture metadata present with no editing indicators detected."
    else:
        meta_res = VerificationCheckResult.INSUFFICIENT_EVIDENCE
        meta_reason = (
            "EXIF metadata stripped or absent (common for messaging apps and gallery re-saves); "
            "missing metadata does not indicate forgery."
        )

    checks.append(
        EvidenceVerificationCheck(
            organization_id=organization_id,
            evidence_id=evidence.id,
            check_type=VerificationCheckType.METADATA_INTEGRITY,
            result=meta_res,
            reason=meta_reason,
            algorithm_version=_ALGORITHM_VERSION,
            supporting_data={
                "camera_make": exif.camera_make,
                "camera_model": exif.camera_model,
                "software": exif.software,
                "datetime_original": exif.datetime_original,
                "create_date": exif.create_date,
                "orientation": exif.orientation,
                "gps_accuracy_m": exif.gps_accuracy_m,
                "timestamp_drift_hours": timestamp_drift_hours,
                "indicators": manip_flags,
            },
        )
    )

    # 3. Location consistency check (strictly separates capture GPS vs upload GPS vs reported GPS)
    ref_lat = evidence.reported_latitude
    ref_lon = evidence.reported_longitude
    ref_source = "reported_incident_location"
    if ref_lat is None and evidence.camera_latitude_snapshot is not None:
        ref_lat = evidence.camera_latitude_snapshot
        ref_lon = evidence.camera_longitude_snapshot
        ref_source = "registered_camera_location"

    loc_res, dist_m, loc_reason = compare_location_with_accuracy(
        evidence.capture_latitude,
        evidence.capture_longitude,
        ref_lat,
        ref_lon,
        capture_accuracy_m=evidence.capture_accuracy_meters,
        tolerance_m=settings.evidence_location_tolerance_meters,
    )
    checks.append(
        EvidenceVerificationCheck(
            organization_id=organization_id,
            evidence_id=evidence.id,
            check_type=VerificationCheckType.LOCATION_CONSISTENCY,
            result=loc_res,
            reason=loc_reason,
            algorithm_version=_ALGORITHM_VERSION,
            supporting_data={
                "reference_source": ref_source,
                "capture_latitude": evidence.capture_latitude,
                "capture_longitude": evidence.capture_longitude,
                "capture_accuracy_meters": evidence.capture_accuracy_meters,
                "reference_latitude": ref_lat,
                "reference_longitude": ref_lon,
                "upload_latitude": evidence.upload_latitude,
                "upload_longitude": evidence.upload_longitude,
                "distance_meters": dist_m,
                "tolerance_meters": settings.evidence_location_tolerance_meters,
                "capture_method": evidence.capture_method.value if evidence.capture_method else None,
            },
        )
    )

    # 4. Duplicate & near-duplicate perceptual hash detection
    phash = evidence.perceptual_hash or compute_perceptual_hash(raw_bytes)
    evidence.perceptual_hash = phash
    dup_match_id: uuid.UUID | None = None
    dup_type: str | None = None
    dup_dist: int | None = None

    exact_match = session.execute(
        select(Evidence.id).where(
            Evidence.organization_id == organization_id,
            Evidence.id != evidence.id,
            Evidence.checksum_sha256 == evidence.checksum_sha256,
        ).limit(1)
    ).scalar_one_or_none()
    if exact_match is not None:
        dup_match_id = exact_match
        dup_type = "exact_sha256"
        dup_dist = 0
    elif phash is not None:
        candidates = session.execute(
            select(Evidence.id, Evidence.perceptual_hash).where(
                Evidence.organization_id == organization_id,
                Evidence.id != evidence.id,
                Evidence.perceptual_hash.is_not(None),
            )
        ).all()
        for cand_id, cand_hash in candidates:
            dist = hamming_distance_hex(phash, cand_hash)
            if dist is not None and dist <= _PHASH_DUPLICATE_THRESHOLD:
                dup_match_id = cand_id
                dup_type = "near_duplicate_phash"
                dup_dist = dist
                break

    evidence.duplicate_of_evidence_id = dup_match_id
    dup_res = (
        VerificationCheckResult.MISMATCH_DETECTED
        if dup_match_id is not None
        else VerificationCheckResult.CONSISTENT
    )
    checks.append(
        EvidenceVerificationCheck(
            organization_id=organization_id,
            evidence_id=evidence.id,
            check_type=VerificationCheckType.DUPLICATE_DETECTION,
            result=dup_res,
            reason=(
                f"Duplicate match found ({dup_type}, distance={dup_dist}) against evidence {dup_match_id}."
                if dup_match_id
                else "No duplicate SHA-256 or near-duplicate perceptual hash found in organization evidence store."
            ),
            algorithm_version=_ALGORITHM_VERSION,
            supporting_data={
                "sha256": evidence.checksum_sha256,
                "perceptual_hash": phash,
                "duplicate_of_evidence_id": str(dup_match_id) if dup_match_id else None,
                "duplicate_type": dup_type,
                "hamming_distance": dup_dist,
            },
        )
    )

    # 5. Digital provenance (C2PA Content Credentials)
    c2pa_state, c2pa_details = check_c2pa_provenance(raw_bytes)
    if c2pa_state == ProvenanceState.VALID:
        prov_res = VerificationCheckResult.VERIFIED
        prov_reason = "C2PA manifest structure validated; cryptographic signature present."
    elif c2pa_state == ProvenanceState.INVALID:
        prov_res = VerificationCheckResult.MISMATCH_DETECTED
        prov_reason = "C2PA manifest present but failed claim/digest validation."
    else:
        prov_res = VerificationCheckResult.INSUFFICIENT_EVIDENCE
        prov_reason = (
            "No C2PA / Content Credentials embedded (NOT_PRESENT); absence does not prove tampering."
        )
    checks.append(
        EvidenceVerificationCheck(
            organization_id=organization_id,
            evidence_id=evidence.id,
            check_type=VerificationCheckType.DIGITAL_PROVENANCE,
            result=prov_res,
            reason=prov_reason,
            algorithm_version=_ALGORITHM_VERSION,
            supporting_data={"provenance_state": c2pa_state.value, **c2pa_details},
        )
    )

    # 6. Visual VLM scene consistency (only when requested or when landmark context helps)
    if run_visual_check:
        v_res, v_reason, v_data = verify_visual_location_consistency(
            raw_bytes,
            content_type,
            reported_location_label=reported_location_label,
        )
    else:
        v_res = VerificationCheckResult.NOT_AVAILABLE
        v_reason = "Visual landmark check not requested for this upload pass (run manual re-verify to invoke)."
        v_data = {"requested": False}
    checks.append(
        EvidenceVerificationCheck(
            organization_id=organization_id,
            evidence_id=evidence.id,
            check_type=VerificationCheckType.VISUAL_LOCATION_CONSISTENCY,
            result=v_res,
            reason=v_reason,
            algorithm_version=_ALGORITHM_VERSION,
            supporting_data=v_data,
        )
    )

    # Aggregate overall status without confusing missing metadata with mismatch/fake.
    results_set = {c.result for c in checks}
    if VerificationCheckResult.MISMATCH_DETECTED in results_set:
        overall = VerificationCheckResult.MISMATCH_DETECTED
    elif (
        checks[0].result == VerificationCheckResult.VERIFIED
        and c2pa_state == ProvenanceState.VALID
        and loc_res == VerificationCheckResult.CONSISTENT
    ):
        overall = VerificationCheckResult.VERIFIED
    elif checks[0].result == VerificationCheckResult.VERIFIED and (
        loc_res == VerificationCheckResult.CONSISTENT
        or meta_res == VerificationCheckResult.CONSISTENT
    ):
        overall = VerificationCheckResult.PARTIALLY_VERIFIED
    else:
        overall = VerificationCheckResult.INSUFFICIENT_EVIDENCE

    summary_payload = {
        **legacy.to_dict(),
        "provenance_state": c2pa_state.value,
        "perceptual_hash": phash,
        "overall_verification_status": overall.value,
        "distance_meters": dist_m,
        "duplicate_of_evidence_id": str(dup_match_id) if dup_match_id else None,
        "checks": {c.check_type.value: c.result.value for c in checks},
    }
    return checks, overall, summary_payload


def ingest_image_evidence(
    ctx: RequestContext,
    *,
    filename: str,
    content_type: str,
    data: bytes,
    source_type: EvidenceSourceType = EvidenceSourceType.USER_UPLOAD,
    capture_method: CaptureMethod = CaptureMethod.GALLERY_UPLOAD,
    evidence_type: EvidenceType = EvidenceType.INCIDENT_PHOTO,
    label: str | None = None,
    incident_id: uuid.UUID | None = None,
    investigation_id: uuid.UUID | None = None,
    work_order_id: uuid.UUID | None = None,
    camera_id: uuid.UUID | None = None,
    reported_latitude: float | None = None,
    reported_longitude: float | None = None,
    reported_incident_at: datetime | None = None,
    capture_latitude: float | None = None,
    capture_longitude: float | None = None,
    capture_accuracy_meters: float | None = None,
    captured_at: datetime | None = None,
    upload_latitude: float | None = None,
    upload_longitude: float | None = None,
    upload_accuracy_meters: float | None = None,
    reported_location_label: str | None = None,
    run_visual_check: bool = False,
) -> tuple[Evidence, list[EvidenceVerificationCheck]]:
    """Store immutable original evidence and persist 6-module verification findings."""
    ctx.require("evidence:upload")
    check_size(len(data))
    safe_name = sanitize_filename(filename or "evidence.jpg")
    ext = PurePosixPath(safe_name).suffix.lower()
    if ext not in {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"}:
        raise ValidationError(
            "Unsupported image extension. Allowed: .jpg, .jpeg, .png, .webp, .heic, .heif",
            code="UNSUPPORTED_IMAGE_EXTENSION",
        )
    norm_ct = (content_type or "image/jpeg").split(";")[0].strip().lower()
    if norm_ct not in _ALLOWED_IMAGE_CONTENT_TYPES:
        norm_ct = "image/jpeg" if ext in {".jpg", ".jpeg"} else f"image/{ext.lstrip('.')}"

    linked_camera: Camera | None = None
    if camera_id is not None:
        linked_camera = ctx.session.get(Camera, camera_id)
        if linked_camera is None:
            raise NotFound("Camera not found.")
        if linked_camera.current_location_id is not None:
            ctx.require_location_in_scope(linked_camera.current_location_id)

    linked_incident: Incident | None = None
    if incident_id is not None:
        linked_incident = ctx.session.get(Incident, incident_id)
        if linked_incident is None:
            raise NotFound("Incident not found.")
        if reported_latitude is None and linked_incident.latitude is not None:
            reported_latitude = linked_incident.latitude
            reported_longitude = linked_incident.longitude
        if reported_incident_at is None:
            reported_incident_at = linked_incident.event_time
        if linked_camera is None and linked_incident.camera_id is not None and source_type == EvidenceSourceType.CCTV_FRAME:
            linked_camera = ctx.session.get(Camera, linked_incident.camera_id)

    # Extract EXIF before assigning provenance fields so gallery uploads never spoof capture GPS with browser upload GPS.
    exif = extract_image_exif(data)
    exif_dt = _parse_exif_timestamp(exif.datetime_original or exif.create_date)

    resolved_capture_lat: float | None = None
    resolved_capture_lon: float | None = None
    resolved_capture_acc: float | None = None
    resolved_captured_at: datetime | None = captured_at

    if capture_method == CaptureMethod.DEVICE_CAMERA:
        resolved_capture_lat = capture_latitude if capture_latitude is not None else exif.gps_latitude
        resolved_capture_lon = capture_longitude if capture_longitude is not None else exif.gps_longitude
        resolved_capture_acc = (
            capture_accuracy_meters if capture_accuracy_meters is not None else exif.gps_accuracy_m
        )
        resolved_captured_at = captured_at or exif_dt
    elif capture_method == CaptureMethod.CCTV_EXTRACT and linked_camera is not None:
        resolved_capture_lat = linked_camera.latitude
        resolved_capture_lon = linked_camera.longitude
        resolved_capture_acc = linked_camera.gps_accuracy_meters
        resolved_captured_at = captured_at or datetime.now(UTC)
    else:
        # GALLERY_UPLOAD / MANUAL_FILE: rely strictly on verified image EXIF GPS, NEVER uploader GPS.
        resolved_capture_lat = exif.gps_latitude
        resolved_capture_lon = exif.gps_longitude
        resolved_capture_acc = exif.gps_accuracy_m
        resolved_captured_at = exif_dt

    evidence_id = uuid.uuid4()
    evidence_code = allocate_evidence_code(ctx.session, ctx.organization_id)
    file_hash = hashlib.sha256(data).hexdigest()
    storage_key = build_storage_key(
        "orgs", str(ctx.organization_id), "evidence", str(evidence_id), safe_name
    )
    get_storage().put_bytes(storage_key, data, norm_ct)

    # Preserve camera identity only for real linked cameras; NEVER fabricate a camera serial for gallery uploads.
    cam_id_val = linked_camera.id if linked_camera else None
    cam_serial_val = linked_camera.roadguard_serial if linked_camera else None
    cam_lat_val = linked_camera.latitude if linked_camera else None
    cam_lon_val = linked_camera.longitude if linked_camera else None

    metadata_payload: dict[str, Any] = {
        "exif": {
            "camera_make": exif.camera_make,
            "camera_model": exif.camera_model,
            "software": exif.software,
            "datetime_original": exif.datetime_original,
            "datetime_digitized": exif.datetime_digitized,
            "create_date": exif.create_date,
            "orientation": exif.orientation,
            "gps_latitude": exif.gps_latitude,
            "gps_longitude": exif.gps_longitude,
            "gps_altitude": exif.gps_altitude,
            "gps_accuracy_m": exif.gps_accuracy_m,
        },
        "reported_location_label": reported_location_label,
        "client_capture_telemetry_ignored_for_gallery": (
            capture_method == CaptureMethod.GALLERY_UPLOAD
            and (capture_latitude is not None or capture_longitude is not None)
        ),
    }

    evidence = Evidence(
        id=evidence_id,
        organization_id=ctx.organization_id,
        evidence_code=evidence_code,
        incident_id=incident_id,
        investigation_id=investigation_id,
        work_order_id=work_order_id,
        camera_id=cam_id_val,
        camera_serial_snapshot=cam_serial_val,
        source_type=source_type,
        capture_method=capture_method,
        original_file_reference=storage_key,
        storage_key=storage_key,
        evidence_type=evidence_type,
        label=label or safe_name,
        content_type=norm_ct,
        original_filename=safe_name,
        file_size_bytes=len(data),
        checksum_sha256=file_hash,
        perceptual_hash=compute_perceptual_hash(data),
        reported_latitude=reported_latitude,
        reported_longitude=reported_longitude,
        reported_incident_at=reported_incident_at,
        capture_latitude=resolved_capture_lat,
        capture_longitude=resolved_capture_lon,
        capture_accuracy_meters=resolved_capture_acc,
        captured_at=resolved_captured_at,
        upload_latitude=upload_latitude,
        upload_longitude=upload_longitude,
        upload_accuracy_meters=upload_accuracy_meters,
        camera_latitude_snapshot=cam_lat_val,
        camera_longitude_snapshot=cam_lon_val,
        metadata_json=metadata_payload,
        verification_status=VerificationCheckResult.INSUFFICIENT_EVIDENCE,
        created_by=ctx.user_id,
        is_demo=settings.demo_mode,
    )
    ctx.session.add(evidence)
    ctx.session.flush()

    checks, overall, summary = _run_modular_checks(
        ctx.session,
        organization_id=ctx.organization_id,
        evidence=evidence,
        raw_bytes=data,
        filename=safe_name,
        content_type=norm_ct,
        reported_location_label=reported_location_label,
        run_visual_check=run_visual_check,
    )
    for row in checks:
        ctx.session.add(row)
    evidence.verification_status = overall
    evidence.verification_result = summary
    ctx.session.flush()

    record_audit(
        ctx.session,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        actor_label=ctx.principal.email,
        action="evidence.uploaded",
        entity_type="evidence",
        entity_id=evidence.id,
        request_id=ctx.request_id,
        summary=f"Uploaded evidence {evidence.evidence_code} ({overall.value}).",
        metadata={
            "evidence_code": evidence.evidence_code,
            "source_type": source_type.value,
            "capture_method": capture_method.value,
            "checksum_sha256": file_hash,
            "verification_status": overall.value,
        },
    )
    return evidence, checks


def list_evidence(
    session: Session,
    *,
    incident_id: uuid.UUID | None = None,
    camera_id: uuid.UUID | None = None,
    verification_status: VerificationCheckResult | None = None,
    capture_method: CaptureMethod | None = None,
    source_type: EvidenceSourceType | None = None,
    allowed_camera_ids: set[uuid.UUID] | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[Evidence], int]:
    stmt = select(Evidence)
    cnt = select(func.count()).select_from(Evidence)
    filters = []
    if incident_id is not None:
        filters.append(Evidence.incident_id == incident_id)
    if camera_id is not None:
        filters.append(Evidence.camera_id == camera_id)
    if verification_status is not None:
        filters.append(Evidence.verification_status == verification_status)
    if capture_method is not None:
        filters.append(Evidence.capture_method == capture_method)
    if source_type is not None:
        filters.append(Evidence.source_type == source_type)
    if allowed_camera_ids is not None:
        filters.append(Evidence.camera_id.in_(allowed_camera_ids) | Evidence.camera_id.is_(None))
    for cond in filters:
        stmt = stmt.where(cond)
        cnt = cnt.where(cond)
    stmt = stmt.order_by(Evidence.created_at.desc()).limit(limit).offset(offset)
    total = int(session.execute(cnt).scalar_one())
    return list(session.execute(stmt).scalars().all()), total


def get_evidence_detail(
    session: Session, evidence_id: uuid.UUID
) -> tuple[Evidence, list[EvidenceVerificationCheck], list[EvidenceReviewHistory], Camera | None, str | None]:
    evidence = session.get(Evidence, evidence_id)
    if evidence is None:
        raise NotFound("Evidence item not found.")
    checks = list(
        session.execute(
            select(EvidenceVerificationCheck)
            .where(EvidenceVerificationCheck.evidence_id == evidence.id)
            .order_by(EvidenceVerificationCheck.checked_at.desc())
        ).scalars()
    )
    reviews = list(
        session.execute(
            select(EvidenceReviewHistory)
            .where(EvidenceReviewHistory.evidence_id == evidence.id)
            .order_by(EvidenceReviewHistory.reviewed_at.desc())
        ).scalars()
    )
    camera = session.get(Camera, evidence.camera_id) if evidence.camera_id else None
    inc_code: str | None = None
    if evidence.incident_id:
        inc = session.get(Incident, evidence.incident_id)
        inc_code = inc.incident_code if inc else None
    return evidence, checks, reviews, camera, inc_code


def rerun_evidence_verification(
    ctx: RequestContext, evidence_id: uuid.UUID, *, run_visual_check: bool = False
) -> tuple[Evidence, list[EvidenceVerificationCheck]]:
    ctx.require("evidence:verify")
    evidence = ctx.session.get(Evidence, evidence_id)
    if evidence is None:
        raise NotFound("Evidence item not found.")
    if evidence.camera_id is not None:
        cam = ctx.session.get(Camera, evidence.camera_id)
        if cam and cam.current_location_id is not None:
            ctx.require_location_in_scope(cam.current_location_id)

    raw_bytes = get_storage().read_bytes(evidence.storage_key)
    label = (evidence.metadata_json or {}).get("reported_location_label")
    checks, overall, summary = _run_modular_checks(
        ctx.session,
        organization_id=ctx.organization_id,
        evidence=evidence,
        raw_bytes=raw_bytes,
        filename=evidence.original_filename or "evidence.jpg",
        content_type=evidence.content_type,
        reported_location_label=label if isinstance(label, str) else None,
        run_visual_check=run_visual_check,
    )
    for row in checks:
        ctx.session.add(row)
    evidence.verification_status = overall
    evidence.verification_result = summary
    ctx.session.flush()

    record_audit(
        ctx.session,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        actor_label=ctx.principal.email,
        action="evidence.reverified",
        entity_type="evidence",
        entity_id=evidence.id,
        request_id=ctx.request_id,
        summary=f"Re-ran verification checks on {evidence.evidence_code or evidence.id}: {overall.value}.",
        metadata={"verification_status": overall.value, "run_visual_check": run_visual_check},
    )
    return evidence, checks


def submit_evidence_review(
    ctx: RequestContext, evidence_id: uuid.UUID, payload: EvidenceReviewRequest
) -> tuple[Evidence, EvidenceReviewHistory]:
    """Record a human reviewer's evidence decision without auto-confirming incidents."""
    ctx.require("evidence:verify")
    evidence = ctx.session.get(Evidence, evidence_id)
    if evidence is None:
        raise NotFound("Evidence item not found.")
    if evidence.camera_id is not None:
        cam = ctx.session.get(Camera, evidence.camera_id)
        if cam and cam.current_location_id is not None:
            ctx.require_location_in_scope(cam.current_location_id)

    prev = evidence.verification_status
    review = EvidenceReviewHistory(
        organization_id=ctx.organization_id,
        evidence_id=evidence.id,
        reviewer_id=ctx.user_id,
        decision=payload.decision,
        notes=payload.notes.strip(),
    )
    ctx.session.add(review)
    evidence.verification_status = payload.decision
    ctx.session.flush()

    record_audit(
        ctx.session,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        actor_label=ctx.principal.email,
        action="evidence.reviewed",
        entity_type="evidence",
        entity_id=evidence.id,
        request_id=ctx.request_id,
        summary=f"Human reviewer marked evidence {evidence.evidence_code or evidence.id} as {payload.decision.value}.",
        metadata={"from": prev.value, "to": payload.decision.value, "notes": review.notes},
    )
    return evidence, review
