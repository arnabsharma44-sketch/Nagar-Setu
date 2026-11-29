"""Infrastructure, geographic hierarchy, and camera registry models."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from geoalchemy2 import Geography, Geometry
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TenantScopedMixin, TimestampMixin, UUIDPrimaryKeyMixin
from app.models._types import enum_column
from app.models.enums import (
    AssetType,
    CameraConnectionStatus,
    CameraSourceCategory,
    CameraSourceType,
    CameraType,
    ConditionStatus,
    InventoryCoverageStatus,
    LocationLevel,
    LocationQuality,
)


class Contractor(UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    __tablename__ = "contractors"
    __table_args__ = (
        UniqueConstraint("id", "organization_id", name="uq_contractors_id_organization_id"),
        UniqueConstraint(
            "organization_id", "registration_number", name="uq_contractors_org_registration_number"
        ),
    )

    name: Mapped[str] = mapped_column(String(200), nullable=False)
    registration_number: Mapped[str] = mapped_column(String(80), nullable=False)
    contact_email: Mapped[str | None] = mapped_column(String(254))
    contact_phone: Mapped[str | None] = mapped_column(String(40))
    source_reference: Mapped[str | None] = mapped_column(String(255))
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class Asset(UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    __tablename__ = "assets"
    __table_args__ = (
        UniqueConstraint("id", "organization_id", name="uq_assets_id_organization_id"),
        UniqueConstraint("organization_id", "asset_code", name="uq_assets_org_asset_code"),
        ForeignKeyConstraint(
            ["department_id", "organization_id"],
            ["departments.id", "departments.organization_id"],
            name="fk_assets_department_tenant",
        ),
        Index("ix_assets_location_gist", "location", postgresql_using="gist"),
        CheckConstraint("latitude IS NULL OR (latitude BETWEEN -90 AND 90)", name="latitude_range"),
        CheckConstraint(
            "longitude IS NULL OR (longitude BETWEEN -180 AND 180)", name="longitude_range"
        ),
    )

    department_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True))
    asset_code: Mapped[str] = mapped_column(String(80), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    asset_type: Mapped[AssetType] = mapped_column(enum_column(AssetType), nullable=False)
    address: Mapped[str | None] = mapped_column(String(255))
    location: Mapped[object | None] = mapped_column(
        Geography(geometry_type="POINT", srid=4326, spatial_index=False)
    )
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    location_quality: Mapped[LocationQuality] = mapped_column(
        enum_column(LocationQuality), nullable=False, default=LocationQuality.UNKNOWN
    )
    condition_status: Mapped[ConditionStatus] = mapped_column(
        enum_column(ConditionStatus), nullable=False, default=ConditionStatus.UNKNOWN
    )
    source_reference: Mapped[str | None] = mapped_column(String(255))
    last_inspected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class Contract(UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    __tablename__ = "contracts"
    __table_args__ = (
        UniqueConstraint("id", "organization_id", name="uq_contracts_id_organization_id"),
        UniqueConstraint("organization_id", "contract_number", name="uq_contracts_org_contract_number"),
        ForeignKeyConstraint(
            ["contractor_id", "organization_id"],
            ["contractors.id", "contractors.organization_id"],
            name="fk_contracts_contractor_tenant",
        ),
        ForeignKeyConstraint(
            ["department_id", "organization_id"],
            ["departments.id", "departments.organization_id"],
            name="fk_contracts_department_tenant",
        ),
    )

    contractor_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    department_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    contract_number: Mapped[str] = mapped_column(String(80), nullable=False)
    contract_type: Mapped[str] = mapped_column(String(80), nullable=False)
    scope_description: Mapped[str] = mapped_column(String(2000), nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    warranty_end_date: Mapped[date | None] = mapped_column(Date)
    source_reference: Mapped[str | None] = mapped_column(String(255))
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class ContractAsset(UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    """Join table: a contract may cover many assets (and vice versa)."""

    __tablename__ = "contract_assets"
    __table_args__ = (
        UniqueConstraint("contract_id", "asset_id", name="uq_contract_assets_contract_id_asset_id"),
        ForeignKeyConstraint(
            ["contract_id", "organization_id"],
            ["contracts.id", "contracts.organization_id"],
            name="fk_contract_assets_contract_tenant",
        ),
        ForeignKeyConstraint(
            ["asset_id", "organization_id"],
            ["assets.id", "assets.organization_id"],
            name="fk_contract_assets_asset_tenant",
        ),
    )

    contract_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    asset_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    scope_notes: Mapped[str | None] = mapped_column(String(1000))


class Location(UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    """Configurable geographic hierarchy & code registry node."""

    __tablename__ = "locations"
    __table_args__ = (
        UniqueConstraint("id", "organization_id", name="uq_locations_id_organization_id"),
        UniqueConstraint("organization_id", "location_code_key", name="uq_locations_org_code_key"),
        ForeignKeyConstraint(
            ["parent_location_id", "organization_id"],
            ["locations.id", "locations.organization_id"],
            name="fk_locations_parent_tenant",
            ondelete="RESTRICT",
        ),
        Index("ix_locations_org_level", "organization_id", "location_level"),
        Index("ix_locations_org_parent", "organization_id", "parent_location_id"),
        Index("ix_locations_org_state_city", "organization_id", "state_code", "city_code"),
        Index("ix_locations_boundary_gist", "boundary_geometry", postgresql_using="gist"),
    )

    parent_location_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), index=True)
    location_level: Mapped[LocationLevel] = mapped_column(enum_column(LocationLevel), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    canonical_code: Mapped[str] = mapped_column(String(32), nullable=False)
    location_code_key: Mapped[str] = mapped_column(String(256), nullable=False)

    country_code: Mapped[str | None] = mapped_column(String(16))
    state_code: Mapped[str | None] = mapped_column(String(16))
    district_code: Mapped[str | None] = mapped_column(String(24))
    city_code: Mapped[str | None] = mapped_column(String(24))
    zone_code: Mapped[str | None] = mapped_column(String(24))
    ward_code: Mapped[str | None] = mapped_column(String(24))
    locality_code: Mapped[str | None] = mapped_column(String(24))

    municipal_corporation: Mapped[str | None] = mapped_column(String(200))
    full_path: Mapped[str | None] = mapped_column(String(600))

    boundary_geometry: Mapped[object | None] = mapped_column(
        Geometry(geometry_type="GEOMETRY", srid=4326, spatial_index=False)
    )
    centroid_latitude: Mapped[float | None] = mapped_column(Float)
    centroid_longitude: Mapped[float | None] = mapped_column(Float)

    official_source: Mapped[str | None] = mapped_column(String(255))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    coverage_status: Mapped[InventoryCoverageStatus] = mapped_column(
        enum_column(InventoryCoverageStatus),
        nullable=False,
        default=InventoryCoverageStatus.UNKNOWN,
    )
    inventory_last_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class Camera(UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    __tablename__ = "cameras"
    __table_args__ = (
        UniqueConstraint("id", "organization_id", name="uq_cameras_id_organization_id"),
        UniqueConstraint("organization_id", "camera_code", name="uq_cameras_org_camera_code"),
        ForeignKeyConstraint(
            ["current_location_id", "organization_id"],
            ["locations.id", "locations.organization_id"],
            name="fk_cameras_current_location_tenant",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["responsible_department_id", "organization_id"],
            ["departments.id", "departments.organization_id"],
            name="fk_cameras_department_tenant",
            ondelete="RESTRICT",
        ),
        Index("ix_cameras_location_gist", "location", postgresql_using="gist"),
        Index("ix_cameras_org_status", "organization_id", "connection_status"),
        Index("ix_cameras_current_location_id", "current_location_id"),
        CheckConstraint("latitude IS NULL OR (latitude BETWEEN -90 AND 90)", name="latitude_range"),
        CheckConstraint(
            "longitude IS NULL OR (longitude BETWEEN -180 AND 180)", name="longitude_range"
        ),
    )

    camera_code: Mapped[str] = mapped_column(String(80), nullable=False)
    roadguard_serial: Mapped[str | None] = mapped_column(String(64), index=True)
    manufacturer_serial: Mapped[str | None] = mapped_column(String(120), index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    manufacturer: Mapped[str | None] = mapped_column(String(120))
    model: Mapped[str | None] = mapped_column(String(120))
    camera_type: Mapped[CameraType] = mapped_column(
        enum_column(CameraType), nullable=False, default=CameraType.OTHER
    )
    source_category: Mapped[CameraSourceCategory] = mapped_column(
        enum_column(CameraSourceCategory),
        nullable=False,
        default=CameraSourceCategory.MUNICIPAL_GOVERNMENT_CCTV,
    )
    ownership: Mapped[str | None] = mapped_column(String(200))

    current_location_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True))
    street_address: Mapped[str | None] = mapped_column(String(400))
    location: Mapped[object | None] = mapped_column(
        Geography(geometry_type="POINT", srid=4326, spatial_index=False)
    )
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    gps_accuracy_meters: Mapped[float | None] = mapped_column(Float)
    location_quality: Mapped[LocationQuality] = mapped_column(
        enum_column(LocationQuality), nullable=False, default=LocationQuality.UNKNOWN
    )

    source_type: Mapped[CameraSourceType] = mapped_column(
        enum_column(CameraSourceType), nullable=False
    )
    # Reference into the server-side secret store OR AES-GCM encrypted blob.
    # Raw stream URLs and credentials are NEVER returned by the API.
    secret_reference: Mapped[str | None] = mapped_column(String(255))
    encrypted_stream_config: Mapped[str | None] = mapped_column(Text)
    ownership_authorized: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    responsible_department_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True))

    connection_status: Mapped[CameraConnectionStatus] = mapped_column(
        enum_column(CameraConnectionStatus),
        nullable=False,
        default=CameraConnectionStatus.CONFIGURATION_PENDING,
    )
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    description: Mapped[str | None] = mapped_column(String(1000))
    notes: Mapped[str | None] = mapped_column(String(2000))
    frame_count: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)

    registered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    installed_at: Mapped[date | None] = mapped_column(Date)
    commissioned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    retired_by: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True))
    retirement_reason: Mapped[str | None] = mapped_column(String(500))


class CameraSequenceRegistry(UUIDPrimaryKeyMixin, TenantScopedMixin, Base):
    """Per-area monotonic counter ensuring RoadGuard serial numbers are never reused."""

    __tablename__ = "camera_sequence_registry"
    __table_args__ = (
        UniqueConstraint("area_id", name="uq_camera_sequence_registry_area_id"),
        UniqueConstraint("organization_id", "serial_prefix", name="uq_camera_seq_org_prefix"),
        ForeignKeyConstraint(
            ["area_id", "organization_id"],
            ["locations.id", "locations.organization_id"],
            name="fk_camera_sequence_registry_area_tenant",
            ondelete="RESTRICT",
        ),
    )

    area_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    serial_prefix: Mapped[str] = mapped_column(String(64), nullable=False)
    last_sequence: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )


class CameraLocationHistory(UUIDPrimaryKeyMixin, TenantScopedMixin, Base):
    """Historical record of camera location assignments across relocations."""

    __tablename__ = "camera_location_history"
    __table_args__ = (
        ForeignKeyConstraint(
            ["camera_id", "organization_id"],
            ["cameras.id", "cameras.organization_id"],
            name="fk_cam_loc_hist_camera_tenant",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["previous_location_id", "organization_id"],
            ["locations.id", "locations.organization_id"],
            name="fk_cam_loc_hist_prev_loc_tenant",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["new_location_id", "organization_id"],
            ["locations.id", "locations.organization_id"],
            name="fk_cam_loc_hist_new_loc_tenant",
            ondelete="RESTRICT",
        ),
        Index("ix_cam_loc_hist_camera_effective", "camera_id", text("effective_from DESC")),
    )

    camera_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    previous_location_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True))
    new_location_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True))
    previous_latitude: Mapped[float | None] = mapped_column(Float)
    previous_longitude: Mapped[float | None] = mapped_column(Float)
    new_latitude: Mapped[float | None] = mapped_column(Float)
    new_longitude: Mapped[float | None] = mapped_column(Float)
    effective_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    effective_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    changed_by: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True))
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )


class CameraConnectionLog(UUIDPrimaryKeyMixin, TenantScopedMixin, Base):
    """Audit and diagnostic log of genuine camera connection tests and heartbeats."""

    __tablename__ = "camera_connection_logs"
    __table_args__ = (
        ForeignKeyConstraint(
            ["camera_id", "organization_id"],
            ["cameras.id", "cameras.organization_id"],
            name="fk_camera_connection_logs_camera_tenant",
            ondelete="CASCADE",
        ),
        Index("ix_camera_conn_logs_camera_tested", "camera_id", text("tested_at DESC")),
        Index("ix_camera_conn_logs_org_status", "organization_id", "test_status", text("tested_at DESC")),
    )

    camera_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    test_status: Mapped[CameraConnectionStatus] = mapped_column(
        enum_column(CameraConnectionStatus), nullable=False
    )
    protocol: Mapped[str | None] = mapped_column(String(40))
    tested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_frame_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    latency_ms: Mapped[float | None] = mapped_column(Float)
    error_code: Mapped[str | None] = mapped_column(String(80))
    detail: Mapped[str | None] = mapped_column(String(1000))
    tested_by: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True))


class CameraInventoryImport(UUIDPrimaryKeyMixin, TenantScopedMixin, Base):
    """Batch record of bulk municipal CSV camera inventory imports."""

    __tablename__ = "camera_inventory_imports"
    __table_args__ = (
        ForeignKeyConstraint(
            ["imported_by", "organization_id"],
            ["users.id", "users.organization_id"],
            name="fk_camera_imports_user_tenant",
            ondelete="RESTRICT",
        ),
        Index("ix_camera_imports_org_imported_at", "organization_id", text("imported_at DESC")),
    )

    source: Mapped[str] = mapped_column(String(200), nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    imported_by: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    imported_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )
    total_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    successful_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(40), nullable=False, default="completed")
    summary: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    failed_rows_report: Mapped[list] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
