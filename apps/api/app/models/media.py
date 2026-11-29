"""Video, processing-job, detection, evidence and live-session models."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TenantScopedMixin, TimestampMixin, UUIDPrimaryKeyMixin
from app.models._types import enum_column
from app.models.enums import (
    CaptureMethod,
    DuplicateMatchKind,
    EvidenceSourceType,
    EvidenceType,
    JobStage,
    JobStatus,
    LiveSessionStatus,
    ProvenanceState,
    VerificationCheckResult,
    VerificationCheckType,
    VideoForensicsCheckResult,
    VideoForensicsOverallStatus,
    VideoForensicsReviewDecision,
    VideoSourceType,
    VideoStatus,
)


class Video(UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    __tablename__ = "videos"
    __table_args__ = (
        UniqueConstraint("id", "organization_id", name="uq_videos_id_organization_id"),
        ForeignKeyConstraint(
            ["camera_id", "organization_id"],
            ["cameras.id", "cameras.organization_id"],
            name="fk_videos_camera_tenant",
        ),
        ForeignKeyConstraint(
            ["incident_id", "organization_id"],
            ["incidents.id", "incidents.organization_id"],
            name="fk_videos_incident_tenant",
        ),
        ForeignKeyConstraint(
            ["uploaded_by", "organization_id"],
            ["users.id", "users.organization_id"],
            name="fk_videos_uploaded_by_tenant",
        ),
        Index("ix_videos_org_created_at", "organization_id", text("created_at DESC")),
        Index("ix_videos_checksum_sha256", "organization_id", "checksum_sha256"),
    )

    camera_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), index=True)
    incident_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), index=True)
    incident_category: Mapped[str | None] = mapped_column(String(80))
    uploaded_by: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    upload_source: Mapped[str] = mapped_column(String(64), nullable=False, default="user_upload")
    uploaded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reported_latitude: Mapped[float | None] = mapped_column(Float)
    reported_longitude: Mapped[float | None] = mapped_column(Float)
    reported_location_label: Mapped[str | None] = mapped_column(String(300))
    reported_incident_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    storage_key: Mapped[str] = mapped_column(String(512), nullable=False, unique=True)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(120), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    checksum_sha256: Mapped[str | None] = mapped_column(String(64))
    source_type: Mapped[VideoSourceType] = mapped_column(enum_column(VideoSourceType), nullable=False)
    recorded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_seconds: Mapped[float | None] = mapped_column(Float)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    frame_rate: Mapped[float | None] = mapped_column(Float)
    status: Mapped[VideoStatus] = mapped_column(
        enum_column(VideoStatus), nullable=False, default=VideoStatus.PENDING_UPLOAD
    )
    validation_error: Mapped[str | None] = mapped_column(String(500))
    retention_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # Advisory forensic verification result — never definitive proof.
    verification_result: Mapped[dict | None] = mapped_column(JSONB, nullable=True)


class AIJob(UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    __tablename__ = "ai_jobs"
    __table_args__ = (
        UniqueConstraint("id", "organization_id", name="uq_ai_jobs_id_organization_id"),
        UniqueConstraint("organization_id", "idempotency_key", name="uq_ai_jobs_org_idempotency_key"),
        ForeignKeyConstraint(
            ["video_id", "organization_id"],
            ["videos.id", "videos.organization_id"],
            name="fk_ai_jobs_video_tenant",
        ),
        Index("ix_ai_jobs_org_status_created", "organization_id", "status", text("created_at DESC")),
    )

    video_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    job_type: Mapped[str] = mapped_column(String(40), nullable=False, default="video_analysis")
    status: Mapped[JobStatus] = mapped_column(
        enum_column(JobStatus), nullable=False, default=JobStatus.QUEUED
    )
    stage: Mapped[JobStage] = mapped_column(
        enum_column(JobStage), nullable=False, default=JobStage.QUEUED
    )
    progress: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    model_name: Mapped[str | None] = mapped_column(String(120))
    model_version: Mapped[str | None] = mapped_column(String(64))
    weights_sha256: Mapped[str | None] = mapped_column(String(64))
    event_rules_version: Mapped[str | None] = mapped_column(String(64))
    config_snapshot: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    result_summary: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    lease_owner: Mapped[str | None] = mapped_column(String(120))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_code: Mapped[str | None] = mapped_column(String(80))
    error_message_safe: Mapped[str | None] = mapped_column(String(500))
    created_by: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True))


class Detection(UUIDPrimaryKeyMixin, TenantScopedMixin, Base):
    """Per-sampled-frame detection used for audit and evidence rendering."""

    __tablename__ = "detections"
    __table_args__ = (
        ForeignKeyConstraint(
            ["job_id", "organization_id"],
            ["ai_jobs.id", "ai_jobs.organization_id"],
            name="fk_detections_job_tenant",
        ),
        Index("ix_detections_job_id_frame_number", "job_id", "frame_number"),
    )

    job_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    frame_number: Mapped[int] = mapped_column(Integer, nullable=False)
    timestamp_offset_seconds: Mapped[float] = mapped_column(Float, nullable=False)
    class_label: Mapped[str] = mapped_column(String(40), nullable=False)
    class_id: Mapped[int] = mapped_column(Integer, nullable=False)
    bbox: Mapped[list] = mapped_column(JSONB, nullable=False)
    score: Mapped[float] = mapped_column(Float, nullable=False)
    track_id: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )


class Evidence(UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    """Evidence metadata. Bytes live in private object storage only."""

    __tablename__ = "evidence"
    __table_args__ = (
        UniqueConstraint("id", "organization_id", name="uq_evidence_id_organization_id"),
        ForeignKeyConstraint(
            ["incident_id", "organization_id"],
            ["incidents.id", "incidents.organization_id"],
            name="fk_evidence_incident_tenant",
        ),
        ForeignKeyConstraint(
            ["investigation_id", "organization_id"],
            ["investigations.id", "investigations.organization_id"],
            name="fk_evidence_investigation_tenant",
        ),
        ForeignKeyConstraint(
            ["work_order_id", "organization_id"],
            ["work_orders.id", "work_orders.organization_id"],
            name="fk_evidence_work_order_tenant",
        ),
        ForeignKeyConstraint(
            ["camera_id", "organization_id"],
            ["cameras.id", "cameras.organization_id"],
            name="fk_evidence_camera_tenant",
        ),
        ForeignKeyConstraint(
            ["created_by", "organization_id"],
            ["users.id", "users.organization_id"],
            name="fk_evidence_created_by_tenant",
        ),
        Index("ix_evidence_camera_id", "camera_id"),
        Index("ix_evidence_checksum_sha256", "organization_id", "checksum_sha256"),
        Index("ix_evidence_perceptual_hash", "organization_id", "perceptual_hash"),
    )

    evidence_code: Mapped[str | None] = mapped_column(String(64), index=True)
    incident_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), index=True)
    investigation_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), index=True)
    work_order_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), index=True)
    # Nullable for user uploads; NEVER fabricated for gallery images.
    camera_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True))
    camera_serial_snapshot: Mapped[str | None] = mapped_column(String(64))

    source_type: Mapped[EvidenceSourceType] = mapped_column(
        enum_column(EvidenceSourceType),
        nullable=False,
        default=EvidenceSourceType.CCTV_FRAME,
    )
    capture_method: Mapped[CaptureMethod | None] = mapped_column(enum_column(CaptureMethod))
    original_file_reference: Mapped[str | None] = mapped_column(String(512))

    storage_key: Mapped[str] = mapped_column(String(512), nullable=False, unique=True)
    evidence_type: Mapped[EvidenceType] = mapped_column(enum_column(EvidenceType), nullable=False)
    label: Mapped[str | None] = mapped_column(String(200))
    content_type: Mapped[str] = mapped_column(String(120), nullable=False)
    original_filename: Mapped[str | None] = mapped_column(String(255))
    file_size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    checksum_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    perceptual_hash: Mapped[str | None] = mapped_column(String(64))

    timestamp_in_video: Mapped[float | None] = mapped_column(Float)
    stream_session_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True))
    frame_number: Mapped[int | None] = mapped_column(Integer)
    frame_hash: Mapped[str | None] = mapped_column(String(64))

    # Strictly segregated 4-location provenance fields
    reported_latitude: Mapped[float | None] = mapped_column(Float)
    reported_longitude: Mapped[float | None] = mapped_column(Float)
    reported_incident_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    capture_latitude: Mapped[float | None] = mapped_column(Float)
    capture_longitude: Mapped[float | None] = mapped_column(Float)
    capture_accuracy_meters: Mapped[float | None] = mapped_column(Float)
    captured_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    upload_latitude: Mapped[float | None] = mapped_column(Float)
    upload_longitude: Mapped[float | None] = mapped_column(Float)
    upload_accuracy_meters: Mapped[float | None] = mapped_column(Float)

    camera_latitude_snapshot: Mapped[float | None] = mapped_column(Float)
    camera_longitude_snapshot: Mapped[float | None] = mapped_column(Float)

    metadata_json: Mapped[dict] = mapped_column(
        "metadata", JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    verification_status: Mapped[VerificationCheckResult] = mapped_column(
        enum_column(VerificationCheckResult),
        nullable=False,
        default=VerificationCheckResult.INSUFFICIENT_EVIDENCE,
    )
    duplicate_of_evidence_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True))

    created_by: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # Advisory forensic verification result — never definitive proof.
    verification_result: Mapped[dict | None] = mapped_column(JSONB, nullable=True)


class EvidenceVerificationCheck(UUIDPrimaryKeyMixin, TenantScopedMixin, Base):
    """Individual modular verification check result for an evidence item."""

    __tablename__ = "evidence_verification_checks"
    __table_args__ = (
        ForeignKeyConstraint(
            ["evidence_id", "organization_id"],
            ["evidence.id", "evidence.organization_id"],
            name="fk_evd_checks_evidence_tenant",
            ondelete="CASCADE",
        ),
        Index("ix_evd_checks_evidence_checked", "evidence_id", text("checked_at DESC")),
    )

    evidence_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    check_type: Mapped[VerificationCheckType] = mapped_column(
        enum_column(VerificationCheckType), nullable=False
    )
    result: Mapped[VerificationCheckResult] = mapped_column(
        enum_column(VerificationCheckResult), nullable=False
    )
    reason: Mapped[str] = mapped_column(String(1000), nullable=False)
    algorithm_version: Mapped[str] = mapped_column(String(64), nullable=False, default="1.0.0")
    checked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )
    supporting_data: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )


class EvidenceReviewHistory(UUIDPrimaryKeyMixin, TenantScopedMixin, Base):
    """Human verification decision log for image & video evidence."""

    __tablename__ = "evidence_review_history"
    __table_args__ = (
        ForeignKeyConstraint(
            ["evidence_id", "organization_id"],
            ["evidence.id", "evidence.organization_id"],
            name="fk_evd_review_evidence_tenant",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["reviewer_id", "organization_id"],
            ["users.id", "users.organization_id"],
            name="fk_evd_review_reviewer_tenant",
            ondelete="RESTRICT",
        ),
        Index("ix_evd_review_evidence_reviewed", "evidence_id", text("reviewed_at DESC")),
    )

    evidence_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    reviewer_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    decision: Mapped[VerificationCheckResult] = mapped_column(
        enum_column(VerificationCheckResult), nullable=False
    )
    notes: Mapped[str] = mapped_column(String(2000), nullable=False)
    reviewed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )


class LiveStreamSession(UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    """Server-side live/simulated live session state (never exposes stream secrets)."""

    __tablename__ = "live_stream_sessions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["camera_id", "organization_id"],
            ["cameras.id", "cameras.organization_id"],
            name="fk_live_stream_sessions_camera_tenant",
        ),
        Index("ix_live_stream_sessions_camera_status", "camera_id", "status"),
    )

    camera_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    status: Mapped[LiveSessionStatus] = mapped_column(
        enum_column(LiveSessionStatus), nullable=False, default=LiveSessionStatus.STOPPED
    )
    mode: Mapped[str] = mapped_column(String(40), nullable=False)
    is_simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    stopped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_by: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True))
    last_frame_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    detail: Mapped[str | None] = mapped_column(String(500))


class VideoForensicsReport(UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    """Advisory forensic authenticity report for an uploaded video.

    NEVER claims definitive truth or REAL/FAKE binary proof. Human reviewers
    retain final authority.
    """

    __tablename__ = "video_forensics_reports"
    __table_args__ = (
        UniqueConstraint("id", "organization_id", name="uq_vfr_id_organization_id"),
        UniqueConstraint("video_id", "organization_id", name="uq_vfr_video_organization"),
        ForeignKeyConstraint(
            ["video_id", "organization_id"],
            ["videos.id", "videos.organization_id"],
            name="fk_vfr_video_tenant",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["ai_job_id", "organization_id"],
            ["ai_jobs.id", "ai_jobs.organization_id"],
            name="fk_vfr_ai_job_tenant",
            ondelete="SET NULL",
        ),
        ForeignKeyConstraint(
            ["camera_id", "organization_id"],
            ["cameras.id", "cameras.organization_id"],
            name="fk_vfr_camera_tenant",
            ondelete="SET NULL",
        ),
        Index("ix_vfr_org_status", "organization_id", "overall_status"),
        Index("ix_vfr_video_fingerprint", "organization_id", "video_fingerprint"),
    )

    video_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    ai_job_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), index=True)

    # Background analysis job state mirrored on report for quick reads
    job_status: Mapped[JobStatus] = mapped_column(
        enum_column(JobStatus), nullable=False, default=JobStatus.QUEUED
    )
    job_progress: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    analysis_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    analysis_completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_details: Mapped[str | None] = mapped_column(String(1000))
    analysis_version: Mapped[str] = mapped_column(String(64), nullable=False, default="1.0.0")

    overall_status: Mapped[VideoForensicsOverallStatus] = mapped_column(
        enum_column(VideoForensicsOverallStatus),
        nullable=False,
        default=VideoForensicsOverallStatus.HUMAN_REVIEW_REQUIRED,
    )

    # FFprobe extracted metadata
    ffprobe_metadata: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    original_sha256: Mapped[str | None] = mapped_column(String(64))

    # Multi-modal fingerprinting & duplicate linking
    video_fingerprint: Mapped[str | None] = mapped_column(String(128))
    frame_phashes: Mapped[list] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    audio_fingerprint: Mapped[str | None] = mapped_column(String(128))
    duplicate_match_kind: Mapped[DuplicateMatchKind] = mapped_column(
        enum_column(DuplicateMatchKind),
        nullable=False,
        default=DuplicateMatchKind.INSUFFICIENT_COMPARISON_DATA,
    )
    exact_duplicate_video_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True))
    similar_videos: Mapped[list] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )

    # C2PA Content Credentials state & extracted summary
    c2pa_state: Mapped[ProvenanceState] = mapped_column(
        enum_column(ProvenanceState),
        nullable=False,
        default=ProvenanceState.NOT_PRESENT,
    )
    c2pa_details: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )

    # Location & time comparison
    reported_latitude: Mapped[float | None] = mapped_column(Float)
    reported_longitude: Mapped[float | None] = mapped_column(Float)
    reported_location_label: Mapped[str | None] = mapped_column(String(300))
    reported_incident_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    extracted_gps_latitude: Mapped[float | None] = mapped_column(Float)
    extracted_gps_longitude: Mapped[float | None] = mapped_column(Float)
    extracted_creation_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    timestamp_delta_seconds: Mapped[float | None] = mapped_column(Float)
    location_delta_meters: Mapped[float | None] = mapped_column(Float)

    # Registered camera / source verification snapshot (never exposes RTSP secrets)
    camera_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True))
    camera_serial_snapshot: Mapped[str | None] = mapped_column(String(64))
    camera_location_snapshot: Mapped[dict | None] = mapped_column(JSONB)
    camera_health_snapshot: Mapped[dict | None] = mapped_column(JSONB)

    # Timeline & flagged keyframe preview objects in private storage
    extracted_frames: Mapped[list] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    limitations: Mapped[list] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )

    # Latest human review summary
    human_verdict: Mapped[VideoForensicsReviewDecision | None] = mapped_column(
        enum_column(VideoForensicsReviewDecision)
    )
    human_verdict_by: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True))
    human_verdict_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    human_verdict_notes: Mapped[str | None] = mapped_column(String(2000))


class VideoVerificationResult(UUIDPrimaryKeyMixin, TenantScopedMixin, Base):
    """Per-module forensic check result linked to a video forensics report."""

    __tablename__ = "video_verification_results"
    __table_args__ = (
        ForeignKeyConstraint(
            ["report_id", "organization_id"],
            ["video_forensics_reports.id", "video_forensics_reports.organization_id"],
            name="fk_vvr_report_tenant",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["video_id", "organization_id"],
            ["videos.id", "videos.organization_id"],
            name="fk_vvr_video_tenant",
            ondelete="CASCADE",
        ),
        Index("ix_vvr_report_id", "report_id"),
        Index("ix_vvr_video_check", "video_id", "check_type"),
    )

    report_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    video_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    check_type: Mapped[str] = mapped_column(String(80), nullable=False)
    result: Mapped[VideoForensicsCheckResult] = mapped_column(
        enum_column(VideoForensicsCheckResult), nullable=False
    )
    explanation: Mapped[str] = mapped_column(String(2000), nullable=False)
    confidence: Mapped[float | None] = mapped_column(Float)
    model_version: Mapped[str | None] = mapped_column(String(160))
    relevant_timestamps: Mapped[list] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    supporting_data: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    limitations: Mapped[list] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )


class VideoReviewHistory(UUIDPrimaryKeyMixin, TenantScopedMixin, Base):
    """Immutable human review history log for video forensic decisions."""

    __tablename__ = "video_review_history"
    __table_args__ = (
        ForeignKeyConstraint(
            ["report_id", "organization_id"],
            ["video_forensics_reports.id", "video_forensics_reports.organization_id"],
            name="fk_vrh_report_tenant",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["video_id", "organization_id"],
            ["videos.id", "videos.organization_id"],
            name="fk_vrh_video_tenant",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["reviewer_id", "organization_id"],
            ["users.id", "users.organization_id"],
            name="fk_vrh_reviewer_tenant",
            ondelete="RESTRICT",
        ),
        Index("ix_vrh_video_reviewed", "video_id", text("reviewed_at DESC")),
    )

    report_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    video_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    reviewer_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    decision: Mapped[VideoForensicsReviewDecision] = mapped_column(
        enum_column(VideoForensicsReviewDecision), nullable=False
    )
    notes: Mapped[str] = mapped_column(String(2000), nullable=False)
    reviewed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )
