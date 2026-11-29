"""ORM → response-model serializers.

Keeping serialization in one place means the API contract, the OpenAPI document
and the typed frontend client cannot drift apart. Stream passwords and full raw
URLs are NEVER included in serialized payloads.
"""

from __future__ import annotations

import uuid
from typing import Any

from app.core.crypto import decrypt_stream_credentials, mask_stream_hint
from app.models import (
    WORK_ORDER_TRANSITIONS,
    AccidentRecord,
    Asset,
    AuditLog,
    Camera,
    CameraConnectionLog,
    CameraInventoryImport,
    CameraLocationHistory,
    Contract,
    Contractor,
    Department,
    Evidence,
    EvidenceReviewHistory,
    EvidenceVerificationCheck,
    Incident,
    Investigation,
    Location,
    Organization,
    Recommendation,
    User,
    Verification,
    Video,
    VideoForensicsReport,
    VideoReviewHistory,
    VideoVerificationResult,
    WorkOrder,
    WorkOrderStatusHistory,
)
from app.models.media import AIJob
from app.schemas.domain import (
    AccidentRecordOut,
    AssetOut,
    AuditLogOut,
    CameraConnectionLogOut,
    CameraInventoryImportOut,
    CameraLocationHistoryOut,
    CameraOut,
    ContractorOut,
    ContractOut,
    CurrentUser,
    DepartmentOut,
    EvidenceOut,
    EvidenceReviewHistoryOut,
    EvidenceVerificationCheckOut,
    ForensicFrameOut,
    IncidentOut,
    InvestigationOut,
    JobOut,
    LocationHierarchyOut,
    LocationOut,
    OrganizationSummary,
    RecommendationOut,
    StatusHistoryOut,
    UserOut,
    VerificationOut,
    VideoForensicsReportOut,
    VideoOut,
    VideoReviewHistoryOut,
    VideoVerificationResultOut,
    WorkOrderDetail,
    WorkOrderOut,
)
from app.services.geo import point_payload


def location_out(instance: Any) -> LocationOut | None:
    payload = point_payload(instance)
    if payload is None:
        return None
    return LocationOut(
        latitude=payload["latitude"], longitude=payload["longitude"], quality=payload["quality"]
    )


def location_hierarchy_out(loc: Location) -> LocationHierarchyOut:
    return LocationHierarchyOut(
        id=loc.id,
        parent_location_id=loc.parent_location_id,
        location_level=loc.location_level,
        name=loc.name,
        canonical_code=loc.canonical_code,
        country_code=loc.country_code,
        state_code=loc.state_code,
        district_code=loc.district_code,
        city_code=loc.city_code,
        zone_code=loc.zone_code,
        ward_code=loc.ward_code,
        locality_code=loc.locality_code,
        municipal_corporation=loc.municipal_corporation,
        full_path=loc.full_path,
        centroid_latitude=loc.centroid_latitude,
        centroid_longitude=loc.centroid_longitude,
        official_source=loc.official_source,
        verified_at=loc.verified_at,
        coverage_status=loc.coverage_status,
        inventory_last_updated_at=loc.inventory_last_updated_at,
        is_demo=loc.is_demo,
        created_at=loc.created_at,
    )


def organization_summary(organization: Organization) -> OrganizationSummary:
    return OrganizationSummary(
        id=organization.id,
        name=organization.name,
        slug=organization.slug,
        organization_type=organization.organization_type.value
        if hasattr(organization.organization_type, "value")
        else str(organization.organization_type),
        city=organization.city,
        state=organization.state,
        is_demo=organization.is_demo,
    )


def current_user(
    user: User,
    organization: Organization,
    permissions: list[str],
    csrf_token: str | None = None,
    authorized_location_ids: list[uuid.UUID] | None = None,
) -> CurrentUser:
    return CurrentUser(
        id=user.id,
        full_name=user.full_name,
        email=user.email,
        role=user.role,
        department_id=user.department_id,
        authorized_location_ids=list(authorized_location_ids or []),
        permissions=permissions,
        organization=organization_summary(organization),
        csrf_token=csrf_token,
    )


def user_out(user: User, *, authorized_location_ids: list[uuid.UUID] | None = None) -> UserOut:
    return UserOut(
        id=user.id,
        full_name=user.full_name,
        email=user.email,
        role=user.role,
        department_id=user.department_id,
        authorized_location_ids=list(authorized_location_ids or []),
        is_active=user.is_active,
        last_login_at=user.last_login_at,
        created_at=user.created_at,
        is_demo=user.is_demo,
    )


def department_out(department: Department) -> DepartmentOut:
    return DepartmentOut(
        id=department.id,
        name=department.name,
        department_type=department.department_type,
        contact_email=department.contact_email,
        description=department.description,
        source_reference=department.source_reference,
        is_demo=department.is_demo,
        created_at=department.created_at,
    )


def contractor_out(contractor: Contractor) -> ContractorOut:
    return ContractorOut(
        id=contractor.id,
        name=contractor.name,
        registration_number=contractor.registration_number,
        contact_email=contractor.contact_email,
        contact_phone=contractor.contact_phone,
        source_reference=contractor.source_reference,
        is_demo=contractor.is_demo,
        created_at=contractor.created_at,
    )


def asset_out(asset: Asset) -> AssetOut:
    return AssetOut(
        id=asset.id,
        asset_code=asset.asset_code,
        name=asset.name,
        asset_type=asset.asset_type,
        address=asset.address,
        department_id=asset.department_id,
        location=location_out(asset),
        condition_status=asset.condition_status,
        source_reference=asset.source_reference,
        last_inspected_at=asset.last_inspected_at,
        is_demo=asset.is_demo,
        created_at=asset.created_at,
    )


def contract_out(
    contract: Contract,
    *,
    contractor_name: str | None = None,
    department_name: str | None = None,
    asset_ids: list[uuid.UUID] | None = None,
) -> ContractOut:
    return ContractOut(
        id=contract.id,
        contract_number=contract.contract_number,
        contract_type=contract.contract_type,
        contractor_id=contract.contractor_id,
        contractor_name=contractor_name,
        department_id=contract.department_id,
        department_name=department_name,
        scope_description=contract.scope_description,
        start_date=contract.start_date,
        end_date=contract.end_date,
        warranty_end_date=contract.warranty_end_date,
        asset_ids=asset_ids or [],
        source_reference=contract.source_reference,
        is_demo=contract.is_demo,
    )


def _safe_stream_hint(camera: Camera) -> str | None:
    if not camera.encrypted_stream_config:
        return None
    try:
        creds = decrypt_stream_credentials(camera.encrypted_stream_config)
        return mask_stream_hint(creds)
    except Exception:
        return "encrypted"


def camera_out(
    camera: Camera,
    *,
    location_node: Location | None = None,
    department_name: str | None = None,
) -> CameraOut:
    return CameraOut(
        id=camera.id,
        camera_code=camera.camera_code,
        roadguard_serial=camera.roadguard_serial,
        manufacturer_serial=camera.manufacturer_serial,
        name=camera.name,
        manufacturer=camera.manufacturer,
        model=camera.model,
        camera_type=camera.camera_type,
        source_category=camera.source_category,
        ownership=camera.ownership,
        current_location_id=camera.current_location_id,
        location_path=location_node.full_path if location_node else None,
        country_code=location_node.country_code if location_node else None,
        state_code=location_node.state_code if location_node else None,
        district_code=location_node.district_code if location_node else None,
        city_code=location_node.city_code if location_node else None,
        zone_code=location_node.zone_code if location_node else None,
        ward_code=location_node.ward_code if location_node else None,
        locality_code=location_node.locality_code if location_node else None,
        street_address=camera.street_address,
        gps_accuracy_meters=camera.gps_accuracy_meters,
        description=camera.description,
        notes=camera.notes,
        source_type=camera.source_type,
        location=location_out(camera),
        connection_status=camera.connection_status,
        is_enabled=camera.is_enabled,
        is_demo=camera.is_demo,
        ownership_authorized=camera.ownership_authorized,
        responsible_department_id=camera.responsible_department_id,
        responsible_department_name=department_name,
        has_secret_reference=bool(camera.secret_reference),
        has_stream_credentials=bool(camera.encrypted_stream_config or camera.secret_reference),
        stream_hint=_safe_stream_hint(camera),
        frame_count=int(camera.frame_count or 0),
        registered_at=camera.registered_at,
        installed_at=camera.installed_at,
        commissioned_at=camera.commissioned_at,
        retired_at=camera.retired_at,
        retirement_reason=camera.retirement_reason,
        last_seen_at=camera.last_seen_at,
        created_at=camera.created_at,
    )


def camera_location_history_out(
    row: CameraLocationHistory,
    *,
    previous_path: str | None = None,
    new_path: str | None = None,
) -> CameraLocationHistoryOut:
    return CameraLocationHistoryOut(
        id=row.id,
        camera_id=row.camera_id,
        previous_location_id=row.previous_location_id,
        previous_location_path=previous_path,
        new_location_id=row.new_location_id,
        new_location_path=new_path,
        previous_latitude=row.previous_latitude,
        previous_longitude=row.previous_longitude,
        new_latitude=row.new_latitude,
        new_longitude=row.new_longitude,
        effective_from=row.effective_from,
        effective_to=row.effective_to,
        changed_by=row.changed_by,
        reason=row.reason,
        created_at=row.created_at,
    )


def camera_connection_log_out(row: CameraConnectionLog) -> CameraConnectionLogOut:
    return CameraConnectionLogOut(
        id=row.id,
        camera_id=row.camera_id,
        test_status=row.test_status,
        protocol=row.protocol,
        tested_at=row.tested_at,
        last_frame_at=row.last_frame_at,
        latency_ms=row.latency_ms,
        error_code=row.error_code,
        detail=row.detail,
        tested_by=row.tested_by,
    )


def camera_import_out(row: CameraInventoryImport) -> CameraInventoryImportOut:
    return CameraInventoryImportOut(
        id=row.id,
        source=row.source,
        filename=row.filename,
        imported_by=row.imported_by,
        imported_at=row.imported_at,
        total_rows=row.total_rows,
        successful_rows=row.successful_rows,
        failed_rows=row.failed_rows,
        status=row.status,
        summary=dict(row.summary or {}),
        failed_rows_report=list(row.failed_rows_report or []),
    )


def video_out(video: Video) -> VideoOut:
    return VideoOut(
        id=video.id,
        camera_id=video.camera_id,
        incident_id=getattr(video, "incident_id", None),
        incident_category=getattr(video, "incident_category", None),
        upload_source=getattr(video, "upload_source", "user_upload") or "user_upload",
        uploaded_at=getattr(video, "uploaded_at", None),
        reported_latitude=getattr(video, "reported_latitude", None),
        reported_longitude=getattr(video, "reported_longitude", None),
        reported_location_label=getattr(video, "reported_location_label", None),
        reported_incident_at=getattr(video, "reported_incident_at", None),
        original_filename=video.original_filename,
        content_type=video.content_type,
        file_size_bytes=video.file_size_bytes,
        checksum_sha256=video.checksum_sha256,
        source_type=video.source_type,
        status=video.status,
        recorded_at=video.recorded_at,
        duration_seconds=video.duration_seconds,
        width=video.width,
        height=video.height,
        frame_rate=video.frame_rate,
        validation_error=video.validation_error,
        uploaded_by=video.uploaded_by,
        created_at=video.created_at,
        is_demo=video.is_demo,
        verification_result=getattr(video, "verification_result", None),
    )


def video_forensics_report_out(report: VideoForensicsReport) -> VideoForensicsReportOut:
    frames = [
        ForensicFrameOut(
            frame_number=int(item.get("frame_number", 0)),
            timestamp_seconds=float(item.get("timestamp_seconds", 0.0)),
            is_flagged=bool(item.get("is_flagged", False)),
            flag_reasons=list(item.get("flag_reasons") or []),
        )
        for item in (report.extracted_frames or [])
        if isinstance(item, dict)
    ]
    return VideoForensicsReportOut(
        id=report.id,
        video_id=report.video_id,
        ai_job_id=report.ai_job_id,
        job_status=report.job_status,
        job_progress=report.job_progress,
        analysis_started_at=report.analysis_started_at,
        analysis_completed_at=report.analysis_completed_at,
        error_details=report.error_details,
        analysis_version=report.analysis_version,
        overall_status=report.overall_status,
        ffprobe_metadata=dict(report.ffprobe_metadata or {}),
        original_sha256=report.original_sha256,
        video_fingerprint=report.video_fingerprint,
        audio_fingerprint=report.audio_fingerprint,
        duplicate_match_kind=report.duplicate_match_kind,
        exact_duplicate_video_id=report.exact_duplicate_video_id,
        similar_videos=list(report.similar_videos or []),
        c2pa_state=report.c2pa_state,
        c2pa_details=dict(report.c2pa_details or {}),
        reported_latitude=report.reported_latitude,
        reported_longitude=report.reported_longitude,
        reported_location_label=report.reported_location_label,
        reported_incident_at=report.reported_incident_at,
        extracted_gps_latitude=report.extracted_gps_latitude,
        extracted_gps_longitude=report.extracted_gps_longitude,
        extracted_creation_time=report.extracted_creation_time,
        timestamp_delta_seconds=report.timestamp_delta_seconds,
        location_delta_meters=report.location_delta_meters,
        camera_id=report.camera_id,
        camera_serial_snapshot=report.camera_serial_snapshot,
        camera_location_snapshot=dict(report.camera_location_snapshot)
        if report.camera_location_snapshot
        else None,
        camera_health_snapshot=dict(report.camera_health_snapshot)
        if report.camera_health_snapshot
        else None,
        extracted_frames=frames,
        limitations=list(report.limitations or []),
        human_verdict=report.human_verdict,
        human_verdict_by=report.human_verdict_by,
        human_verdict_at=report.human_verdict_at,
        human_verdict_notes=report.human_verdict_notes,
        created_at=report.created_at,
        updated_at=report.updated_at,
    )


def video_verification_check_out(row: VideoVerificationResult) -> VideoVerificationResultOut:
    return VideoVerificationResultOut(
        id=row.id,
        check_type=row.check_type,
        result=row.result,
        explanation=row.explanation,
        confidence=row.confidence,
        model_version=row.model_version,
        relevant_timestamps=list(row.relevant_timestamps or []),
        supporting_data=dict(row.supporting_data or {}),
        limitations=list(row.limitations or []),
        created_at=row.created_at,
    )


def video_review_out(
    row: VideoReviewHistory, *, reviewer_label: str | None = None
) -> VideoReviewHistoryOut:
    return VideoReviewHistoryOut(
        id=row.id,
        reviewer_id=row.reviewer_id,
        reviewer_label=reviewer_label,
        decision=row.decision,
        notes=row.notes,
        reviewed_at=row.reviewed_at,
    )


def job_out(job: AIJob) -> JobOut:
    from app.core.config import settings

    return JobOut(
        id=job.id,
        video_id=job.video_id,
        job_type=getattr(job, "job_type", "video_analysis") or "video_analysis",
        status=job.status,
        stage=job.stage,
        progress=job.progress,
        attempts=job.attempts,
        model_name=job.model_name,
        model_version=job.model_version,
        event_rules_version=job.event_rules_version,
        result_summary=job.result_summary or {},
        error_code=job.error_code,
        error_message_safe=job.error_message_safe,
        started_at=job.started_at,
        completed_at=job.completed_at,
        created_at=job.created_at,
        can_retry=(
            job.status.value in {"failed", "cancelled"} and job.attempts < settings.job_max_attempts
        ),
    )


def incident_out(
    incident: Incident,
    *,
    camera_code: str | None = None,
    roadguard_serial: str | None = None,
) -> IncidentOut:
    return IncidentOut(
        id=incident.id,
        incident_code=incident.incident_code,
        incident_type=incident.incident_type,
        source_kind=incident.source_kind,
        severity=incident.severity,
        model_score=incident.model_score,
        event_time=incident.event_time,
        start_offset_seconds=incident.start_offset_seconds,
        end_offset_seconds=incident.end_offset_seconds,
        location=location_out(incident),
        description=incident.description,
        review_status=incident.review_status,
        reviewed_by=incident.reviewed_by,
        reviewed_at=incident.reviewed_at,
        review_notes=incident.review_notes,
        camera_id=incident.camera_id,
        camera_code=camera_code,
        roadguard_serial=roadguard_serial,
        video_id=incident.video_id,
        ai_job_id=incident.ai_job_id,
        model_name=incident.model_name,
        model_version=incident.model_version,
        rule_name=incident.rule_name,
        rule_version=incident.rule_version,
        track_ids=list(incident.track_ids or []),
        features=dict(incident.features or {}),
        reason_codes=list(incident.reason_codes or []),
        limitations=list(incident.limitations or []),
        is_demo=incident.is_demo,
        created_at=incident.created_at,
    )


def evidence_out(evidence: Evidence, *, incident_code: str | None = None) -> EvidenceOut:
    return EvidenceOut(
        id=evidence.id,
        evidence_code=evidence.evidence_code,
        evidence_type=evidence.evidence_type,
        source_type=evidence.source_type,
        capture_method=evidence.capture_method,
        label=evidence.label,
        content_type=evidence.content_type,
        original_filename=evidence.original_filename,
        original_file_reference=evidence.original_file_reference,
        file_size_bytes=evidence.file_size_bytes,
        checksum_sha256=evidence.checksum_sha256,
        perceptual_hash=evidence.perceptual_hash,
        timestamp_in_video=evidence.timestamp_in_video,
        frame_number=evidence.frame_number,
        frame_hash=evidence.frame_hash,
        camera_id=evidence.camera_id,
        camera_serial_snapshot=evidence.camera_serial_snapshot,
        stream_session_id=evidence.stream_session_id,
        incident_id=evidence.incident_id,
        incident_code=incident_code,
        investigation_id=evidence.investigation_id,
        work_order_id=evidence.work_order_id,
        reported_latitude=evidence.reported_latitude,
        reported_longitude=evidence.reported_longitude,
        reported_incident_at=evidence.reported_incident_at,
        capture_latitude=evidence.capture_latitude,
        capture_longitude=evidence.capture_longitude,
        capture_accuracy_meters=evidence.capture_accuracy_meters,
        captured_at=evidence.captured_at,
        upload_latitude=evidence.upload_latitude,
        upload_longitude=evidence.upload_longitude,
        upload_accuracy_meters=evidence.upload_accuracy_meters,
        camera_latitude_snapshot=evidence.camera_latitude_snapshot,
        camera_longitude_snapshot=evidence.camera_longitude_snapshot,
        metadata=dict(evidence.metadata_json or {}),
        verification_status=evidence.verification_status,
        duplicate_of_evidence_id=evidence.duplicate_of_evidence_id,
        verification_result=evidence.verification_result,
        created_at=evidence.created_at,
        is_demo=evidence.is_demo,
    )


def evidence_check_out(row: EvidenceVerificationCheck) -> EvidenceVerificationCheckOut:
    return EvidenceVerificationCheckOut(
        id=row.id,
        evidence_id=row.evidence_id,
        check_type=row.check_type,
        result=row.result,
        reason=row.reason,
        algorithm_version=row.algorithm_version,
        checked_at=row.checked_at,
        supporting_data=dict(row.supporting_data or {}),
    )


def evidence_review_out(
    row: EvidenceReviewHistory, *, reviewer_label: str | None = None
) -> EvidenceReviewHistoryOut:
    return EvidenceReviewHistoryOut(
        id=row.id,
        evidence_id=row.evidence_id,
        reviewer_id=row.reviewer_id,
        reviewer_label=reviewer_label,
        decision=row.decision,
        notes=row.notes,
        reviewed_at=row.reviewed_at,
    )


def accident_out(record: AccidentRecord) -> AccidentRecordOut:
    return AccidentRecordOut(
        id=record.id,
        external_reference=record.external_reference,
        location=location_out(record),
        accident_time=record.accident_time,
        accident_date=record.accident_date,
        accident_type=record.accident_type,
        severity=record.severity,
        road_name=record.road_name,
        source_name=record.source_name,
        source_reference=record.source_reference,
        verification_status=record.verification_status,
        import_batch_id=record.import_batch_id,
        is_demo=record.is_demo,
    )


def investigation_out(investigation: Investigation) -> InvestigationOut:
    return InvestigationOut(
        id=investigation.id,
        case_number=investigation.case_number,
        title=investigation.title,
        summary=investigation.summary,
        incident_id=investigation.incident_id,
        asset_id=investigation.asset_id,
        assigned_department_id=investigation.assigned_department_id,
        assigned_to=investigation.assigned_to,
        status=investigation.status,
        responsibility_status=investigation.responsibility_status,
        observed_facts=list(investigation.observed_facts or []),
        hypotheses=list(investigation.hypotheses or []),
        missing_information=list(investigation.missing_information or []),
        analysis_source=investigation.analysis_source,
        analysis_model=investigation.analysis_model,
        analysis_generated_at=investigation.analysis_generated_at,
        opened_by=investigation.opened_by,
        closed_at=investigation.closed_at,
        created_at=investigation.created_at,
        updated_at=investigation.updated_at,
        is_demo=investigation.is_demo,
    )


def recommendation_out(recommendation: Recommendation) -> RecommendationOut:
    return RecommendationOut(
        id=recommendation.id,
        investigation_id=recommendation.investigation_id,
        recommendation_text=recommendation.recommendation_text,
        rationale=recommendation.rationale,
        priority=recommendation.priority,
        status=recommendation.status,
        model_name=recommendation.model_name,
        model_version=recommendation.model_version,
        limitations=list(recommendation.limitations or []),
        created_by=recommendation.created_by,
        reviewed_by=recommendation.reviewed_by,
        reviewed_at=recommendation.reviewed_at,
        review_notes=recommendation.review_notes,
        created_at=recommendation.created_at,
        is_demo=recommendation.is_demo,
    )


def work_order_out(order: WorkOrder, *, department_name: str | None = None) -> WorkOrderOut:
    return WorkOrderOut(
        id=order.id,
        work_order_number=order.work_order_number,
        investigation_id=order.investigation_id,
        recommendation_id=order.recommendation_id,
        assigned_department_id=order.assigned_department_id,
        department_name=department_name,
        assigned_to=order.assigned_to,
        title=order.title,
        description=order.description,
        status=order.status,
        priority=order.priority,
        due_date=order.due_date,
        completed_at=order.completed_at,
        completion_notes=order.completion_notes,
        completed_by=order.completed_by,
        verified_at=order.verified_at,
        verified_by=order.verified_by,
        created_at=order.created_at,
        updated_at=order.updated_at,
        is_demo=order.is_demo,
        allowed_transitions=sorted(
            WORK_ORDER_TRANSITIONS.get(order.status, set()), key=lambda v: v.value
        ),
    )


def status_history_out(row: WorkOrderStatusHistory) -> StatusHistoryOut:
    return StatusHistoryOut(
        id=row.id,
        from_status=row.from_status,
        to_status=row.to_status,
        changed_by=row.changed_by,
        note=row.note,
        created_at=row.created_at,
    )


def verification_out(verification: Verification) -> VerificationOut:
    return VerificationOut(
        id=verification.id,
        verified_by=verification.verified_by,
        verification_status=verification.verification_status,
        notes=verification.notes,
        verified_at=verification.verified_at,
        created_at=verification.created_at,
    )


def work_order_detail(
    order: WorkOrder,
    *,
    department_name: str | None,
    history: list[WorkOrderStatusHistory],
    verifications: list[Verification],
    evidence: list[Evidence],
    allowed_transitions: list[Any],
    can_submit_completion: bool,
    can_verify: bool,
) -> WorkOrderDetail:
    base = work_order_out(order, department_name=department_name)
    return WorkOrderDetail(
        **base.model_dump(),
        history=[status_history_out(row) for row in history],
        verifications=[verification_out(row) for row in verifications],
        evidence=[evidence_out(row) for row in evidence],
        separation_of_duties=True,
        can_submit_completion=can_submit_completion,
        can_verify=can_verify,
    )


def audit_out(entry: AuditLog) -> AuditLogOut:
    return AuditLogOut(
        id=entry.id,
        actor_id=entry.actor_id,
        actor_label=entry.actor_label,
        action=entry.action,
        entity_type=entry.entity_type,
        entity_id=entry.entity_id,
        request_id=entry.request_id,
        summary=entry.summary,
        metadata=dict(entry.metadata_json or {}),
        created_at=entry.created_at,
    )
