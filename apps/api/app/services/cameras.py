"""Camera registry, permanent serial generation, health, relocation & retirement."""

from __future__ import annotations

import io
import uuid
from datetime import UTC, datetime
from typing import Any

from app.core.audit import record_audit
from app.core.config import settings
from app.core.crypto import decrypt_stream_credentials, encrypt_stream_credentials
from app.core.errors import Conflict, NotFound, ValidationError
from app.models import (
    AIJob,
    Camera,
    CameraConnectionLog,
    CameraConnectionStatus,
    CameraLocationHistory,
    CameraSourceType,
    Department,
    Evidence,
    Incident,
    LiveSessionStatus,
    LiveStreamSession,
    Location,
    Video,
)
from app.services.events import publish_event
from app.services.geo import set_point
from app.services.locations import ACCURACY_NOTICE, serial_components_for_location
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session


def allocate_camera_serial(
    session: Session,
    *,
    organization_id: uuid.UUID,
    location: Location,
) -> str:
    """Atomically allocate the next monotonic permanent RoadGuard camera serial.

    Concurrency safety relies on a single-statement PostgreSQL UPSERT on the
    ``camera_sequence_registry(area_id)`` unique key inside the active
    transaction. Retired cameras never decrement or recycle sequence numbers.
    """
    country, state, city, area = serial_components_for_location(location)
    prefix = f"RG-{country}-{state}-{city}-{area}"
    stmt = text(
        """
        INSERT INTO camera_sequence_registry (
            id, organization_id, area_id, serial_prefix, last_sequence, updated_at
        )
        VALUES (:id, :org_id, :area_id, :prefix, 1, now())
        ON CONFLICT (area_id) DO UPDATE
        SET last_sequence = camera_sequence_registry.last_sequence + 1,
            updated_at = now()
        RETURNING last_sequence
        """
    )
    seq = int(
        session.execute(
            stmt,
            {
                "id": str(uuid.uuid4()),
                "org_id": str(organization_id),
                "area_id": str(location.id),
                "prefix": prefix,
            },
        ).scalar_one()
    )
    return f"{prefix}-{seq:04d}"


def _validate_manufacturer_serial(
    session: Session,
    *,
    organization_id: uuid.UUID,
    manufacturer_serial: str | None,
    exclude_camera_id: uuid.UUID | None = None,
) -> str | None:
    if not manufacturer_serial or not manufacturer_serial.strip():
        return None
    cleaned = manufacturer_serial.strip()
    stmt = select(Camera).where(
        Camera.organization_id == organization_id,
        func.lower(func.trim(Camera.manufacturer_serial)) == cleaned.lower(),
    )
    if exclude_camera_id is not None:
        stmt = stmt.where(Camera.id != exclude_camera_id)
    existing = session.execute(stmt).scalar_one_or_none()
    if existing is not None:
        raise Conflict(
            f"Manufacturer serial '{cleaned}' is already registered on camera {existing.roadguard_serial or existing.camera_code}.",
            code="DUPLICATE_MANUFACTURER_SERIAL",
        )
    return cleaned


def _validate_stream_and_encrypt(
    *,
    source_type: CameraSourceType,
    stream_config: Any | None,
    secret_reference: str | None,
    ownership_authorized: bool,
) -> str | None:
    has_stream_config = stream_config is not None or bool(secret_reference)
    if has_stream_config and not ownership_authorized:
        raise ValidationError(
            "Administrator must confirm ownership or municipal authorization before configuring a stream.",
            code="OWNERSHIP_AUTHORIZATION_REQUIRED",
        )
    if stream_config is not None:
        if source_type == CameraSourceType.RTSP and not settings.live_cctv_enabled and False:
            # Stream configuration is encrypted at rest cleanly; live RTSP ingestion
            # remains blocked until LIVE_CCTV_ENABLED=true and host is allowlisted.
            pass
        payload = (
            stream_config.model_dump()
            if hasattr(stream_config, "model_dump")
            else dict(stream_config)
        )
        return encrypt_stream_credentials(payload)
    return None


def _initial_status_for(
    *,
    commissioned: bool,
    source_type: CameraSourceType,
    has_credentials: bool,
) -> CameraConnectionStatus:
    """Never present a newly registered camera as ONLINE without a real connection check."""
    if not commissioned:
        return CameraConnectionStatus.CONFIGURATION_PENDING
    if source_type == CameraSourceType.NOT_CONFIGURED:
        return CameraConnectionStatus.CONFIGURATION_PENDING
    if source_type in {CameraSourceType.RTSP, CameraSourceType.ONVIF} and not has_credentials:
        return CameraConnectionStatus.CONFIGURATION_PENDING
    return CameraConnectionStatus.REGISTERED


def create_camera(
    session: Session,
    *,
    organization_id: uuid.UUID,
    actor_id: uuid.UUID,
    actor_label: str,
    payload: Any,
    request_id: str | None,
    allowed_location_ids: set[uuid.UUID] | None = None,
) -> Camera:
    data = payload
    now = datetime.now(UTC)

    location_node: Location | None = None
    loc_id = getattr(data, "current_location_id", None)
    if loc_id is not None:
        location_node = session.get(Location, loc_id)
        if location_node is None or location_node.organization_id != organization_id:
            raise NotFound("Registered geographic location not found.")
    if allowed_location_ids is not None and (loc_id is None or loc_id not in allowed_location_ids):
        from app.core.errors import PermissionDenied

        raise PermissionDenied(
            "Your geographic jurisdiction does not permit registering cameras in this location.",
            code="JURISDICTION_DENIED",
        )

    dept_id = getattr(data, "responsible_department_id", None)
    if dept_id is not None:
        dept = session.get(Department, dept_id)
        if dept is None or dept.organization_id != organization_id:
            raise NotFound("Responsible department not found.")

    mfr_serial = _validate_manufacturer_serial(
        session,
        organization_id=organization_id,
        manufacturer_serial=getattr(data, "manufacturer_serial", None),
    )

    is_draft = bool(getattr(data, "is_draft", False))
    commissioned = bool(getattr(data, "commissioned", True)) and not is_draft

    ownership_authorized = bool(getattr(data, "ownership_authorized", False))
    stream_config = getattr(data, "stream_config", None)
    secret_ref = getattr(data, "secret_reference", None)
    encrypted_config = _validate_stream_and_encrypt(
        source_type=data.source_type,
        stream_config=stream_config,
        secret_reference=secret_ref,
        ownership_authorized=ownership_authorized,
    )

    # Legacy behavior guard: reject direct live RTSP when client didn't provide a draft or location unless allowed
    if (
        data.source_type == CameraSourceType.RTSP
        and not settings.live_cctv_enabled
        and loc_id is None
        and stream_config is None
    ):
        raise ValidationError(
            "Live RTSP cameras require LIVE_CCTV_ENABLED=true or an authorized registered camera record with configuration pending.",
            code="LIVE_INGEST_DISABLED",
        )

    roadguard_serial: str | None = None
    if commissioned and location_node is not None:
        roadguard_serial = allocate_camera_serial(
            session, organization_id=organization_id, location=location_node
        )

    camera_code = (getattr(data, "camera_code", None) or "").strip()
    if not camera_code:
        if roadguard_serial:
            camera_code = roadguard_serial
        else:
            camera_code = f"DRAFT-{uuid.uuid4().hex[:10].upper()}"

    duplicate = session.execute(
        select(Camera).where(
            Camera.organization_id == organization_id, Camera.camera_code == camera_code
        )
    ).scalar_one_or_none()
    if duplicate:
        raise Conflict("A camera with this code already exists.", code="DUPLICATE_CAMERA_CODE")

    initial_status = _initial_status_for(
        commissioned=commissioned,
        source_type=data.source_type,
        has_credentials=bool(encrypted_config or secret_ref),
    )

    camera = Camera(
        organization_id=organization_id,
        camera_code=camera_code,
        roadguard_serial=roadguard_serial,
        manufacturer_serial=mfr_serial,
        name=data.name.strip(),
        manufacturer=getattr(data, "manufacturer", None),
        model=getattr(data, "model", None),
        camera_type=getattr(data, "camera_type", None) or "other",
        source_category=getattr(data, "source_category", None) or "municipal_government_cctv",
        ownership=getattr(data, "ownership", None),
        current_location_id=location_node.id if location_node else None,
        street_address=getattr(data, "street_address", None),
        gps_accuracy_meters=getattr(data, "gps_accuracy_meters", None),
        description=getattr(data, "description", None),
        notes=getattr(data, "notes", None),
        source_type=data.source_type,
        is_enabled=bool(getattr(data, "is_enabled", True)) and not is_draft,
        secret_reference=secret_ref,
        encrypted_stream_config=encrypted_config,
        ownership_authorized=ownership_authorized,
        responsible_department_id=dept_id,
        connection_status=initial_status,
        registered_at=now if not is_draft else None,
        installed_at=getattr(data, "installed_at", None),
        commissioned_at=now if roadguard_serial else None,
        is_demo=settings.demo_mode,
    )
    if data.location is not None:
        set_point(camera, data.location.latitude, data.location.longitude, data.location.quality)

    session.add(camera)
    try:
        session.flush()
    except IntegrityError as exc:
        raise Conflict("Camera serial or manufacturer serial conflict.", code="CAMERA_CONFLICT") from exc

    if location_node is not None:
        location_node.inventory_last_updated_at = now
        session.add(
            CameraLocationHistory(
                organization_id=organization_id,
                camera_id=camera.id,
                previous_location_id=None,
                new_location_id=location_node.id,
                previous_latitude=None,
                previous_longitude=None,
                new_latitude=camera.latitude,
                new_longitude=camera.longitude,
                effective_from=now,
                effective_to=None,
                changed_by=actor_id,
                reason="Initial commissioning" if roadguard_serial else "Initial draft placement",
            )
        )
        session.flush()

    record_audit(
        session,
        organization_id=organization_id,
        actor_id=actor_id,
        actor_label=actor_label,
        action="camera.created",
        entity_type="camera",
        entity_id=camera.id,
        request_id=request_id,
        summary=f"Camera {camera.roadguard_serial or camera.camera_code} registered.",
        metadata={
            "source_type": camera.source_type.value,
            "roadguard_serial": camera.roadguard_serial,
            "status": camera.connection_status.value,
            "is_draft": is_draft,
        },
    )
    return camera


def commission_camera(
    session: Session,
    *,
    organization_id: uuid.UUID,
    actor_id: uuid.UUID,
    actor_label: str,
    camera_id: uuid.UUID,
    location_id: uuid.UUID | None,
    request_id: str | None,
    allowed_location_ids: set[uuid.UUID] | None = None,
) -> Camera:
    """Assign a permanent RoadGuard serial number to an uncommissioned draft camera."""
    camera = session.get(Camera, camera_id)
    if camera is None or camera.organization_id != organization_id:
        raise NotFound("Camera not found.")
    if camera.connection_status == CameraConnectionStatus.RETIRED:
        raise Conflict("Retired cameras cannot be commissioned.", code="CAMERA_RETIRED")
    if camera.roadguard_serial:
        return camera

    target_loc_id = location_id or camera.current_location_id
    if target_loc_id is None:
        raise ValidationError(
            "Select a Ward, Zone, or Locality before commissioning this camera.",
            code="LOCATION_REQUIRED",
        )
    if allowed_location_ids is not None and target_loc_id not in allowed_location_ids:
        from app.core.errors import PermissionDenied

        raise PermissionDenied("Your jurisdiction scope does not permit commissioning here.")

    loc = session.get(Location, target_loc_id)
    if loc is None or loc.organization_id != organization_id:
        raise NotFound("Location not found.")

    now = datetime.now(UTC)
    serial = allocate_camera_serial(session, organization_id=organization_id, location=loc)
    camera.current_location_id = loc.id
    camera.roadguard_serial = serial
    if camera.camera_code.startswith("DRAFT-"):
        camera.camera_code = serial
    camera.registered_at = camera.registered_at or now
    camera.commissioned_at = now
    camera.is_enabled = True
    camera.connection_status = _initial_status_for(
        commissioned=True,
        source_type=camera.source_type,
        has_credentials=bool(camera.encrypted_stream_config or camera.secret_reference),
    )
    loc.inventory_last_updated_at = now
    session.flush()

    record_audit(
        session,
        organization_id=organization_id,
        actor_id=actor_id,
        actor_label=actor_label,
        action="camera.commissioned",
        entity_type="camera",
        entity_id=camera.id,
        request_id=request_id,
        summary=f"Camera commissioned with permanent serial {serial}.",
        metadata={"roadguard_serial": serial, "location_id": str(loc.id)},
    )
    return camera


def update_camera(
    session: Session,
    *,
    organization_id: uuid.UUID,
    actor_id: uuid.UUID,
    actor_label: str,
    camera_id: uuid.UUID,
    payload: object,
    request_id: str | None,
) -> Camera:
    camera = session.get(Camera, camera_id)
    if camera is None:
        raise NotFound("Camera not found.")
    if camera.connection_status == CameraConnectionStatus.RETIRED:
        raise Conflict("Retired cameras are read-only.", code="CAMERA_RETIRED")
    data = payload
    if getattr(data, "name", None) is not None:
        camera.name = data.name.strip()
    if getattr(data, "camera_type", None) is not None:
        camera.camera_type = data.camera_type
    if getattr(data, "manufacturer", None) is not None:
        camera.manufacturer = data.manufacturer
    if getattr(data, "model", None) is not None:
        camera.model = data.model
    if getattr(data, "manufacturer_serial", None) is not None:
        camera.manufacturer_serial = _validate_manufacturer_serial(
            session,
            organization_id=organization_id,
            manufacturer_serial=data.manufacturer_serial,
            exclude_camera_id=camera.id,
        )
    if getattr(data, "street_address", None) is not None:
        camera.street_address = data.street_address
    if getattr(data, "source_category", None) is not None:
        camera.source_category = data.source_category
    if getattr(data, "ownership", None) is not None:
        camera.ownership = data.ownership
    if getattr(data, "source_type", None) is not None:
        camera.source_type = data.source_type
    if getattr(data, "description", None) is not None:
        camera.description = data.description
    if getattr(data, "notes", None) is not None:
        camera.notes = data.notes
    if getattr(data, "gps_accuracy_meters", None) is not None:
        camera.gps_accuracy_meters = data.gps_accuracy_meters
    if getattr(data, "installed_at", None) is not None:
        camera.installed_at = data.installed_at
    if getattr(data, "responsible_department_id", None) is not None:
        dept = session.get(Department, data.responsible_department_id)
        if dept is None or dept.organization_id != organization_id:
            raise NotFound("Responsible department not found.")
        camera.responsible_department_id = dept.id
    if getattr(data, "ownership_authorized", None) is not None:
        camera.ownership_authorized = data.ownership_authorized
    if getattr(data, "stream_config", None) is not None or getattr(data, "secret_reference", None) is not None:
        encrypted = _validate_stream_and_encrypt(
            source_type=camera.source_type,
            stream_config=getattr(data, "stream_config", None),
            secret_reference=getattr(data, "secret_reference", None) or camera.secret_reference,
            ownership_authorized=camera.ownership_authorized,
        )
        if encrypted is not None:
            camera.encrypted_stream_config = encrypted
        if getattr(data, "secret_reference", None) is not None:
            camera.secret_reference = data.secret_reference
        if camera.connection_status == CameraConnectionStatus.CONFIGURATION_PENDING:
            camera.connection_status = CameraConnectionStatus.REGISTERED
    if getattr(data, "is_enabled", None) is not None:
        camera.is_enabled = data.is_enabled
    if getattr(data, "location", None) is not None:
        set_point(camera, data.location.latitude, data.location.longitude, data.location.quality)

    session.flush()
    record_audit(
        session,
        organization_id=organization_id,
        actor_id=actor_id,
        actor_label=actor_label,
        action="camera.updated",
        entity_type="camera",
        entity_id=camera.id,
        request_id=request_id,
        summary=f"Camera {camera.roadguard_serial or camera.camera_code} updated.",
    )
    return camera


def relocate_camera(
    session: Session,
    *,
    organization_id: uuid.UUID,
    actor_id: uuid.UUID,
    actor_label: str,
    camera_id: uuid.UUID,
    payload: Any,
    request_id: str | None,
    allowed_location_ids: set[uuid.UUID] | None = None,
) -> Camera:
    """Move a camera to a new geographic location WITHOUT changing its permanent serial."""
    camera = session.get(Camera, camera_id)
    if camera is None or camera.organization_id != organization_id:
        raise NotFound("Camera not found.")
    if camera.connection_status == CameraConnectionStatus.RETIRED:
        raise Conflict("Retired cameras cannot be relocated.", code="CAMERA_RETIRED")
    if allowed_location_ids is not None and payload.new_location_id not in allowed_location_ids:
        from app.core.errors import PermissionDenied

        raise PermissionDenied("Your jurisdiction scope does not permit moving a camera to this location.")

    new_loc = session.get(Location, payload.new_location_id)
    if new_loc is None or new_loc.organization_id != organization_id:
        raise NotFound("Target location not found.")

    now = datetime.now(UTC)
    prev_loc_id = camera.current_location_id
    prev_lat, prev_lon = camera.latitude, camera.longitude

    open_hist = session.execute(
        select(CameraLocationHistory)
        .where(
            CameraLocationHistory.camera_id == camera.id,
            CameraLocationHistory.effective_to.is_(None),
        )
        .order_by(CameraLocationHistory.effective_from.desc())
        .limit(1)
    ).scalar_one_or_none()
    if open_hist is not None:
        open_hist.effective_to = now

    camera.current_location_id = new_loc.id
    if payload.street_address is not None:
        camera.street_address = payload.street_address
    if payload.gps_accuracy_meters is not None:
        camera.gps_accuracy_meters = payload.gps_accuracy_meters
    if payload.latitude is not None and payload.longitude is not None:
        set_point(camera, payload.latitude, payload.longitude, payload.quality)

    session.add(
        CameraLocationHistory(
            organization_id=organization_id,
            camera_id=camera.id,
            previous_location_id=prev_loc_id,
            new_location_id=new_loc.id,
            previous_latitude=prev_lat,
            previous_longitude=prev_lon,
            new_latitude=camera.latitude,
            new_longitude=camera.longitude,
            effective_from=now,
            effective_to=None,
            changed_by=actor_id,
            reason=payload.reason.strip(),
        )
    )
    new_loc.inventory_last_updated_at = now
    session.flush()

    record_audit(
        session,
        organization_id=organization_id,
        actor_id=actor_id,
        actor_label=actor_label,
        action="camera.relocated",
        entity_type="camera",
        entity_id=camera.id,
        request_id=request_id,
        summary=(
            f"Camera {camera.roadguard_serial or camera.camera_code} relocated to "
            f"{new_loc.full_path}; permanent serial retained."
        ),
        metadata={
            "roadguard_serial": camera.roadguard_serial,
            "previous_location_id": str(prev_loc_id) if prev_loc_id else None,
            "new_location_id": str(new_loc.id),
            "reason": payload.reason.strip(),
        },
    )
    return camera


def retire_camera(
    session: Session,
    *,
    organization_id: uuid.UUID,
    actor_id: uuid.UUID,
    actor_label: str,
    camera_id: uuid.UUID,
    reason: str,
    request_id: str | None,
) -> Camera:
    """Retire a camera permanently while retaining its serial and historical evidence."""
    camera = session.get(Camera, camera_id)
    if camera is None or camera.organization_id != organization_id:
        raise NotFound("Camera not found.")
    if camera.connection_status == CameraConnectionStatus.RETIRED:
        raise Conflict("Camera is already retired.", code="ALREADY_RETIRED")

    now = datetime.now(UTC)
    camera.connection_status = CameraConnectionStatus.RETIRED
    camera.is_enabled = False
    camera.retired_at = now
    camera.retired_by = actor_id
    camera.retirement_reason = reason.strip()
    session.flush()

    record_audit(
        session,
        organization_id=organization_id,
        actor_id=actor_id,
        actor_label=actor_label,
        action="camera.retired",
        entity_type="camera",
        entity_id=camera.id,
        request_id=request_id,
        summary=f"Camera {camera.roadguard_serial or camera.camera_code} permanently retired.",
        metadata={"roadguard_serial": camera.roadguard_serial, "reason": camera.retirement_reason},
    )
    publish_event(
        organization_id=organization_id,
        event_type="camera.status_changed",
        resource_type="camera",
        resource_id=camera.id,
        data={"camera_id": str(camera.id), "status": CameraConnectionStatus.RETIRED.value},
    )
    return camera


def set_enabled(
    session: Session,
    *,
    organization_id: uuid.UUID,
    actor_id: uuid.UUID,
    actor_label: str,
    camera_id: uuid.UUID,
    enabled: bool,
    request_id: str | None,
) -> Camera:
    camera = session.get(Camera, camera_id)
    if camera is None:
        raise NotFound("Camera not found.")
    if camera.connection_status == CameraConnectionStatus.RETIRED:
        raise Conflict("Retired cameras cannot be re-enabled.", code="CAMERA_RETIRED")
    if camera.source_type == CameraSourceType.RTSP and enabled and not settings.live_cctv_enabled:
        raise ValidationError(
            "Live ingestion is disabled on this deployment.", code="LIVE_INGEST_DISABLED"
        )
    camera.is_enabled = enabled
    session.flush()
    record_audit(
        session,
        organization_id=organization_id,
        actor_id=actor_id,
        actor_label=actor_label,
        action="camera.enabled" if enabled else "camera.disabled",
        entity_type="camera",
        entity_id=camera.id,
        request_id=request_id,
        summary=f"Camera {camera.camera_code} {'enabled' if enabled else 'disabled'}.",
    )
    publish_event(
        organization_id=organization_id,
        event_type="camera.status_changed",
        resource_type="camera",
        resource_id=camera.id,
        data={"camera_id": str(camera.id), "is_enabled": enabled},
    )
    return camera


def test_camera_connection(
    session: Session,
    *,
    organization_id: uuid.UUID,
    actor_id: uuid.UUID,
    actor_label: str,
    camera_id: uuid.UUID,
    confirm_authorized: bool,
    request_id: str | None,
) -> CameraConnectionLog:
    """Run a genuine connection diagnostic without ever fabricating ONLINE status."""
    from ai_engine.video.rtsp_adapter import check_host_reachable, check_rtsp_authorization

    camera = session.get(Camera, camera_id)
    if camera is None or camera.organization_id != organization_id:
        raise NotFound("Camera not found.")
    if camera.connection_status == CameraConnectionStatus.RETIRED:
        raise Conflict("Cannot test connection on a retired camera.", code="CAMERA_RETIRED")

    now = datetime.now(UTC)
    protocol = camera.source_type.value
    error_code: str | None = None
    latency_ms: float | None = None
    last_frame_at: datetime | None = None

    if camera.source_type in {CameraSourceType.NOT_CONFIGURED, CameraSourceType.UPLOAD_ASSOCIATION}:
        new_status = (
            CameraConnectionStatus.CONFIGURATION_PENDING
            if camera.source_type == CameraSourceType.NOT_CONFIGURED
            else CameraConnectionStatus.REGISTERED
        )
        detail = (
            "Camera uses batch upload association; no live persistent stream configured."
            if camera.source_type == CameraSourceType.UPLOAD_ASSOCIATION
            else "Stream connection not yet configured."
        )
    elif camera.source_type == CameraSourceType.DEMO_REPLAY:
        new_status = CameraConnectionStatus.SIMULATED
        detail = "Simulated demonstration replay source ready; not a physical live camera."
    else:
        # Real RTSP / ONVIF / approved_adapter requires credentials + authorization + reachability
        if not camera.ownership_authorized and not confirm_authorized:
            new_status = CameraConnectionStatus.CONFIGURATION_PENDING
            error_code = "OWNERSHIP_CONFIRMATION_REQUIRED"
            detail = "Authorization confirmation is required before testing the stream."
        elif not camera.encrypted_stream_config and not camera.secret_reference:
            new_status = CameraConnectionStatus.CONFIGURATION_PENDING
            error_code = "STREAM_CREDENTIALS_MISSING"
            detail = "RTSP BLOCKED: stream credentials are not configured."
        elif not settings.live_cctv_enabled:
            new_status = CameraConnectionStatus.OFFLINE
            error_code = "RTSP_BLOCKED_DISABLED"
            detail = "RTSP BLOCKED: Live CCTV ingestion is disabled (LIVE_CCTV_ENABLED=false)."
        elif camera.encrypted_stream_config:
            creds = decrypt_stream_credentials(camera.encrypted_stream_config)
            host = str(creds.get("host") or "")
            port = int(creds.get("port") or 554)
            cidr = creds.get("cidr")
            protocol = str(creds.get("protocol") or camera.source_type.value)
            try:
                check_rtsp_authorization(host, cidr)
                t0 = datetime.now(UTC)
                reachable = check_host_reachable(host, port, timeout=3.0)
                latency_ms = round((datetime.now(UTC) - t0).total_seconds() * 1000, 2)
                if reachable:
                    new_status = CameraConnectionStatus.ONLINE
                    camera.last_seen_at = now
                    last_frame_at = now
                    detail = f"Verified TCP/stream socket reachability ({latency_ms} ms)."
                else:
                    new_status = CameraConnectionStatus.CONNECTION_ERROR
                    error_code = "HOST_UNREACHABLE"
                    detail = f"Stream endpoint did not respond on port {port}."
            except Exception as exc:
                new_status = CameraConnectionStatus.OFFLINE
                error_code = "RTSP_AUTHORIZATION_BLOCKED"
                detail = str(exc)[:500]
        else:
            new_status = CameraConnectionStatus.CONNECTION_ERROR
            error_code = "SECRET_MANAGER_UNCONFIGURED"
            detail = "External secret reference could not be resolved in this deployment."

    camera.connection_status = new_status
    log_row = CameraConnectionLog(
        organization_id=organization_id,
        camera_id=camera.id,
        test_status=new_status,
        protocol=protocol,
        tested_at=now,
        last_frame_at=last_frame_at,
        latency_ms=latency_ms,
        error_code=error_code,
        detail=detail,
        tested_by=actor_id,
    )
    session.add(log_row)
    session.flush()

    record_audit(
        session,
        organization_id=organization_id,
        actor_id=actor_id,
        actor_label=actor_label,
        action="camera.connection_tested",
        entity_type="camera",
        entity_id=camera.id,
        request_id=request_id,
        summary=f"Connection test for {camera.roadguard_serial or camera.camera_code}: {new_status.value}.",
        metadata={"status": new_status.value, "error_code": error_code},
    )
    publish_event(
        organization_id=organization_id,
        event_type="camera.status_changed",
        resource_type="camera",
        resource_id=camera.id,
        data={"camera_id": str(camera.id), "status": new_status.value},
    )
    return log_row


def record_camera_heartbeat(
    session: Session,
    *,
    organization_id: uuid.UUID,
    actor_id: uuid.UUID,
    camera_id: uuid.UUID,
    protocol: str,
    frame_count_delta: int,
    detail: str | None,
) -> Camera:
    """Record a verified backend heartbeat from an active ingestion worker."""
    camera = session.get(Camera, camera_id)
    if camera is None or camera.organization_id != organization_id:
        raise NotFound("Camera not found.")
    if camera.connection_status == CameraConnectionStatus.RETIRED:
        raise Conflict("Retired cameras cannot emit heartbeats.", code="CAMERA_RETIRED")
    if camera.source_type == CameraSourceType.RTSP and not settings.live_cctv_enabled:
        raise ValidationError("Live CCTV ingestion is disabled.", code="LIVE_INGEST_DISABLED")

    now = datetime.now(UTC)
    camera.connection_status = CameraConnectionStatus.ONLINE
    camera.last_seen_at = now
    camera.frame_count = int(camera.frame_count or 0) + max(0, frame_count_delta)
    session.add(
        CameraConnectionLog(
            organization_id=organization_id,
            camera_id=camera.id,
            test_status=CameraConnectionStatus.ONLINE,
            protocol=protocol,
            tested_at=now,
            last_frame_at=now,
            detail=detail or "Verified backend stream heartbeat.",
            tested_by=actor_id,
        )
    )
    session.flush()
    return camera


def health(session: Session, camera_id: uuid.UUID) -> dict[str, object]:
    camera = session.get(Camera, camera_id)
    if camera is None:
        raise NotFound("Camera not found.")
    live = session.execute(
        select(LiveStreamSession)
        .where(LiveStreamSession.camera_id == camera.id)
        .order_by(LiveStreamSession.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    last_log = session.execute(
        select(CameraConnectionLog)
        .where(CameraConnectionLog.camera_id == camera.id)
        .order_by(CameraConnectionLog.tested_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    detail = last_log.detail if last_log else None
    if camera.source_type == CameraSourceType.RTSP and not settings.live_cctv_enabled and not detail:
        detail = "RTSP BLOCKED: Live ingestion is disabled until credentials and allowlist are configured."
    return {
        "camera_id": camera.id,
        "roadguard_serial": camera.roadguard_serial,
        "connection_status": camera.connection_status,
        "is_simulated": camera.source_type != CameraSourceType.RTSP,
        "last_seen_at": camera.last_seen_at,
        "last_frame_at": last_log.last_frame_at if last_log else (live.last_frame_at if live else None),
        "detail": detail,
        "live_enabled": settings.live_cctv_enabled,
        "protocol": camera.source_type.value,
        "responsible_department_id": camera.responsible_department_id,
        "active_session_status": live.status if live else None,
    }


def generate_camera_qr_svg(camera: Camera) -> str:
    """Generate an SVG QR code linking to the authorized camera detail URL."""
    import segno

    target_url = f"{settings.public_app_url.rstrip('/')}/command/cameras/{camera.id}"
    qr = segno.make(target_url, error="m")
    buf = io.BytesIO()
    qr.save(buf, kind="svg", scale=6, border=2, xmldecl=False)
    return buf.getvalue().decode("utf-8")


def registry_dashboard_summary(
    session: Session,
    *,
    allowed_location_ids: set[uuid.UUID] | None = None,
) -> dict[str, Any]:
    """Compute real database-backed camera registry counts & coverage rollups."""
    stmt = select(Camera)
    if allowed_location_ids is not None:
        if not allowed_location_ids:
            cameras: list[Camera] = []
        else:
            cameras = list(
                session.execute(
                    stmt.where(Camera.current_location_id.in_(allowed_location_ids))
                ).scalars()
            )
    else:
        cameras = list(session.execute(stmt).scalars())

    loc_map = {
        loc.id: loc for loc in session.execute(select(Location)).scalars()
    }
    counts: dict[str, int] = {
        "registered_cameras": len(cameras),
        "online": 0,
        "offline": 0,
        "configuration_pending": 0,
        "connection_error": 0,
        "registered": 0,
        "retired": 0,
        "simulated": 0,
        "unknown": 0,
    }
    state_buckets: dict[str, dict[str, Any]] = {}
    city_buckets: dict[str, dict[str, Any]] = {}
    ward_buckets: dict[str, dict[str, Any]] = {}
    updates: list[datetime] = []

    for cam in cameras:
        counts[cam.connection_status.value] = counts.get(cam.connection_status.value, 0) + 1
        if cam.updated_at:
            updates.append(cam.updated_at)
        loc = loc_map.get(cam.current_location_id) if cam.current_location_id else None
        if loc:
            if loc.inventory_last_updated_at:
                updates.append(loc.inventory_last_updated_at)
            if loc.state_code:
                entry = state_buckets.setdefault(
                    loc.state_code, {"code": loc.state_code, "registered_cameras": 0, "online": 0}
                )
                entry["registered_cameras"] += 1
                if cam.connection_status == CameraConnectionStatus.ONLINE:
                    entry["online"] += 1
            if loc.city_code:
                ckey = f"{loc.state_code or ''}-{loc.city_code}"
                entry = city_buckets.setdefault(
                    ckey,
                    {
                        "state_code": loc.state_code,
                        "city_code": loc.city_code,
                        "registered_cameras": 0,
                        "online": 0,
                    },
                )
                entry["registered_cameras"] += 1
                if cam.connection_status == CameraConnectionStatus.ONLINE:
                    entry["online"] += 1
            ward_key = loc.ward_code or loc.zone_code or loc.canonical_code
            if ward_key:
                wentry = ward_buckets.setdefault(
                    f"{loc.city_code or ''}-{ward_key}",
                    {
                        "city_code": loc.city_code,
                        "ward_code": ward_key,
                        "name": loc.name,
                        "registered_cameras": 0,
                    },
                )
                wentry["registered_cameras"] += 1

    fail_logs = list(
        session.execute(
            select(CameraConnectionLog)
            .where(
                CameraConnectionLog.test_status.in_(
                    [CameraConnectionStatus.CONNECTION_ERROR, CameraConnectionStatus.OFFLINE]
                )
            )
            .order_by(CameraConnectionLog.tested_at.desc())
            .limit(8)
        ).scalars()
    )
    cam_by_id = {c.id: c for c in cameras}
    recent_failures = [
        {
            "camera_id": str(log.camera_id),
            "roadguard_serial": (cam_by_id[log.camera_id].roadguard_serial or cam_by_id[log.camera_id].camera_code)
            if log.camera_id in cam_by_id
            else None,
            "test_status": log.test_status.value,
            "error_code": log.error_code,
            "detail": log.detail,
            "tested_at": log.tested_at.isoformat(),
        }
        for log in fail_logs
        if log.camera_id in cam_by_id
    ]

    return {
        "counts": counts,
        "by_state": sorted(state_buckets.values(), key=lambda x: -x["registered_cameras"]),
        "by_city": sorted(city_buckets.values(), key=lambda x: -x["registered_cameras"]),
        "by_ward": sorted(ward_buckets.values(), key=lambda x: -x["registered_cameras"])[:12],
        "recent_failures": recent_failures,
        "last_inventory_update": max(updates) if updates else None,
        "accuracy_notice": ACCURACY_NOTICE,
    }


def start_simulated_session(
    session: Session,
    *,
    organization_id: uuid.UUID,
    actor_id: uuid.UUID,
    actor_label: str,
    camera_id: uuid.UUID,
    confirmed: bool,
    request_id: str | None,
) -> LiveStreamSession:
    """Start a clearly labelled SIMULATED LIVE replay session."""
    camera = session.get(Camera, camera_id)
    if camera is None:
        raise NotFound("Camera not found.")
    if camera.connection_status == CameraConnectionStatus.RETIRED:
        raise Conflict("Retired cameras cannot start stream sessions.", code="CAMERA_RETIRED")
    if not confirmed:
        raise ValidationError(
            "Confirm that you understand this feed is simulated, not a live camera.",
            code="SIMULATION_CONFIRMATION_REQUIRED",
        )
    if camera.source_type == CameraSourceType.RTSP:
        status = LiveSessionStatus.BLOCKED
        detail = (
            "Live RTSP ingestion is disabled. Set LIVE_CCTV_ENABLED=true and configure an "
            "authorized allowlist before connecting a real camera."
            if not settings.live_cctv_enabled
            else "RTSP connector requires an authorized deployment with network access to the "
            "allowlisted camera host. No connection was attempted from this prototype."
        )
        live = LiveStreamSession(
            organization_id=organization_id,
            camera_id=camera.id,
            status=status,
            mode="rtsp",
            is_simulated=False,
            started_by=actor_id,
            detail=detail,
        )
        session.add(live)
        session.flush()
        record_audit(
            session,
            organization_id=organization_id,
            actor_id=actor_id,
            actor_label=actor_label,
            action="camera.live_session_blocked",
            entity_type="camera",
            entity_id=camera.id,
            request_id=request_id,
            summary="Live session request blocked by policy.",
        )
        return live

    live = LiveStreamSession(
        organization_id=organization_id,
        camera_id=camera.id,
        status=LiveSessionStatus.SIMULATED,
        mode="demo_replay",
        is_simulated=True,
        started_at=datetime.now(UTC),
        started_by=actor_id,
        detail="Simulated live replay of a stored demonstration clip.",
    )
    session.add(live)
    camera.connection_status = CameraConnectionStatus.SIMULATED
    camera.last_seen_at = datetime.now(UTC)
    session.flush()
    record_audit(
        session,
        organization_id=organization_id,
        actor_id=actor_id,
        actor_label=actor_label,
        action="camera.simulated_live_started",
        entity_type="camera",
        entity_id=camera.id,
        request_id=request_id,
        summary="Simulated live session started.",
    )
    publish_event(
        organization_id=organization_id,
        event_type="camera.status_changed",
        resource_type="camera",
        resource_id=camera.id,
        data={"camera_id": str(camera.id), "status": CameraConnectionStatus.SIMULATED.value},
    )
    return live


def start_rtsp_live_session(
    session: Session,
    *,
    organization_id: uuid.UUID,
    actor_id: uuid.UUID,
    actor_label: str,
    camera_id: uuid.UUID,
    confirmed: bool,
    request_id: str | None,
) -> LiveStreamSession:
    """Start a live RTSP session for an authorized camera."""
    from ai_engine.video.rtsp_adapter import (
        check_rtsp_authorization,
        resolve_rtsp_secret,
    )

    camera = session.get(Camera, camera_id)
    if camera is None:
        raise NotFound("Camera not found.")
    if camera.connection_status == CameraConnectionStatus.RETIRED:
        raise Conflict("Retired cameras cannot start RTSP sessions.", code="CAMERA_RETIRED")
    if camera.source_type != CameraSourceType.RTSP:
        raise ValidationError("Camera is not configured for RTSP.", code="INVALID_SOURCE_TYPE")
    if not confirmed:
        raise ValidationError(
            "Confirm that you are authorized to connect to this live camera feed.",
            code="RTSP_CONFIRMATION_REQUIRED",
        )

    if camera.encrypted_stream_config:
        credentials = decrypt_stream_credentials(camera.encrypted_stream_config)
    elif camera.secret_reference:
        try:
            credentials = resolve_rtsp_secret(camera.secret_reference)
        except Exception as exc:
            raise ValidationError(
                f"Failed to resolve RTSP credentials: {exc}", code="SECRET_RESOLUTION_FAILED"
            ) from exc
    else:
        raise ValidationError(
            "Camera has no encrypted stream config or secret reference configured.",
            code="MISSING_SECRET_REFERENCE",
        )

    host = str(credentials.get("host") or "")
    if not host:
        raise ValidationError("RTSP configuration must contain 'host'.", code="INVALID_SECRET_FORMAT")
    cidr = credentials.get("cidr")

    try:
        check_rtsp_authorization(host, cidr)
    except Exception as exc:
        raise ValidationError(str(exc), code="RTSP_AUTHORIZATION_FAILED") from exc

    live = LiveStreamSession(
        organization_id=organization_id,
        camera_id=camera.id,
        status=LiveSessionStatus.CONNECTED,
        mode="rtsp",
        is_simulated=False,
        started_at=datetime.now(UTC),
        started_by=actor_id,
        detail="Authorized RTSP ingestion session started (credentials protected).",
    )
    session.add(live)
    camera.connection_status = CameraConnectionStatus.ONLINE
    camera.last_seen_at = datetime.now(UTC)
    session.flush()

    record_audit(
        session,
        organization_id=organization_id,
        actor_id=actor_id,
        actor_label=actor_label,
        action="camera.rtsp_live_started",
        entity_type="camera",
        entity_id=camera.id,
        request_id=request_id,
        summary=f"Authorized RTSP live session started for {camera.roadguard_serial or camera.camera_code}.",
        metadata={"mode": "rtsp"},
    )
    publish_event(
        organization_id=organization_id,
        event_type="camera.status_changed",
        resource_type="camera",
        resource_id=camera.id,
        data={"camera_id": str(camera.id), "status": CameraConnectionStatus.ONLINE.value},
    )
    return live


def stop_live_session(
    session: Session,
    *,
    organization_id: uuid.UUID,
    actor_id: uuid.UUID,
    actor_label: str,
    camera_id: uuid.UUID,
    request_id: str | None,
) -> LiveStreamSession:
    camera = session.get(Camera, camera_id)
    if camera is None:
        raise NotFound("Camera not found.")
    live = session.execute(
        select(LiveStreamSession)
        .where(
            LiveStreamSession.camera_id == camera.id,
            LiveStreamSession.status.in_(
                [LiveSessionStatus.SIMULATED, LiveSessionStatus.CONNECTED, LiveSessionStatus.DISCONNECTED]
            ),
        )
        .order_by(LiveStreamSession.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if live is None:
        raise Conflict("No active live session for this camera.", code="NO_ACTIVE_SESSION")
    live.status = LiveSessionStatus.STOPPED
    live.stopped_at = datetime.now(UTC)
    camera.connection_status = CameraConnectionStatus.OFFLINE
    session.flush()
    record_audit(
        session,
        organization_id=organization_id,
        actor_id=actor_id,
        actor_label=actor_label,
        action="camera.live_session_stopped",
        entity_type="camera",
        entity_id=camera.id,
        request_id=request_id,
        summary="Live/simulated session stopped.",
    )
    return live


def camera_activity_bundle(session: Session, camera: Camera) -> dict[str, Any]:
    """Assemble full camera detail context (locations, history, logs, jobs, incidents, evidence)."""
    loc_map = {loc.id: loc for loc in session.execute(select(Location)).scalars()}
    dept_name = None
    if camera.responsible_department_id:
        dept = session.get(Department, camera.responsible_department_id)
        dept_name = dept.name if dept else None

    history = list(
        session.execute(
            select(CameraLocationHistory)
            .where(CameraLocationHistory.camera_id == camera.id)
            .order_by(CameraLocationHistory.effective_from.desc())
        ).scalars()
    )
    logs = list(
        session.execute(
            select(CameraConnectionLog)
            .where(CameraConnectionLog.camera_id == camera.id)
            .order_by(CameraConnectionLog.tested_at.desc())
            .limit(25)
        ).scalars()
    )
    incidents = list(
        session.execute(
            select(Incident)
            .where(Incident.camera_id == camera.id)
            .order_by(Incident.event_time.desc())
            .limit(25)
        ).scalars()
    )
    video_ids = list(
        session.execute(select(Video.id).where(Video.camera_id == camera.id)).scalars()
    )
    jobs = (
        list(
            session.execute(
                select(AIJob).where(AIJob.video_id.in_(video_ids)).order_by(AIJob.created_at.desc()).limit(25)
            ).scalars()
        )
        if video_ids
        else []
    )
    inc_ids = [i.id for i in incidents]
    evidence_stmt = select(Evidence).where(Evidence.camera_id == camera.id)
    if inc_ids:
        evidence_stmt = select(Evidence).where(
            (Evidence.camera_id == camera.id) | (Evidence.incident_id.in_(inc_ids))
        )
    evidence_rows = list(
        session.execute(evidence_stmt.order_by(Evidence.created_at.desc()).limit(50)).scalars()
    )

    return {
        "camera": camera,
        "location_map": loc_map,
        "department_name": dept_name,
        "location_history": history,
        "connection_logs": logs,
        "incidents": incidents,
        "jobs": jobs,
        "evidence": evidence_rows,
    }
