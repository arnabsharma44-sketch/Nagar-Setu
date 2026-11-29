"""Bulk CSV camera inventory import: template, mapping, dry-run preview & atomic commit."""

from __future__ import annotations

import csv
import io
import uuid
from datetime import UTC, date, datetime
from typing import Any

from app.core.audit import record_audit
from app.core.config import settings
from app.core.errors import ValidationError
from app.models import (
    Camera,
    CameraConnectionStatus,
    CameraInventoryImport,
    CameraLocationHistory,
    CameraSourceCategory,
    CameraSourceType,
    CameraType,
    Department,
    Location,
    LocationQuality,
)
from app.services.cameras import allocate_camera_serial
from app.services.geo import set_point
from sqlalchemy import func, select
from sqlalchemy.orm import Session

TEMPLATE_COLUMNS = [
    "name",
    "camera_type",
    "manufacturer",
    "model",
    "manufacturer_serial",
    "country_code",
    "state_code",
    "district_code",
    "city_code",
    "zone_code",
    "ward_code",
    "locality_code",
    "street_address",
    "latitude",
    "longitude",
    "gps_accuracy_meters",
    "installed_at",
    "ownership",
    "source_category",
    "connection_type",
    "ownership_authorized",
    "responsible_department",
    "notes",
]

DEFAULT_COLUMN_MAP = {col: col for col in TEMPLATE_COLUMNS}


def generate_csv_template() -> str:
    """Return an empty UTF-8 CSV template with canonical column headers."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(TEMPLATE_COLUMNS)
    return buf.getvalue()


def _parse_bool(raw: str | None) -> bool:
    if not raw:
        return False
    return raw.strip().lower() in {"1", "true", "yes", "y", "authorized"}


def _mapped_value(
    row: dict[str, str], field: str, column_map: dict[str, str]
) -> str:
    col_name = column_map.get(field) or field
    return (row.get(col_name) or "").strip()


def _resolve_location(
    locations: list[Location],
    *,
    country_code: str,
    state_code: str,
    city_code: str,
    zone_code: str,
    ward_code: str,
    locality_code: str,
) -> Location | None:
    """Match an explicit registered location strictly by configured hierarchy codes."""
    c_u = country_code.upper()
    s_u = state_code.upper()
    ct_u = city_code.upper()
    loc_u = locality_code.upper()
    w_u = ward_code.upper()
    z_u = zone_code.upper()

    candidates = [
        loc
        for loc in locations
        if (loc.country_code or "").upper() == c_u
        and (loc.state_code or "").upper() == s_u
        and (loc.city_code or "").upper() == ct_u
    ]
    if loc_u:
        for loc in candidates:
            if (loc.locality_code or "").upper() == loc_u and (
                not w_u or (loc.ward_code or "").upper() == w_u
            ):
                return loc
    if w_u:
        for loc in candidates:
            if (loc.ward_code or "").upper() == w_u and not loc.locality_code:
                return loc
    if z_u:
        for loc in candidates:
            if (loc.zone_code or "").upper() == z_u and not loc.ward_code and not loc.locality_code:
                return loc
    return None


def _parse_csv_bytes(raw: bytes) -> csv.DictReader:
    if len(raw) > 10 * 1024 * 1024:
        raise ValidationError("CSV import file exceeds 10 MB limit.", code="FILE_TOO_LARGE")
    try:
        decoded = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValidationError("CSV file must be UTF-8 encoded.", code="INVALID_ENCODING") from exc
    reader = csv.DictReader(io.StringIO(decoded))
    if not reader.fieldnames:
        raise ValidationError("CSV file contains no header row.", code="EMPTY_CSV")
    return reader


def validate_csv_inventory(
    session: Session,
    *,
    raw_bytes: bytes,
    filename: str,
    column_map: dict[str, str] | None = None,
    allowed_location_ids: set[uuid.UUID] | None = None,
) -> dict[str, Any]:
    """Perform complete dry-run validation without assigning any permanent serial numbers."""
    reader = _parse_csv_bytes(raw_bytes)
    cmap = {**DEFAULT_COLUMN_MAP, **(column_map or {})}

    all_locations = list(session.execute(select(Location)).scalars())
    existing_cams = list(session.execute(select(Camera)).scalars())
    existing_mfr = {
        c.manufacturer_serial.strip().lower()
        for c in existing_cams
        if c.manufacturer_serial and c.manufacturer_serial.strip()
    }
    existing_coords = [
        (c.latitude, c.longitude, c.roadguard_serial or c.camera_code)
        for c in existing_cams
        if c.latitude is not None and c.longitude is not None
    ]

    seen_mfr_in_csv: set[str] = set()
    seen_coords_in_csv: list[tuple[float, float, int]] = []
    preview_rows: list[dict[str, Any]] = []
    prepared_valid: list[dict[str, Any]] = []

    for row_num, raw_row in enumerate(reader, start=2):
        errors: list[str] = []
        warnings: list[str] = []

        name = _mapped_value(raw_row, "name", cmap)
        if not name or len(name) < 2:
            errors.append("Camera name is required (min 2 characters).")

        mfr_serial = _mapped_value(raw_row, "manufacturer_serial", cmap) or None
        if mfr_serial:
            norm = mfr_serial.lower()
            if norm in existing_mfr:
                errors.append(f"Duplicate manufacturer serial already exists in database: {mfr_serial}")
            elif norm in seen_mfr_in_csv:
                errors.append(f"Duplicate manufacturer serial repeated in CSV: {mfr_serial}")
            else:
                seen_mfr_in_csv.add(norm)

        country = _mapped_value(raw_row, "country_code", cmap)
        state = _mapped_value(raw_row, "state_code", cmap)
        city = _mapped_value(raw_row, "city_code", cmap)
        zone = _mapped_value(raw_row, "zone_code", cmap)
        ward = _mapped_value(raw_row, "ward_code", cmap)
        locality = _mapped_value(raw_row, "locality_code", cmap)

        resolved_loc: Location | None = None
        if not country or not state or not city or not (locality or ward or zone):
            errors.append(
                "Hierarchy codes required: country_code, state_code, city_code, and ward_code/zone_code/locality_code."
            )
        else:
            resolved_loc = _resolve_location(
                all_locations,
                country_code=country,
                state_code=state,
                city_code=city,
                zone_code=zone,
                ward_code=ward,
                locality_code=locality,
            )
            if resolved_loc is None:
                errors.append(
                    f"No registered location matches {country}/{state}/{city}/{locality or ward or zone}."
                )
            elif allowed_location_ids is not None and resolved_loc.id not in allowed_location_ids:
                errors.append("Location is outside your authorized geographic jurisdiction.")

        lat: float | None = None
        lon: float | None = None
        lat_str = _mapped_value(raw_row, "latitude", cmap)
        lon_str = _mapped_value(raw_row, "longitude", cmap)
        if lat_str or lon_str:
            try:
                lat = float(lat_str)
                lon = float(lon_str)
                if not (-90.0 <= lat <= 90.0) or not (-180.0 <= lon <= 180.0):
                    errors.append(f"Coordinates out of range: ({lat}, {lon}).")
                elif lat == 0.0 and lon == 0.0:
                    errors.append("Coordinates (0, 0) are invalid (null island).")
            except ValueError:
                errors.append(f"Invalid numeric coordinates: lat='{lat_str}', lon='{lon_str}'.")
        else:
            warnings.append("No GPS coordinates provided; camera will not appear on map.")

        if lat is not None and lon is not None and not errors:
            for ex_lat, ex_lon, ex_code in existing_coords:
                if abs(ex_lat - lat) < 0.00004 and abs(ex_lon - lon) < 0.00004:
                    warnings.append(f"Coordinates closely overlap existing camera {ex_code}.")
                    break
            for c_lat, c_lon, prev_row in seen_coords_in_csv:
                if abs(c_lat - lat) < 0.00004 and abs(c_lon - lon) < 0.00004:
                    warnings.append(f"Coordinates closely overlap CSV row {prev_row}.")
                    break
            seen_coords_in_csv.append((lat, lon, row_num))

        authorized = _parse_bool(_mapped_value(raw_row, "ownership_authorized", cmap))
        if not authorized:
            errors.append("ownership_authorized must be true/yes before registering or commissioning.")

        raw_type = (_mapped_value(raw_row, "camera_type", cmap) or "other").lower()
        if raw_type not in {item.value for item in CameraType}:
            errors.append(f"Unsupported camera_type '{raw_type}'.")

        raw_cat = (
            _mapped_value(raw_row, "source_category", cmap) or "municipal_government_cctv"
        ).lower()
        if raw_cat not in {item.value for item in CameraSourceCategory}:
            errors.append(f"Unsupported source_category '{raw_cat}'.")

        raw_conn = (_mapped_value(raw_row, "connection_type", cmap) or "not_configured").lower()
        if raw_conn not in {item.value for item in CameraSourceType}:
            errors.append(f"Unsupported connection_type '{raw_conn}'.")

        installed_date: date | None = None
        inst_raw = _mapped_value(raw_row, "installed_at", cmap)
        if inst_raw:
            try:
                installed_date = date.fromisoformat(inst_raw)
            except ValueError:
                errors.append(f"Invalid installed_at date '{inst_raw}' (expected YYYY-MM-DD).")

        acc_m: float | None = None
        acc_raw = _mapped_value(raw_row, "gps_accuracy_meters", cmap)
        if acc_raw:
            try:
                acc_m = float(acc_raw)
            except ValueError:
                errors.append(f"Invalid gps_accuracy_meters '{acc_raw}'.")

        status = "error" if errors else ("warning" if warnings else "valid")
        preview_rows.append(
            {
                "row_number": row_num,
                "status": status,
                "name": name or None,
                "manufacturer_serial": mfr_serial,
                "location_path": resolved_loc.full_path if resolved_loc else None,
                "latitude": lat,
                "longitude": lon,
                "errors": errors,
                "warnings": warnings,
            }
        )
        if not errors and resolved_loc is not None:
            prepared_valid.append(
                {
                    "row_number": row_num,
                    "name": name,
                    "camera_type": CameraType(raw_type),
                    "manufacturer": _mapped_value(raw_row, "manufacturer", cmap) or None,
                    "model": _mapped_value(raw_row, "model", cmap) or None,
                    "manufacturer_serial": mfr_serial,
                    "location": resolved_loc,
                    "street_address": _mapped_value(raw_row, "street_address", cmap) or None,
                    "latitude": lat,
                    "longitude": lon,
                    "gps_accuracy_meters": acc_m,
                    "installed_at": installed_date,
                    "ownership": _mapped_value(raw_row, "ownership", cmap) or None,
                    "source_category": CameraSourceCategory(raw_cat),
                    "source_type": CameraSourceType(raw_conn),
                    "ownership_authorized": authorized,
                    "responsible_department": _mapped_value(raw_row, "responsible_department", cmap) or None,
                    "notes": _mapped_value(raw_row, "notes", cmap) or None,
                }
            )

    return {
        "filename": filename,
        "detected_columns": list(reader.fieldnames or []),
        "total_rows": len(preview_rows),
        "valid_rows": sum(1 for r in preview_rows if r["status"] == "valid"),
        "warning_rows": sum(1 for r in preview_rows if r["status"] == "warning"),
        "error_rows": sum(1 for r in preview_rows if r["status"] == "error"),
        "rows": preview_rows,
        "prepared_valid": prepared_valid,
    }


def commit_csv_inventory(
    session: Session,
    *,
    organization_id: uuid.UUID,
    actor_id: uuid.UUID,
    actor_label: str,
    raw_bytes: bytes,
    filename: str,
    source: str,
    column_map: dict[str, str] | None = None,
    rollback_on_error: bool = False,
    allowed_location_ids: set[uuid.UUID] | None = None,
    request_id: str | None = None,
) -> CameraInventoryImport:
    """Validate and commit authorized camera inventory CSV into PostgreSQL."""
    validation = validate_csv_inventory(
        session,
        raw_bytes=raw_bytes,
        filename=filename,
        column_map=column_map,
        allowed_location_ids=allowed_location_ids,
    )
    failed_report = [r for r in validation["rows"] if r["status"] == "error"]

    if rollback_on_error and failed_report:
        batch = CameraInventoryImport(
            organization_id=organization_id,
            source=source.strip() or "Municipal CSV Import",
            filename=filename,
            imported_by=actor_id,
            total_rows=validation["total_rows"],
            successful_rows=0,
            failed_rows=len(failed_report),
            status="rolled_back",
            summary={
                "reason": "rollback_on_error enabled; invalid rows aborted import without generating serial numbers.",
                "warning_rows": validation["warning_rows"],
            },
            failed_rows_report=failed_report,
        )
        session.add(batch)
        session.flush()
        record_audit(
            session,
            organization_id=organization_id,
            actor_id=actor_id,
            actor_label=actor_label,
            action="camera_inventory.import_rolled_back",
            entity_type="camera_inventory_import",
            entity_id=batch.id,
            request_id=request_id,
            summary=f"CSV import '{filename}' rolled back ({len(failed_report)} invalid rows).",
        )
        return batch

    dept_by_name = {
        dept.normalized_name: dept.id
        for dept in session.execute(select(Department)).scalars()
    }
    now = datetime.now(UTC)
    created_serials: list[str] = []
    touched_location_ids: set[uuid.UUID] = set()

    for item in validation["prepared_valid"]:
        loc: Location = item["location"]
        try:
            with session.begin_nested():
                serial = allocate_camera_serial(
                    session, organization_id=organization_id, location=loc
                )
                dept_name = (item["responsible_department"] or "").strip().lower()
                dept_id = dept_by_name.get(dept_name)
                conn_status = (
                    CameraConnectionStatus.CONFIGURATION_PENDING
                    if item["source_type"]
                    in {CameraSourceType.NOT_CONFIGURED, CameraSourceType.RTSP, CameraSourceType.ONVIF}
                    else CameraConnectionStatus.REGISTERED
                )
                camera = Camera(
                    organization_id=organization_id,
                    camera_code=serial,
                    roadguard_serial=serial,
                    manufacturer_serial=item["manufacturer_serial"],
                    name=item["name"],
                    manufacturer=item["manufacturer"],
                    model=item["model"],
                    camera_type=item["camera_type"],
                    source_category=item["source_category"],
                    ownership=item["ownership"],
                    current_location_id=loc.id,
                    street_address=item["street_address"],
                    gps_accuracy_meters=item["gps_accuracy_meters"],
                    source_type=item["source_type"],
                    ownership_authorized=True,
                    responsible_department_id=dept_id,
                    connection_status=conn_status,
                    is_enabled=True,
                    registered_at=now,
                    installed_at=item["installed_at"],
                    commissioned_at=now,
                    notes=item["notes"],
                    is_demo=settings.demo_mode,
                )
                if item["latitude"] is not None and item["longitude"] is not None:
                    set_point(camera, item["latitude"], item["longitude"], LocationQuality.SURVEYED)
                session.add(camera)
                session.flush()
                session.add(
                    CameraLocationHistory(
                        organization_id=organization_id,
                        camera_id=camera.id,
                        previous_location_id=None,
                        new_location_id=loc.id,
                        previous_latitude=None,
                        previous_longitude=None,
                        new_latitude=camera.latitude,
                        new_longitude=camera.longitude,
                        effective_from=now,
                        effective_to=None,
                        changed_by=actor_id,
                        reason=f"CSV bulk import ({source})",
                    )
                )
                created_serials.append(serial)
                touched_location_ids.add(loc.id)
        except Exception as exc:
            failed_report.append(
                {
                    "row_number": item["row_number"],
                    "status": "error",
                    "name": item["name"],
                    "manufacturer_serial": item["manufacturer_serial"],
                    "errors": [f"Database insert conflict: {type(exc).__name__}"],
                    "warnings": [],
                }
            )

    if touched_location_ids:
        for loc_row in session.execute(
            select(Location).where(Location.id.in_(touched_location_ids))
        ).scalars():
            loc_row.inventory_last_updated_at = now

    batch = CameraInventoryImport(
        organization_id=organization_id,
        source=source.strip() or "Municipal CSV Import",
        filename=filename,
        imported_by=actor_id,
        total_rows=validation["total_rows"],
        successful_rows=len(created_serials),
        failed_rows=len(failed_report),
        status="completed_with_errors" if failed_report else "completed",
        summary={
            "created_serials": created_serials[:50],
            "warning_rows": validation["warning_rows"],
        },
        failed_rows_report=failed_report,
    )
    session.add(batch)
    session.flush()

    record_audit(
        session,
        organization_id=organization_id,
        actor_id=actor_id,
        actor_label=actor_label,
        action="camera_inventory.imported",
        entity_type="camera_inventory_import",
        entity_id=batch.id,
        request_id=request_id,
        summary=(
            f"Imported {len(created_serials)}/{validation['total_rows']} registered cameras "
            f"from '{filename}'."
        ),
        metadata={"failed_rows": len(failed_report), "source": source},
    )
    return batch


def failed_rows_csv(batch: CameraInventoryImport) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["row_number", "name", "manufacturer_serial", "errors"])
    for item in batch.failed_rows_report or []:
        writer.writerow(
            [
                item.get("row_number", ""),
                item.get("name", ""),
                item.get("manufacturer_serial", ""),
                "; ".join(item.get("errors", [])),
            ]
        )
    return buf.getvalue()
