"""Domain request and response schemas."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any, Literal

from app.models.enums import (
    AccidentVerificationStatus,
    AssetType,
    CameraConnectionStatus,
    CameraSourceCategory,
    CameraSourceType,
    CameraType,
    CaptureMethod,
    ConditionStatus,
    DuplicateMatchKind,
    EvidenceSourceType,
    EvidenceType,
    IncidentSourceKind,
    IncidentType,
    InventoryCoverageStatus,
    InvestigationStatus,
    JobStage,
    JobStatus,
    LocationLevel,
    LocationQuality,
    Priority,
    ProvenanceState,
    RecommendationStatus,
    ResponsibilityStatus,
    ReviewDecision,
    ReviewStatus,
    Severity,
    VerificationCheckResult,
    VerificationCheckType,
    VerificationStatus,
    VideoForensicsCheckResult,
    VideoForensicsOverallStatus,
    VideoForensicsReviewDecision,
    VideoSourceType,
    VideoStatus,
    WorkOrderStatus,
)
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

# --------------------------------------------------------------------------- #
# Shared value objects
# --------------------------------------------------------------------------- #


class GeoPoint(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    quality: LocationQuality = LocationQuality.APPROXIMATE


class LocationOut(BaseModel):
    latitude: float
    longitude: float
    quality: LocationQuality


class DemoFlag(BaseModel):
    is_demo: bool = True


# --------------------------------------------------------------------------- #
# Auth and identity
# --------------------------------------------------------------------------- #


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)
    organization_slug: str | None = Field(default=None, max_length=80)


class OrganizationSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    slug: str
    organization_type: str
    city: str | None = None
    state: str | None = None
    is_demo: bool


class CurrentUser(BaseModel):
    id: uuid.UUID
    full_name: str
    email: str
    role: str
    department_id: uuid.UUID | None = None
    authorized_location_ids: list[uuid.UUID] = Field(default_factory=list)
    permissions: list[str]
    organization: OrganizationSummary
    csrf_token: str | None = None


class SessionResponse(BaseModel):
    user: CurrentUser
    expires_in: int


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=12, max_length=256)


class UserOut(BaseModel):
    id: uuid.UUID
    full_name: str
    email: str
    role: str
    department_id: uuid.UUID | None
    authorized_location_ids: list[uuid.UUID] = Field(default_factory=list)
    is_active: bool
    last_login_at: datetime | None
    created_at: datetime
    is_demo: bool


class UserCreateRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=200)
    email: EmailStr
    role: str
    department_id: uuid.UUID | None = None
    authorized_location_ids: list[uuid.UUID] = Field(default_factory=list)
    password: str = Field(min_length=12, max_length=256)


class UserUpdateRequest(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=200)
    role: str | None = None
    department_id: uuid.UUID | None = None
    authorized_location_ids: list[uuid.UUID] | None = None
    is_active: bool | None = None


# --------------------------------------------------------------------------- #
# Departments, contractors, assets and contracts
# --------------------------------------------------------------------------- #


class DepartmentCreate(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    department_type: str = Field(min_length=2, max_length=80)
    contact_email: EmailStr | None = None
    description: str | None = Field(default=None, max_length=1000)
    source_reference: str | None = Field(default=None, max_length=255)

    @field_validator("contact_email", mode="before")
    @classmethod
    def _coerce_empty_email(cls, value: Any) -> Any:
        if isinstance(value, str) and not value.strip():
            return None
        return value


class DepartmentOut(BaseModel):
    id: uuid.UUID
    name: str
    department_type: str
    contact_email: str | None
    description: str | None
    source_reference: str | None
    is_demo: bool
    created_at: datetime


class ContractorCreate(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    registration_number: str = Field(min_length=2, max_length=80)
    contact_email: EmailStr | None = None
    contact_phone: str | None = Field(default=None, max_length=40)
    source_reference: str | None = Field(default=None, max_length=255)

    @field_validator("contact_email", mode="before")
    @classmethod
    def _coerce_empty_email(cls, value: Any) -> Any:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("contact_phone", "source_reference", mode="before")
    @classmethod
    def _coerce_empty_optional_str(cls, value: Any) -> Any:
        if isinstance(value, str) and not value.strip():
            return None
        return value


class ContractorOut(BaseModel):
    id: uuid.UUID
    name: str
    registration_number: str
    contact_email: str | None
    contact_phone: str | None
    source_reference: str | None
    is_demo: bool
    created_at: datetime


class AssetCreate(BaseModel):
    asset_code: str = Field(min_length=2, max_length=80)
    name: str = Field(min_length=2, max_length=200)
    asset_type: AssetType
    address: str | None = Field(default=None, max_length=255)
    department_id: uuid.UUID | None = None
    location: GeoPoint | None = None
    condition_status: ConditionStatus = ConditionStatus.UNKNOWN
    source_reference: str | None = Field(default=None, max_length=255)


class AssetUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    asset_type: AssetType | None = None
    address: str | None = Field(default=None, max_length=255)
    department_id: uuid.UUID | None = None
    location: GeoPoint | None = None
    condition_status: ConditionStatus | None = None
    source_reference: str | None = Field(default=None, max_length=255)


class AssetOut(BaseModel):
    id: uuid.UUID
    asset_code: str
    name: str
    asset_type: AssetType
    address: str | None
    department_id: uuid.UUID | None
    location: LocationOut | None
    condition_status: ConditionStatus
    source_reference: str | None
    last_inspected_at: datetime | None
    is_demo: bool
    created_at: datetime


class ContractCreate(BaseModel):
    contractor_id: uuid.UUID
    department_id: uuid.UUID
    contract_number: str = Field(min_length=2, max_length=80)
    contract_type: str = Field(min_length=2, max_length=80)
    scope_description: str = Field(min_length=2, max_length=2000)
    start_date: date
    end_date: date
    warranty_end_date: date | None = None
    asset_ids: list[uuid.UUID] = Field(default_factory=list)
    source_reference: str | None = Field(default=None, max_length=255)

    @field_validator("end_date")
    @classmethod
    def _end_after_start(cls, value: date, info: Any) -> date:
        start = info.data.get("start_date")
        if start and value < start:
            raise ValueError("end_date must be on or after start_date")
        return value


class ContractOut(BaseModel):
    id: uuid.UUID
    contract_number: str
    contract_type: str
    contractor_id: uuid.UUID
    contractor_name: str | None = None
    department_id: uuid.UUID
    department_name: str | None = None
    scope_description: str
    start_date: date
    end_date: date
    warranty_end_date: date | None
    asset_ids: list[uuid.UUID] = Field(default_factory=list)
    source_reference: str | None
    is_demo: bool


class ContractMatch(BaseModel):
    contract_id: uuid.UUID
    contract_number: str
    contract_type: str
    contractor_id: uuid.UUID
    contractor_name: str
    scope_description: str
    start_date: date
    end_date: date
    is_active_on_event_date: bool
    date_note: str
    scope_notes: str | None = None
    source_reference: str | None = None


class ResponsibilityResponse(BaseModel):
    """Record match only. Never a legal or contractual finding."""

    status: ResponsibilityStatus
    asset_id: uuid.UUID | None
    asset_code: str | None = None
    asset_name: str | None = None
    match_method: str
    distance_meters: float | None = None
    owning_department_id: uuid.UUID | None = None
    owning_department_name: str | None = None
    contracts: list[ContractMatch] = Field(default_factory=list)
    missing_records: list[str] = Field(default_factory=list)
    conflicts: list[str] = Field(default_factory=list)
    source_references: list[str] = Field(default_factory=list)
    verification_required: bool = True
    disclaimer: str


class NearbyAsset(BaseModel):
    asset_id: uuid.UUID
    asset_code: str
    name: str
    asset_type: AssetType
    distance_meters: float
    department_id: uuid.UUID | None
    location: LocationOut | None


# --------------------------------------------------------------------------- #
# Geographic Location Hierarchy & Registry
# --------------------------------------------------------------------------- #


class LocationHierarchyCreate(BaseModel):
    parent_location_id: uuid.UUID | None = None
    location_level: LocationLevel
    name: str = Field(min_length=2, max_length=200)
    canonical_code: str = Field(min_length=1, max_length=32)
    municipal_corporation: str | None = Field(default=None, max_length=200)
    centroid_latitude: float | None = Field(default=None, ge=-90, le=90)
    centroid_longitude: float | None = Field(default=None, ge=-180, le=180)
    official_source: str | None = Field(default=None, max_length=255)
    verified_at: datetime | None = None
    coverage_status: InventoryCoverageStatus = InventoryCoverageStatus.UNKNOWN


class LocationHierarchyUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    municipal_corporation: str | None = Field(default=None, max_length=200)
    centroid_latitude: float | None = Field(default=None, ge=-90, le=90)
    centroid_longitude: float | None = Field(default=None, ge=-180, le=180)
    official_source: str | None = Field(default=None, max_length=255)
    verified_at: datetime | None = None
    coverage_status: InventoryCoverageStatus | None = None


class LocationHierarchyOut(BaseModel):
    id: uuid.UUID
    parent_location_id: uuid.UUID | None
    location_level: LocationLevel
    name: str
    canonical_code: str
    country_code: str | None
    state_code: str | None
    district_code: str | None
    city_code: str | None
    zone_code: str | None
    ward_code: str | None
    locality_code: str | None
    municipal_corporation: str | None
    full_path: str | None
    centroid_latitude: float | None
    centroid_longitude: float | None
    official_source: str | None
    verified_at: datetime | None
    coverage_status: InventoryCoverageStatus
    inventory_last_updated_at: datetime | None
    is_demo: bool
    created_at: datetime


class CameraStatusCounts(BaseModel):
    registered_cameras: int = 0
    online: int = 0
    offline: int = 0
    configuration_pending: int = 0
    connection_error: int = 0
    registered: int = 0
    retired: int = 0
    simulated: int = 0
    unknown: int = 0


class LocationRollupItem(BaseModel):
    location: LocationHierarchyOut
    counts: CameraStatusCounts
    child_count: int = 0


class CityDirectorySummary(BaseModel):
    location: LocationHierarchyOut
    counts: CameraStatusCounts
    registered_wards_count: int
    areas_with_cameras: list[LocationRollupItem] = Field(default_factory=list)
    areas_without_cameras: list[LocationRollupItem] = Field(default_factory=list)
    inventory_coverage: InventoryCoverageStatus
    last_inventory_update: datetime | None
    data_source: str | None
    verification_status: str
    accuracy_notice: str


# --------------------------------------------------------------------------- #
# Cameras
# --------------------------------------------------------------------------- #


class StreamConfigInput(BaseModel):
    """Write-only stream settings. Encrypted server-side; never returned by API."""

    protocol: Literal["rtsp", "onvif", "approved_adapter"] = "rtsp"
    host: str = Field(min_length=1, max_length=255)
    port: int = Field(default=554, ge=1, le=65535)
    path: str = Field(default="/stream1", max_length=255)
    username: str | None = Field(default=None, max_length=128)
    password: str | None = Field(default=None, max_length=256)
    cidr: str | None = Field(default=None, max_length=64)
    transport: Literal["tcp", "udp"] = "tcp"


class CameraCreate(BaseModel):
    # Optional if commissioning via location_id (serial auto-generated as camera_code).
    camera_code: str | None = Field(default=None, min_length=2, max_length=80)
    name: str = Field(min_length=2, max_length=200)
    camera_type: CameraType = CameraType.OTHER
    manufacturer: str | None = Field(default=None, max_length=120)
    model: str | None = Field(default=None, max_length=120)
    manufacturer_serial: str | None = Field(default=None, max_length=120)
    current_location_id: uuid.UUID | None = None
    street_address: str | None = Field(default=None, max_length=400)
    source_category: CameraSourceCategory = CameraSourceCategory.MUNICIPAL_GOVERNMENT_CCTV
    ownership: str | None = Field(default=None, max_length=200)
    source_type: CameraSourceType = CameraSourceType.UPLOAD_ASSOCIATION
    location: GeoPoint | None = None
    gps_accuracy_meters: float | None = Field(default=None, ge=0, le=50000)
    installed_at: date | None = None
    commissioned: bool = True
    is_draft: bool = False
    description: str | None = Field(default=None, max_length=1000)
    notes: str | None = Field(default=None, max_length=2000)
    is_enabled: bool = True
    responsible_department_id: uuid.UUID | None = None
    ownership_authorized: bool = False
    # A secret reference OR write-only stream_config. Raw credentials are NEVER returned.
    secret_reference: str | None = Field(default=None, max_length=255)
    stream_config: StreamConfigInput | None = None


class CameraUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    camera_type: CameraType | None = None
    manufacturer: str | None = Field(default=None, max_length=120)
    model: str | None = Field(default=None, max_length=120)
    manufacturer_serial: str | None = Field(default=None, max_length=120)
    street_address: str | None = Field(default=None, max_length=400)
    source_category: CameraSourceCategory | None = None
    ownership: str | None = Field(default=None, max_length=200)
    source_type: CameraSourceType | None = None
    description: str | None = Field(default=None, max_length=1000)
    notes: str | None = Field(default=None, max_length=2000)
    location: GeoPoint | None = None
    gps_accuracy_meters: float | None = Field(default=None, ge=0, le=50000)
    installed_at: date | None = None
    is_enabled: bool | None = None
    responsible_department_id: uuid.UUID | None = None
    ownership_authorized: bool | None = None
    secret_reference: str | None = Field(default=None, max_length=255)
    stream_config: StreamConfigInput | None = None


class CameraRelocateRequest(BaseModel):
    new_location_id: uuid.UUID
    street_address: str | None = Field(default=None, max_length=400)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    quality: LocationQuality = LocationQuality.SURVEYED
    gps_accuracy_meters: float | None = Field(default=None, ge=0, le=50000)
    reason: str = Field(min_length=4, max_length=500)


class CameraRetireRequest(BaseModel):
    reason: str = Field(min_length=4, max_length=500)


class CameraConnectionTestRequest(BaseModel):
    confirm_authorized: bool = False


class CameraHeartbeatRequest(BaseModel):
    protocol: str = Field(default="rtsp", max_length=40)
    frame_count_delta: int = Field(default=0, ge=0)
    detail: str | None = Field(default=None, max_length=500)


class CameraOut(BaseModel):
    id: uuid.UUID
    camera_code: str
    roadguard_serial: str | None = None
    manufacturer_serial: str | None = None
    name: str
    manufacturer: str | None = None
    model: str | None = None
    camera_type: CameraType = CameraType.OTHER
    source_category: CameraSourceCategory = CameraSourceCategory.MUNICIPAL_GOVERNMENT_CCTV
    ownership: str | None = None
    current_location_id: uuid.UUID | None = None
    location_path: str | None = None
    country_code: str | None = None
    state_code: str | None = None
    district_code: str | None = None
    city_code: str | None = None
    zone_code: str | None = None
    ward_code: str | None = None
    locality_code: str | None = None
    street_address: str | None = None
    gps_accuracy_meters: float | None = None
    description: str | None
    notes: str | None = None
    source_type: CameraSourceType
    location: LocationOut | None
    connection_status: CameraConnectionStatus
    is_enabled: bool
    is_demo: bool
    ownership_authorized: bool = False
    responsible_department_id: uuid.UUID | None = None
    responsible_department_name: str | None = None
    has_secret_reference: bool
    has_stream_credentials: bool = False
    stream_hint: str | None = None
    frame_count: int = 0
    registered_at: datetime | None = None
    installed_at: date | None = None
    commissioned_at: datetime | None = None
    retired_at: datetime | None = None
    retirement_reason: str | None = None
    last_seen_at: datetime | None
    created_at: datetime


class CameraHealthOut(BaseModel):
    camera_id: uuid.UUID
    roadguard_serial: str | None = None
    connection_status: CameraConnectionStatus
    is_simulated: bool
    last_seen_at: datetime | None
    last_frame_at: datetime | None = None
    detail: str | None = None
    live_enabled: bool
    protocol: str | None = None
    responsible_department_id: uuid.UUID | None = None


class CameraLocationHistoryOut(BaseModel):
    id: uuid.UUID
    camera_id: uuid.UUID
    previous_location_id: uuid.UUID | None
    previous_location_path: str | None = None
    new_location_id: uuid.UUID | None
    new_location_path: str | None = None
    previous_latitude: float | None
    previous_longitude: float | None
    new_latitude: float | None
    new_longitude: float | None
    effective_from: datetime
    effective_to: datetime | None
    changed_by: uuid.UUID | None
    reason: str
    created_at: datetime


class CameraConnectionLogOut(BaseModel):
    id: uuid.UUID
    camera_id: uuid.UUID
    test_status: CameraConnectionStatus
    protocol: str | None
    tested_at: datetime
    last_frame_at: datetime | None
    latency_ms: float | None
    error_code: str | None
    detail: str | None
    tested_by: uuid.UUID | None


class CameraCsvPreviewRow(BaseModel):
    row_number: int
    status: Literal["valid", "warning", "error"]
    name: str | None = None
    manufacturer_serial: str | None = None
    location_path: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class CameraCsvPreviewOut(BaseModel):
    filename: str
    detected_columns: list[str]
    total_rows: int
    valid_rows: int
    warning_rows: int
    error_rows: int
    rows: list[CameraCsvPreviewRow]


class CameraInventoryImportOut(BaseModel):
    id: uuid.UUID
    source: str
    filename: str
    imported_by: uuid.UUID
    imported_at: datetime
    total_rows: int
    successful_rows: int
    failed_rows: int
    status: str
    summary: dict[str, Any] = Field(default_factory=dict)
    failed_rows_report: list[dict[str, Any]] = Field(default_factory=list)


class CameraDetailOut(BaseModel):
    camera: CameraOut
    location_history: list[CameraLocationHistoryOut] = Field(default_factory=list)
    connection_logs: list[CameraConnectionLogOut] = Field(default_factory=list)
    incidents: list[dict[str, Any]] = Field(default_factory=list)
    jobs: list[dict[str, Any]] = Field(default_factory=list)
    evidence: list[dict[str, Any]] = Field(default_factory=list)


class CameraRegistrySummary(BaseModel):
    counts: CameraStatusCounts
    by_state: list[dict[str, Any]] = Field(default_factory=list)
    by_city: list[dict[str, Any]] = Field(default_factory=list)
    by_ward: list[dict[str, Any]] = Field(default_factory=list)
    recent_failures: list[dict[str, Any]] = Field(default_factory=list)
    last_inventory_update: datetime | None = None
    accuracy_notice: str



# --------------------------------------------------------------------------- #
# Videos, jobs and evidence
# --------------------------------------------------------------------------- #


class UploadUrlRequest(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    content_type: str = Field(min_length=3, max_length=120)
    file_size_bytes: int = Field(gt=0)
    camera_id: uuid.UUID | None = None
    incident_id: uuid.UUID | None = None
    incident_category: str | None = Field(default=None, max_length=80)
    upload_source: str = Field(default="user_upload", max_length=64)
    reported_latitude: float | None = Field(default=None, ge=-90, le=90)
    reported_longitude: float | None = Field(default=None, ge=-180, le=180)
    reported_location_label: str | None = Field(default=None, max_length=300)
    reported_incident_at: datetime | None = None
    recorded_at: datetime | None = None
    source_type: VideoSourceType = VideoSourceType.UPLOAD


class UploadUrlResponse(BaseModel):
    video_id: uuid.UUID
    upload_url: str
    upload_method: Literal["PUT"] = "PUT"
    expires_at: datetime
    max_bytes: int


class VerificationFileSummary(BaseModel):
    detected_format: str | None = None
    file_size_bytes: int | None = None
    is_decodable: bool | None = None
    issues: list[str] = Field(default_factory=list)


class VerificationExifSummary(BaseModel):
    camera_make: str | None = None
    camera_model: str | None = None
    software: str | None = None
    datetime_original: str | None = None
    gps_latitude: float | None = None
    gps_longitude: float | None = None
    gps_altitude: float | None = None
    image_width: int | None = None
    image_height: int | None = None


class ImageVerificationOut(BaseModel):
    """Advisory image authenticity and location verification result.

    IMPORTANT: These findings are advisory only. They assist human reviewers
    but cannot conclusively prove or disprove image authenticity.
    """

    file_integrity: str
    metadata_status: str
    location_status: str
    location_match_distance_meters: float | None = None
    capture_time_status: str
    manipulation_assessment: str
    manipulation_indicators: list[str] = Field(default_factory=list)
    ai_generated_screening: str
    provenance_status: str
    overall_status: str
    exif_summary: VerificationExifSummary = Field(default_factory=VerificationExifSummary)
    file_summary: VerificationFileSummary = Field(default_factory=VerificationFileSummary)
    limitations: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class VideoVerificationOut(BaseModel):
    """Advisory video authenticity verification result.

    IMPORTANT: These findings are advisory only. They assist human reviewers
    but cannot conclusively prove or disprove video authenticity.
    """

    file_integrity: str
    metadata_status: str
    duration_seconds: float | None = None
    frame_rate: float | None = None
    resolution: str | None = None
    has_audio: bool = False
    codec: str | None = None
    container_format: str | None = None
    manipulation_assessment: str
    manipulation_indicators: list[str] = Field(default_factory=list)
    ai_generated_screening: str
    camera_source_verified: bool = False
    provenance_status: str
    overall_status: str
    limitations: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class VideoOut(BaseModel):
    id: uuid.UUID
    camera_id: uuid.UUID | None
    incident_id: uuid.UUID | None = None
    incident_category: str | None = None
    upload_source: str = "user_upload"
    uploaded_at: datetime | None = None
    reported_latitude: float | None = None
    reported_longitude: float | None = None
    reported_location_label: str | None = None
    reported_incident_at: datetime | None = None
    original_filename: str
    content_type: str
    file_size_bytes: int
    checksum_sha256: str | None
    source_type: VideoSourceType
    status: VideoStatus
    recorded_at: datetime | None
    duration_seconds: float | None
    width: int | None
    height: int | None
    frame_rate: float | None
    validation_error: str | None
    uploaded_by: uuid.UUID
    created_at: datetime
    is_demo: bool
    verification_result: dict[str, Any] | None = None


class VideoVerificationResultOut(BaseModel):
    id: uuid.UUID
    check_type: str
    result: VideoForensicsCheckResult
    explanation: str
    confidence: float | None = None
    model_version: str | None = None
    relevant_timestamps: list[float] = Field(default_factory=list)
    supporting_data: dict[str, Any] = Field(default_factory=dict)
    limitations: list[str] = Field(default_factory=list)
    created_at: datetime


class VideoReviewHistoryOut(BaseModel):
    id: uuid.UUID
    reviewer_id: uuid.UUID
    reviewer_label: str | None = None
    decision: VideoForensicsReviewDecision
    notes: str
    reviewed_at: datetime


class ForensicFrameOut(BaseModel):
    frame_number: int
    timestamp_seconds: float
    is_flagged: bool = False
    flag_reasons: list[str] = Field(default_factory=list)


class VideoForensicsReportOut(BaseModel):
    id: uuid.UUID
    video_id: uuid.UUID
    ai_job_id: uuid.UUID | None = None
    job_status: JobStatus
    job_progress: int
    analysis_started_at: datetime | None = None
    analysis_completed_at: datetime | None = None
    error_details: str | None = None
    analysis_version: str
    overall_status: VideoForensicsOverallStatus
    ffprobe_metadata: dict[str, Any] = Field(default_factory=dict)
    original_sha256: str | None = None
    video_fingerprint: str | None = None
    audio_fingerprint: str | None = None
    duplicate_match_kind: DuplicateMatchKind
    exact_duplicate_video_id: uuid.UUID | None = None
    similar_videos: list[dict[str, Any]] = Field(default_factory=list)
    c2pa_state: ProvenanceState
    c2pa_details: dict[str, Any] = Field(default_factory=dict)
    reported_latitude: float | None = None
    reported_longitude: float | None = None
    reported_location_label: str | None = None
    reported_incident_at: datetime | None = None
    extracted_gps_latitude: float | None = None
    extracted_gps_longitude: float | None = None
    extracted_creation_time: datetime | None = None
    timestamp_delta_seconds: float | None = None
    location_delta_meters: float | None = None
    camera_id: uuid.UUID | None = None
    camera_serial_snapshot: str | None = None
    camera_location_snapshot: dict[str, Any] | None = None
    camera_health_snapshot: dict[str, Any] | None = None
    extracted_frames: list[ForensicFrameOut] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    human_verdict: VideoForensicsReviewDecision | None = None
    human_verdict_by: uuid.UUID | None = None
    human_verdict_at: datetime | None = None
    human_verdict_notes: str | None = None
    created_at: datetime
    updated_at: datetime


class VideoForensicsBundleOut(BaseModel):
    video: VideoOut
    report: VideoForensicsReportOut | None = None
    checks: list[VideoVerificationResultOut] = Field(default_factory=list)
    reviews: list[VideoReviewHistoryOut] = Field(default_factory=list)
    disclaimer: str = (
        "Advisory forensic report only. Automated signals never prove authenticity or fault; "
        "authorized human reviewers retain final authority."
    )


class VideoForensicsAnalyzeRequest(BaseModel):
    force: bool = False
    run_visual_check: bool = False
    async_job: bool = True


class VideoForensicsReviewRequest(BaseModel):
    decision: VideoForensicsReviewDecision
    notes: str = Field(min_length=4, max_length=2000)


class VideoForensicsSummaryOut(BaseModel):
    total_reports: int
    by_overall_status: dict[str, int] = Field(default_factory=dict)
    pending_human_review: int = 0
    flagged_ai_or_manipulation: int = 0


class JobOut(BaseModel):
    id: uuid.UUID
    video_id: uuid.UUID
    job_type: str = "video_analysis"
    status: JobStatus
    stage: JobStage
    progress: int
    attempts: int
    model_name: str | None
    model_version: str | None
    event_rules_version: str | None
    result_summary: dict[str, Any] = Field(default_factory=dict)
    error_code: str | None
    error_message_safe: str | None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    can_retry: bool = False


class ProcessVideoRequest(BaseModel):
    force_reprocess: bool = False


class StepUpRequest(BaseModel):
    """Explicit acknowledgement required for live camera operations."""

    confirm: bool = False


# --------------------------------------------------------------------------- #
# Incidents and evidence
# --------------------------------------------------------------------------- #


class IncidentOut(BaseModel):
    id: uuid.UUID
    incident_code: str | None = None
    incident_type: IncidentType
    source_kind: IncidentSourceKind
    severity: Severity | None
    model_score: float | None
    event_time: datetime
    start_offset_seconds: float | None
    end_offset_seconds: float | None
    location: LocationOut | None
    description: str
    review_status: ReviewStatus
    reviewed_by: uuid.UUID | None
    reviewed_at: datetime | None
    review_notes: str | None
    camera_id: uuid.UUID | None
    camera_code: str | None = None
    roadguard_serial: str | None = None
    video_id: uuid.UUID | None
    ai_job_id: uuid.UUID | None
    model_name: str | None
    model_version: str | None
    rule_name: str | None
    rule_version: str | None
    track_ids: list[Any] = Field(default_factory=list)
    features: dict[str, Any] = Field(default_factory=dict)
    reason_codes: list[Any] = Field(default_factory=list)
    limitations: list[Any] = Field(default_factory=list)
    is_demo: bool
    created_at: datetime


class IncidentReviewRequest(BaseModel):
    decision: ReviewDecision
    notes: str | None = Field(default=None, max_length=2000)


class ManualIncidentRequest(BaseModel):
    incident_type: IncidentType = IncidentType.MANUAL_ROAD_HAZARD
    description: str = Field(min_length=5, max_length=2000)
    event_time: datetime
    severity: Severity | None = None
    camera_id: uuid.UUID | None = None
    location: GeoPoint | None = None


class EvidenceVerificationCheckOut(BaseModel):
    id: uuid.UUID
    evidence_id: uuid.UUID
    check_type: VerificationCheckType
    result: VerificationCheckResult
    reason: str
    algorithm_version: str
    checked_at: datetime
    supporting_data: dict[str, Any] = Field(default_factory=dict)


class EvidenceReviewHistoryOut(BaseModel):
    id: uuid.UUID
    evidence_id: uuid.UUID
    reviewer_id: uuid.UUID
    reviewer_label: str | None = None
    decision: VerificationCheckResult
    notes: str
    reviewed_at: datetime


class EvidenceReviewRequest(BaseModel):
    decision: VerificationCheckResult
    notes: str = Field(min_length=4, max_length=2000)


class EvidenceOut(BaseModel):
    id: uuid.UUID
    evidence_code: str | None = None
    evidence_type: EvidenceType
    source_type: EvidenceSourceType = EvidenceSourceType.CCTV_FRAME
    capture_method: CaptureMethod | None = None
    label: str | None
    content_type: str
    original_filename: str | None
    original_file_reference: str | None = None
    file_size_bytes: int
    checksum_sha256: str
    perceptual_hash: str | None = None
    timestamp_in_video: float | None
    frame_number: int | None = None
    frame_hash: str | None = None
    camera_id: uuid.UUID | None = None
    camera_serial_snapshot: str | None = None
    stream_session_id: uuid.UUID | None = None
    incident_id: uuid.UUID | None
    incident_code: str | None = None
    investigation_id: uuid.UUID | None
    work_order_id: uuid.UUID | None
    reported_latitude: float | None = None
    reported_longitude: float | None = None
    reported_incident_at: datetime | None = None
    capture_latitude: float | None = None
    capture_longitude: float | None = None
    capture_accuracy_meters: float | None = None
    captured_at: datetime | None = None
    upload_latitude: float | None = None
    upload_longitude: float | None = None
    upload_accuracy_meters: float | None = None
    camera_latitude_snapshot: float | None = None
    camera_longitude_snapshot: float | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    verification_status: VerificationCheckResult = VerificationCheckResult.INSUFFICIENT_EVIDENCE
    duplicate_of_evidence_id: uuid.UUID | None = None
    verification_result: dict[str, Any] | None = None
    created_at: datetime
    is_demo: bool


class EvidenceDetailOut(BaseModel):
    evidence: EvidenceOut
    checks: list[EvidenceVerificationCheckOut] = Field(default_factory=list)
    reviews: list[EvidenceReviewHistoryOut] = Field(default_factory=list)
    camera: CameraOut | None = None


class EvidenceUrlOut(BaseModel):
    evidence_id: uuid.UUID
    url: str
    expires_in: int
    content_type: str


class PlaybackUrlOut(BaseModel):
    video_id: uuid.UUID
    url: str
    expires_in: int


# --------------------------------------------------------------------------- #
# Historical accidents and hotspots
# --------------------------------------------------------------------------- #


class AccidentRecordOut(BaseModel):
    id: uuid.UUID
    external_reference: str | None
    location: LocationOut | None
    accident_time: datetime | None
    accident_date: date | None
    accident_type: str | None
    severity: str | None
    road_name: str | None
    source_name: str
    source_reference: str
    verification_status: AccidentVerificationStatus
    import_batch_id: uuid.UUID | None
    is_demo: bool


class AccidentImportResult(BaseModel):
    import_batch_id: uuid.UUID
    imported: int
    skipped: int
    errors: list[str] = Field(default_factory=list)
    is_demo: bool


class HotspotAnalyzeRequest(BaseModel):
    radius_meters: float = Field(default=250, ge=25, le=5000)
    min_size: int = Field(default=2, ge=2, le=50)
    window_from: datetime | None = None
    window_to: datetime | None = None


class HotspotCluster(BaseModel):
    cluster_key: str
    latitude: float
    longitude: float
    radius_meters: float
    counts: dict[str, int]
    total_records: int
    source_mix: list[str]
    categories: dict[str, int]
    first_seen: datetime | None
    last_seen: datetime | None
    record_ids: list[uuid.UUID]
    label: str


class HotspotAnalysisOut(BaseModel):
    id: uuid.UUID
    method: str
    radius_meters: float
    min_size: int
    window_from: datetime | None
    window_to: datetime | None
    generated_at: datetime
    methodology_note: str
    data_sources: list[str]
    clusters: list[HotspotCluster]
    unlocated_count: int
    is_demo: bool


class FeatureCollection(BaseModel):
    type: Literal["FeatureCollection"] = "FeatureCollection"
    features: list[dict[str, Any]]
    properties: dict[str, Any]


# --------------------------------------------------------------------------- #
# Incidents analytics
# --------------------------------------------------------------------------- #


class IncidentAnalytics(BaseModel):
    window_from: datetime | None
    window_to: datetime | None
    total: int
    by_review_status: dict[str, int]
    by_type: dict[str, int]
    by_source_kind: dict[str, int]
    confirmed_observations: int
    pending_candidates: int
    historical_accidents_in_window: int
    data_note: str


# --------------------------------------------------------------------------- #
# Investigations and recommendations
# --------------------------------------------------------------------------- #


class InvestigationCreate(BaseModel):
    incident_id: uuid.UUID | None = None
    asset_id: uuid.UUID | None = None
    title: str = Field(min_length=4, max_length=250)
    summary: str | None = Field(default=None, max_length=2000)
    assigned_department_id: uuid.UUID | None = None
    observed_facts: list[str] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)


class InvestigationUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=4, max_length=250)
    summary: str | None = Field(default=None, max_length=2000)
    status: InvestigationStatus | None = None
    observed_facts: list[str] | None = None
    missing_information: list[str] | None = None


class InvestigationAssign(BaseModel):
    department_id: uuid.UUID | None = None
    assigned_to: uuid.UUID | None = None
    note: str | None = Field(default=None, max_length=1000)


class Hypothesis(BaseModel):
    hypothesis: str
    supporting_record_ids: list[str] = Field(default_factory=list)
    counter_evidence: list[str] = Field(default_factory=list)
    confidence_label: Literal["low", "medium", "high"]


class InvestigationAnalysis(BaseModel):
    investigation_id: uuid.UUID
    analysis_source: Literal["deterministic", "llm"]
    model_name: str | None
    generated_at: datetime
    observed_facts: list[str]
    potential_root_causes: list[Hypothesis]
    missing_information: list[str]
    potentially_relevant_authorities: list[str]
    recommended_actions: list[dict[str, Any]]
    limitations: list[str]
    human_verification_required: bool = True


class RecommendationCreate(BaseModel):
    recommendation_text: str = Field(min_length=5, max_length=2000)
    rationale: str = Field(min_length=5, max_length=2000)
    priority: Priority = Priority.MEDIUM
    limitations: list[str] = Field(default_factory=list)


class RecommendationReview(BaseModel):
    decision: Literal["approved", "rejected"]
    notes: str | None = Field(default=None, max_length=2000)


class RecommendationOut(BaseModel):
    id: uuid.UUID
    investigation_id: uuid.UUID
    recommendation_text: str
    rationale: str
    priority: Priority
    status: RecommendationStatus
    model_name: str | None
    model_version: str | None
    limitations: list[Any] = Field(default_factory=list)
    created_by: uuid.UUID
    reviewed_by: uuid.UUID | None
    reviewed_at: datetime | None
    review_notes: str | None
    created_at: datetime
    is_demo: bool


class InvestigationOut(BaseModel):
    id: uuid.UUID
    case_number: str
    title: str
    summary: str | None
    incident_id: uuid.UUID | None
    asset_id: uuid.UUID | None
    assigned_department_id: uuid.UUID | None
    assigned_to: uuid.UUID | None
    status: InvestigationStatus
    responsibility_status: ResponsibilityStatus | None
    observed_facts: list[Any]
    hypotheses: list[Any]
    missing_information: list[Any]
    analysis_source: str | None
    analysis_model: str | None
    analysis_generated_at: datetime | None
    opened_by: uuid.UUID
    closed_at: datetime | None
    created_at: datetime
    updated_at: datetime
    is_demo: bool


# --------------------------------------------------------------------------- #
# Work orders
# --------------------------------------------------------------------------- #


class WorkOrderCreate(BaseModel):
    investigation_id: uuid.UUID
    recommendation_id: uuid.UUID | None = None
    assigned_department_id: uuid.UUID
    assigned_to: uuid.UUID | None = None
    title: str = Field(min_length=4, max_length=250)
    description: str = Field(min_length=5, max_length=4000)
    priority: Priority = Priority.MEDIUM
    due_date: date | None = None

    @field_validator("due_date", mode="before")
    @classmethod
    def _coerce_empty_due_date(cls, value: Any) -> Any:
        if isinstance(value, str) and not value.strip():
            return None
        return value


class WorkOrderUpdate(BaseModel):
    status: WorkOrderStatus | None = None
    assigned_to: uuid.UUID | None = None
    priority: Priority | None = None
    due_date: date | None = None
    title: str | None = Field(default=None, min_length=4, max_length=250)
    description: str | None = Field(default=None, min_length=5, max_length=4000)
    note: str | None = Field(default=None, max_length=2000)


class CompletionSubmit(BaseModel):
    completion_notes: str = Field(min_length=5, max_length=4000)
    evidence_ids: list[uuid.UUID] = Field(default_factory=list)


class VerificationSubmit(BaseModel):
    verification_status: VerificationStatus
    notes: str = Field(min_length=5, max_length=2000)


class StatusHistoryOut(BaseModel):
    id: uuid.UUID
    from_status: WorkOrderStatus | None
    to_status: WorkOrderStatus
    changed_by: uuid.UUID
    note: str | None
    created_at: datetime


class VerificationOut(BaseModel):
    id: uuid.UUID
    verified_by: uuid.UUID
    verification_status: VerificationStatus
    notes: str
    verified_at: datetime
    created_at: datetime


class WorkOrderOut(BaseModel):
    id: uuid.UUID
    work_order_number: str
    investigation_id: uuid.UUID
    recommendation_id: uuid.UUID | None
    assigned_department_id: uuid.UUID
    department_name: str | None = None
    assigned_to: uuid.UUID | None
    title: str
    description: str
    status: WorkOrderStatus
    priority: Priority
    due_date: date | None
    completed_at: datetime | None
    completion_notes: str | None
    completed_by: uuid.UUID | None
    verified_at: datetime | None
    verified_by: uuid.UUID | None
    created_at: datetime
    updated_at: datetime
    is_demo: bool
    allowed_transitions: list[WorkOrderStatus] = Field(default_factory=list)


class WorkOrderDetail(WorkOrderOut):
    history: list[StatusHistoryOut] = Field(default_factory=list)
    verifications: list[VerificationOut] = Field(default_factory=list)
    evidence: list[EvidenceOut] = Field(default_factory=list)
    separation_of_duties: bool = True
    can_submit_completion: bool = False
    can_verify: bool = False


# --------------------------------------------------------------------------- #
# Audit and meta
# --------------------------------------------------------------------------- #


class AuditLogOut(BaseModel):
    id: uuid.UUID
    actor_id: uuid.UUID | None
    actor_label: str | None
    action: str
    entity_type: str
    entity_id: uuid.UUID | None
    request_id: str | None
    summary: str | None
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class BootstrapMeta(BaseModel):
    environment: str
    demo_mode: bool
    permissions: list[str]
    roles: list[str]
    max_upload_bytes: int
    max_video_duration_seconds: int
    supported_content_types: list[str]
    live_cctv_enabled: bool
    llm_enabled: bool
    detector_backend: str
