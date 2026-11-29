"""Controlled vocabularies used across the API, database and AI worker."""

from __future__ import annotations

from enum import StrEnum


class OrganizationType(StrEnum):
    MUNICIPALITY = "municipality"
    POLICE = "police"
    ROAD_AUTHORITY = "road_authority"
    DEMO = "demo"


class LocationLevel(StrEnum):
    COUNTRY = "country"
    STATE = "state"
    DISTRICT = "district"
    CITY = "city"
    ZONE = "zone"
    WARD = "ward"
    LOCALITY = "locality"


class InventoryCoverageStatus(StrEnum):
    UNKNOWN = "unknown"
    PARTIAL = "partial"
    VERIFIED_COMPLETE = "verified_complete"


class CameraType(StrEnum):
    FIXED_DOME = "fixed_dome"
    PTZ = "ptz"
    ANPR = "anpr"
    BULLET = "bullet"
    MULTISENSOR = "multisensor"
    PANORAMIC = "panoramic"
    BODY_WORN_DOCK = "body_worn_dock"
    MOBILE_UNIT = "mobile_unit"
    OTHER = "other"


class CameraSourceCategory(StrEnum):
    MUNICIPAL_GOVERNMENT_CCTV = "municipal_government_cctv"
    TRAFFIC_POLICE_CCTV = "traffic_police_cctv"
    PRIVATE_AUTHORIZED_CCTV = "private_authorized_cctv"
    REGISTERED_INSTITUTIONAL_CCTV = "registered_institutional_cctv"
    OTHER_AUTHORIZED_SOURCE = "other_authorized_source"


class CameraSourceType(StrEnum):
    UPLOAD_ASSOCIATION = "upload_association"
    RTSP = "rtsp"
    DEMO_REPLAY = "demo_replay"
    ONVIF = "onvif"
    APPROVED_ADAPTER = "approved_adapter"
    NOT_CONFIGURED = "not_configured"


class CameraConnectionStatus(StrEnum):
    REGISTERED = "registered"
    CONFIGURATION_PENDING = "configuration_pending"
    ONLINE = "online"
    OFFLINE = "offline"
    CONNECTION_ERROR = "connection_error"
    RETIRED = "retired"
    UNKNOWN = "unknown"
    SIMULATED = "simulated"


class VideoSourceType(StrEnum):
    UPLOAD = "upload"
    RTSP_RECORDING = "rtsp_recording"
    DEMO_REPLAY = "demo_replay"


class VideoStatus(StrEnum):
    PENDING_UPLOAD = "pending_upload"
    UPLOADED = "uploaded"
    PROCESSING = "processing"
    PROCESSED = "processed"
    VALIDATION_FAILED = "validation_failed"
    FAILED = "failed"


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class JobStage(StrEnum):
    QUEUED = "queued"
    VALIDATING = "validating"
    DECODING = "decoding"
    DETECTING = "detecting"
    TRACKING = "tracking"
    CLASSIFYING = "classifying"
    EVIDENCE = "evidence"
    PERSISTING = "persisting"
    COMPLETED = "completed"


class IncidentSourceKind(StrEnum):
    AI_CANDIDATE = "ai_candidate"
    MANUAL_OBSERVATION = "manual_observation"
    IMPORTED = "imported"


class IncidentType(StrEnum):
    NEAR_MISS_CANDIDATE = "near_miss_candidate"
    COLLISION_CANDIDATE = "collision_candidate"
    WRONG_WAY_CANDIDATE = "wrong_way_candidate"
    RAPID_MOTION_CHANGE_CANDIDATE = "rapid_motion_change_candidate"
    PEDESTRIAN_VEHICLE_CONFLICT_CANDIDATE = "pedestrian_vehicle_conflict_candidate"
    SIGNAL_LINE_CROSSING_CANDIDATE = "signal_line_crossing_candidate"
    MANUAL_ROAD_HAZARD = "manual_road_hazard"


class ReviewStatus(StrEnum):
    PENDING = "pending"
    CONFIRMED = "confirmed"
    REJECTED_FALSE_POSITIVE = "rejected_false_positive"
    NEEDS_MORE_INFORMATION = "needs_more_information"


class ReviewDecision(StrEnum):
    CONFIRMED = "confirmed"
    REJECTED_FALSE_POSITIVE = "rejected_false_positive"
    NEEDS_MORE_INFORMATION = "needs_more_information"


class Severity(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class EvidenceType(StrEnum):
    ANNOTATED_FRAME = "annotated_frame"
    EVENT_CLIP = "event_clip"
    SOURCE_VIDEO = "source_video"
    INCIDENT_PHOTO = "incident_photo"
    COMPLETION_PHOTO = "completion_photo"
    COMPLETION_DOCUMENT = "completion_document"
    OTHER = "other"


class EvidenceSourceType(StrEnum):
    CCTV_FRAME = "cctv_frame"
    CCTV_CLIP = "cctv_clip"
    USER_UPLOAD = "user_upload"
    DEVICE_CAPTURE = "device_capture"
    WORK_ORDER_COMPLETION = "work_order_completion"


class CaptureMethod(StrEnum):
    DEVICE_CAMERA = "device_camera"
    GALLERY_UPLOAD = "gallery_upload"
    CCTV_EXTRACT = "cctv_extract"
    MANUAL_FILE = "manual_file"


class VerificationCheckType(StrEnum):
    FILE_INTEGRITY = "file_integrity"
    LOCATION_CONSISTENCY = "location_consistency"
    METADATA_INTEGRITY = "metadata_integrity"
    DUPLICATE_DETECTION = "duplicate_detection"
    DIGITAL_PROVENANCE = "digital_provenance"
    VISUAL_LOCATION_CONSISTENCY = "visual_location_consistency"
    # Video-specific forensic checks
    VIDEO_METADATA = "video_metadata"
    VIDEO_TEMPORAL_CONSISTENCY = "video_temporal_consistency"
    VIDEO_MANIPULATION = "video_manipulation"
    VIDEO_AI_GENERATION = "video_ai_generation"
    VIDEO_AUDIO = "video_audio"
    VIDEO_DUPLICATE = "video_duplicate"
    VIDEO_SOURCE = "video_source"
    VIDEO_LOCATION_TIME = "video_location_time"


class VideoForensicsOverallStatus(StrEnum):
    VERIFIED_SOURCE = "verified_source"
    AI_INDICATORS_DETECTED = "ai_indicators_detected"
    MANIPULATION_INDICATORS_DETECTED = "manipulation_indicators_detected"
    NO_STRONG_INDICATORS = "no_strong_indicators"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    INCONCLUSIVE = "inconclusive"
    HUMAN_REVIEW_REQUIRED = "human_review_required"


class VideoForensicsCheckResult(StrEnum):
    VERIFIED = "VERIFIED"
    AI_INDICATORS_DETECTED = "AI_INDICATORS_DETECTED"
    MANIPULATION_INDICATORS_DETECTED = "MANIPULATION_INDICATORS_DETECTED"
    CONSISTENT = "CONSISTENT"
    INCONSISTENT = "INCONSISTENT"
    INCONCLUSIVE = "INCONCLUSIVE"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    NOT_AVAILABLE = "NOT_AVAILABLE"
    HUMAN_REVIEW_REQUIRED = "HUMAN_REVIEW_REQUIRED"


class VerificationCheckResult(StrEnum):
    VERIFIED = "VERIFIED"
    CONSISTENT = "CONSISTENT"
    PARTIALLY_VERIFIED = "PARTIALLY_VERIFIED"
    MISMATCH_DETECTED = "MISMATCH_DETECTED"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    NOT_AVAILABLE = "NOT_AVAILABLE"


class ProvenanceState(StrEnum):
    VALID = "VALID"
    INVALID = "INVALID"
    NOT_PRESENT = "NOT_PRESENT"
    UNREADABLE = "UNREADABLE"
    NOT_SUPPORTED = "NOT_SUPPORTED"


class VideoForensicsReviewDecision(StrEnum):
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    REQUEST_ADDITIONAL_FOOTAGE = "request_additional_footage"
    FLAG_AI_GENERATION = "flag_ai_generation"
    FLAG_MANIPULATION = "flag_manipulation"
    FLAG_LOCATION_MISMATCH = "flag_location_mismatch"
    NOTE_ADDED = "note_added"


class DuplicateMatchKind(StrEnum):
    EXACT_MATCH = "exact_match"
    POSSIBLE_SIMILAR_FOOTAGE = "possible_similar_footage"
    NO_MATCH_IDENTIFIED = "no_match_identified"
    INSUFFICIENT_COMPARISON_DATA = "insufficient_comparison_data"


class AssetType(StrEnum):
    ROAD_SEGMENT = "road_segment"
    INTERSECTION = "intersection"
    TRAFFIC_SIGNAL = "traffic_signal"
    STREET_LIGHT = "street_light"
    PEDESTRIAN_CROSSING = "pedestrian_crossing"
    ROAD_SIGN = "road_sign"
    DRAINAGE = "drainage"
    OTHER = "other"


class ConditionStatus(StrEnum):
    GOOD = "good"
    FAIR = "fair"
    POOR = "poor"
    UNKNOWN = "unknown"


class InvestigationStatus(StrEnum):
    OPEN = "open"
    UNDER_REVIEW = "under_review"
    PENDING_FIELD_VERIFICATION = "pending_field_verification"
    CLOSED = "closed"


class RecommendationStatus(StrEnum):
    DRAFT = "draft"
    APPROVED = "approved"
    REJECTED = "rejected"
    SUPERSEDED = "superseded"


class Priority(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class WorkOrderStatus(StrEnum):
    DRAFT = "draft"
    PENDING = "pending"
    ASSIGNED = "assigned"
    IN_PROGRESS = "in_progress"
    COMPLETED_PENDING_VERIFICATION = "completed_pending_verification"
    VERIFIED = "verified"
    REOPENED = "reopened"
    REJECTED = "rejected"
    CANCELLED = "cancelled"


class VerificationStatus(StrEnum):
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    NEEDS_MORE_EVIDENCE = "needs_more_evidence"


class AccidentVerificationStatus(StrEnum):
    UNVERIFIED = "unverified"
    VERIFIED = "verified"
    DISPUTED = "disputed"


class ResponsibilityStatus(StrEnum):
    MATCHED_RECORDS = "matched_records"
    AMBIGUOUS_MATCH = "ambiguous_match"
    NO_ASSET_MATCH = "no_asset_match"
    MISSING_CONTRACT_DATA = "missing_contract_data"
    REQUIRES_FIELD_VERIFICATION = "requires_field_verification"


class LocationQuality(StrEnum):
    SURVEYED = "surveyed"
    APPROXIMATE = "approximate"
    UNKNOWN = "unknown"


class LiveSessionStatus(StrEnum):
    STOPPED = "stopped"
    SIMULATED = "simulated"
    CONNECTED = "connected"
    DISCONNECTED = "disconnected"
    BLOCKED = "blocked"


WORK_ORDER_TRANSITIONS: dict[WorkOrderStatus, set[WorkOrderStatus]] = {
    WorkOrderStatus.DRAFT: {WorkOrderStatus.PENDING, WorkOrderStatus.CANCELLED},
    WorkOrderStatus.PENDING: {WorkOrderStatus.ASSIGNED, WorkOrderStatus.CANCELLED},
    WorkOrderStatus.ASSIGNED: {
        WorkOrderStatus.IN_PROGRESS,
        WorkOrderStatus.CANCELLED,
        WorkOrderStatus.REOPENED,
    },
    WorkOrderStatus.IN_PROGRESS: {
        WorkOrderStatus.COMPLETED_PENDING_VERIFICATION,
        WorkOrderStatus.CANCELLED,
    },
    WorkOrderStatus.COMPLETED_PENDING_VERIFICATION: {
        WorkOrderStatus.VERIFIED,
        WorkOrderStatus.REOPENED,
        WorkOrderStatus.REJECTED,
    },
    WorkOrderStatus.REOPENED: {WorkOrderStatus.IN_PROGRESS, WorkOrderStatus.CANCELLED},
    WorkOrderStatus.VERIFIED: set(),
    WorkOrderStatus.REJECTED: {WorkOrderStatus.REOPENED},
    WorkOrderStatus.CANCELLED: set(),
}
