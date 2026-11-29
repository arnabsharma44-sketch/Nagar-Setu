"""Geographic hierarchy registry and area-wise camera directory analytics."""

from __future__ import annotations

import re
import uuid
from collections import defaultdict
from datetime import datetime
from typing import Any

from app.core.audit import record_audit
from app.core.errors import Conflict, NotFound, ValidationError
from app.models import Camera, CameraConnectionStatus, InventoryCoverageStatus, Location, LocationLevel
from sqlalchemy import select
from sqlalchemy.orm import Session

LEVEL_ORDER: tuple[LocationLevel, ...] = (
    LocationLevel.COUNTRY,
    LocationLevel.STATE,
    LocationLevel.DISTRICT,
    LocationLevel.CITY,
    LocationLevel.ZONE,
    LocationLevel.WARD,
    LocationLevel.LOCALITY,
)
LEVEL_RANK: dict[LocationLevel, int] = {lvl: idx for idx, lvl in enumerate(LEVEL_ORDER)}
CODE_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9_-]{0,30}[A-Z0-9]?$")

ACCURACY_NOTICE = (
    "REGISTERED CAMERAS ONLY — Directory figures represent authorized registrations "
    "and verified municipal inventory imports in ROADGUARD AI, not total physical cameras "
    "in a city unless inventory coverage is marked verified_complete."
)


def normalize_location_code(raw: str) -> str:
    code = (raw or "").strip().upper()
    if not CODE_PATTERN.match(code):
        raise ValidationError(
            "Location code must be 1–32 uppercase alphanumeric characters ('-', '_' allowed).",
            code="INVALID_LOCATION_CODE",
        )
    return code


def _assign_hierarchy_codes(
    *,
    level: LocationLevel,
    canonical_code: str,
    parent: Location | None,
) -> dict[str, str | None]:
    codes: dict[str, str | None] = {
        "country_code": parent.country_code if parent else None,
        "state_code": parent.state_code if parent else None,
        "district_code": parent.district_code if parent else None,
        "city_code": parent.city_code if parent else None,
        "zone_code": parent.zone_code if parent else None,
        "ward_code": parent.ward_code if parent else None,
        "locality_code": parent.locality_code if parent else None,
    }
    field_map = {
        LocationLevel.COUNTRY: "country_code",
        LocationLevel.STATE: "state_code",
        LocationLevel.DISTRICT: "district_code",
        LocationLevel.CITY: "city_code",
        LocationLevel.ZONE: "zone_code",
        LocationLevel.WARD: "ward_code",
        LocationLevel.LOCALITY: "locality_code",
    }
    codes[field_map[level]] = canonical_code
    return codes


def build_location_code_key(level: LocationLevel, codes: dict[str, str | None]) -> str:
    parts = [
        level.value,
        codes.get("country_code") or "",
        codes.get("state_code") or "",
        codes.get("district_code") or "",
        codes.get("city_code") or "",
        codes.get("zone_code") or "",
        codes.get("ward_code") or "",
        codes.get("locality_code") or "",
    ]
    return "|".join(parts)


def create_location(
    session: Session,
    *,
    organization_id: uuid.UUID,
    actor_id: uuid.UUID,
    actor_label: str,
    payload: Any,
    request_id: str | None,
    is_demo: bool = True,
) -> Location:
    code = normalize_location_code(payload.canonical_code)
    level = LocationLevel(payload.location_level)
    parent: Location | None = None

    if level == LocationLevel.COUNTRY:
        if payload.parent_location_id is not None:
            raise ValidationError(
                "A country location cannot have a parent location.",
                code="INVALID_LOCATION_HIERARCHY",
            )
    else:
        if payload.parent_location_id is None:
            raise ValidationError(
                f"A {level.value} location must reference a parent location.",
                code="PARENT_LOCATION_REQUIRED",
            )
        parent = session.get(Location, payload.parent_location_id)
        if parent is None or parent.organization_id != organization_id:
            raise NotFound("Parent location not found.")
        if LEVEL_RANK[parent.location_level] >= LEVEL_RANK[level]:
            raise ValidationError(
                f"Parent level ({parent.location_level.value}) must be broader than {level.value}.",
                code="INVALID_LOCATION_HIERARCHY",
            )

    codes = _assign_hierarchy_codes(level=level, canonical_code=code, parent=parent)
    code_key = build_location_code_key(level, codes)

    duplicate = session.execute(
        select(Location).where(
            Location.organization_id == organization_id,
            Location.location_code_key == code_key,
        )
    ).scalar_one_or_none()
    if duplicate is not None:
        raise Conflict(
            f"A {level.value} with code '{code}' already exists under this administrative path.",
            code="DUPLICATE_LOCATION_CODE",
        )

    full_path = f"{parent.full_path} / {payload.name.strip()}" if parent and parent.full_path else payload.name.strip()
    municipal_corp = payload.municipal_corporation
    if not municipal_corp and parent is not None:
        municipal_corp = parent.municipal_corporation

    loc = Location(
        organization_id=organization_id,
        parent_location_id=parent.id if parent else None,
        location_level=level,
        name=payload.name.strip(),
        canonical_code=code,
        location_code_key=code_key,
        country_code=codes["country_code"],
        state_code=codes["state_code"],
        district_code=codes["district_code"],
        city_code=codes["city_code"],
        zone_code=codes["zone_code"],
        ward_code=codes["ward_code"],
        locality_code=codes["locality_code"],
        municipal_corporation=municipal_corp,
        full_path=full_path,
        centroid_latitude=payload.centroid_latitude,
        centroid_longitude=payload.centroid_longitude,
        official_source=payload.official_source,
        verified_at=payload.verified_at,
        coverage_status=payload.coverage_status,
        is_demo=is_demo,
    )
    session.add(loc)
    session.flush()

    record_audit(
        session,
        organization_id=organization_id,
        actor_id=actor_id,
        actor_label=actor_label,
        action="location.created",
        entity_type="location",
        entity_id=loc.id,
        request_id=request_id,
        summary=f"Location registered: {loc.full_path} ({loc.canonical_code}).",
        metadata={"level": loc.location_level.value, "canonical_code": loc.canonical_code},
    )
    return loc


def update_location(
    session: Session,
    *,
    organization_id: uuid.UUID,
    actor_id: uuid.UUID,
    actor_label: str,
    location_id: uuid.UUID,
    payload: Any,
    request_id: str | None,
) -> Location:
    loc = session.get(Location, location_id)
    if loc is None or loc.organization_id != organization_id:
        raise NotFound("Location not found.")

    if payload.name is not None:
        loc.name = payload.name.strip()
        if loc.parent_location_id:
            parent = session.get(Location, loc.parent_location_id)
            loc.full_path = f"{parent.full_path} / {loc.name}" if parent and parent.full_path else loc.name
        else:
            loc.full_path = loc.name
    if payload.municipal_corporation is not None:
        loc.municipal_corporation = payload.municipal_corporation
    if payload.centroid_latitude is not None:
        loc.centroid_latitude = payload.centroid_latitude
    if payload.centroid_longitude is not None:
        loc.centroid_longitude = payload.centroid_longitude
    if payload.official_source is not None:
        loc.official_source = payload.official_source
    if payload.verified_at is not None:
        loc.verified_at = payload.verified_at
    if payload.coverage_status is not None:
        loc.coverage_status = payload.coverage_status

    session.flush()
    record_audit(
        session,
        organization_id=organization_id,
        actor_id=actor_id,
        actor_label=actor_label,
        action="location.updated",
        entity_type="location",
        entity_id=loc.id,
        request_id=request_id,
        summary=f"Location updated: {loc.full_path}.",
    )
    return loc


def serial_components_for_location(location: Location) -> tuple[str, str, str, str]:
    """Return explicit (country, state, city, area) codes from configured hierarchy."""
    country = (location.country_code or "").strip().upper()
    state = (location.state_code or "").strip().upper()
    city = (location.city_code or "").strip().upper()
    area = (
        location.locality_code
        or location.ward_code
        or location.zone_code
        or ""
    ).strip().upper()
    if not area and location.location_level in {
        LocationLevel.LOCALITY,
        LocationLevel.WARD,
        LocationLevel.ZONE,
    }:
        area = (location.canonical_code or "").strip().upper()

    missing = [
        label
        for label, value in (
            ("country_code", country),
            ("state_code", state),
            ("city_code", city),
            ("ward/zone/locality area code", area),
        )
        if not value
    ]
    if missing:
        raise ValidationError(
            "Permanent camera serial generation requires a location with explicit configured codes ("
            + ", ".join(missing)
            + "). Select a Ward, Zone, or Locality under a State and City.",
            code="INCOMPLETE_LOCATION_HIERARCHY",
        )
    return country, state, city, area


def list_locations(
    session: Session,
    *,
    level: LocationLevel | None = None,
    parent_id: uuid.UUID | None = None,
    state_code: str | None = None,
    city_code: str | None = None,
    search: str | None = None,
    allowed_ids: set[uuid.UUID] | None = None,
) -> list[Location]:
    stmt = select(Location)
    if level is not None:
        stmt = stmt.where(Location.location_level == level)
    if parent_id is not None:
        stmt = stmt.where(Location.parent_location_id == parent_id)
    if state_code:
        stmt = stmt.where(Location.state_code == state_code.strip().upper())
    if city_code:
        stmt = stmt.where(Location.city_code == city_code.strip().upper())
    if search:
        pattern = f"%{search.strip()}%"
        stmt = stmt.where(
            Location.name.ilike(pattern)
            | Location.canonical_code.ilike(pattern)
            | Location.full_path.ilike(pattern)
        )
    if allowed_ids is not None:
        if not allowed_ids:
            return []
        stmt = stmt.where(Location.id.in_(allowed_ids))
    return list(
        session.execute(stmt.order_by(Location.location_level, Location.name)).scalars()
    )


def _subtree_camera_counts(
    locations: list[Location],
    cameras: list[Camera],
) -> dict[uuid.UUID, dict[str, int]]:
    """Aggregate exact registered camera counts across each location subtree."""
    children: dict[uuid.UUID | None, list[uuid.UUID]] = defaultdict(list)
    for loc in locations:
        children[loc.parent_location_id].append(loc.id)

    direct_counts: dict[uuid.UUID, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for cam in cameras:
        if not cam.current_location_id:
            continue
        bucket = direct_counts[cam.current_location_id]
        bucket["registered_cameras"] += 1
        bucket[cam.connection_status.value] += 1

    memo: dict[uuid.UUID, dict[str, int]] = {}
    keys = (
        "registered_cameras",
        "online",
        "offline",
        "configuration_pending",
        "connection_error",
        "registered",
        "retired",
        "simulated",
        "unknown",
    )

    def _agg(loc_id: uuid.UUID) -> dict[str, int]:
        if loc_id in memo:
            return memo[loc_id]
        result = {k: direct_counts[loc_id].get(k, 0) for k in keys}
        for child_id in children.get(loc_id, ()):
            child_agg = _agg(child_id)
            for k in keys:
                result[k] += child_agg[k]
        memo[loc_id] = result
        return result

    for loc in locations:
        _agg(loc.id)
    return memo


def directory_rollup(
    session: Session,
    *,
    parent_id: uuid.UUID | None = None,
    level: LocationLevel | None = None,
    allowed_ids: set[uuid.UUID] | None = None,
) -> tuple[list[Location], dict[uuid.UUID, dict[str, int]], dict[uuid.UUID, int]]:
    all_locations = list(
        session.execute(select(Location).order_by(Location.name)).scalars()
    )
    all_cameras = list(session.execute(select(Camera)).scalars())
    counts_by_loc = _subtree_camera_counts(all_locations, all_cameras)

    child_counts: dict[uuid.UUID, int] = defaultdict(int)
    for loc in all_locations:
        if loc.parent_location_id:
            child_counts[loc.parent_location_id] += 1

    selected: list[Location] = []
    for loc in all_locations:
        if allowed_ids is not None and loc.id not in allowed_ids:
            continue
        if parent_id is not None and loc.parent_location_id != parent_id:
            continue
        if parent_id is None and level is None and loc.parent_location_id is not None:
            continue
        if level is not None and loc.location_level != level:
            continue
        selected.append(loc)

    return selected, counts_by_loc, child_counts


def city_directory_summary(
    session: Session,
    *,
    location_id: uuid.UUID,
    allowed_ids: set[uuid.UUID] | None = None,
) -> dict[str, Any]:
    target = session.get(Location, location_id)
    if target is None:
        raise NotFound("Location not found.")

    all_locations = list(session.execute(select(Location).order_by(Location.name)).scalars())
    all_cameras = list(session.execute(select(Camera)).scalars())
    counts_by_loc = _subtree_camera_counts(all_locations, all_cameras)

    children_map: dict[uuid.UUID | None, list[Location]] = defaultdict(list)
    for loc in all_locations:
        children_map[loc.parent_location_id].append(loc)

    # Collect all descendant locations in this subtree
    subtree: list[Location] = []
    stack = [target]
    seen: set[uuid.UUID] = set()
    while stack:
        curr = stack.pop()
        if curr.id in seen:
            continue
        seen.add(curr.id)
        subtree.append(curr)
        stack.extend(children_map.get(curr.id, ()))

    registered_wards = [
        loc for loc in subtree if loc.location_level == LocationLevel.WARD
    ]
    area_nodes = [
        loc
        for loc in subtree
        if loc.id != target.id
        and loc.location_level in {LocationLevel.LOCALITY, LocationLevel.WARD, LocationLevel.ZONE}
    ]
    # Prefer leaf areas (localities first, or wards with no child localities)
    with_cameras: list[tuple[Location, dict[str, int], int]] = []
    without_cameras: list[tuple[Location, dict[str, int], int]] = []
    for loc in sorted(area_nodes, key=lambda item: (item.location_level.value, item.name)):
        if allowed_ids is not None and loc.id not in allowed_ids:
            continue
        loc_counts = counts_by_loc.get(loc.id, {})
        c_count = len(children_map.get(loc.id, ()))
        if loc.location_level != LocationLevel.LOCALITY and c_count > 0:
            # Skip rollups that have child areas listed explicitly so areas aren't double listed
            if loc.location_level == LocationLevel.ZONE:
                continue
        if loc_counts.get("registered_cameras", 0) > 0:
            with_cameras.append((loc, loc_counts, c_count))
        else:
            without_cameras.append((loc, loc_counts, c_count))

    last_updates: list[datetime] = [
        dt
        for dt in (
            target.inventory_last_updated_at,
            *(loc.inventory_last_updated_at for loc in subtree),
        )
        if dt is not None
    ]
    verification_status = "verified" if target.verified_at else "unverified"

    return {
        "location": target,
        "counts": counts_by_loc.get(target.id, {}),
        "registered_wards_count": len(registered_wards),
        "areas_with_cameras": with_cameras,
        "areas_without_cameras": without_cameras,
        "inventory_coverage": target.coverage_status or InventoryCoverageStatus.UNKNOWN,
        "last_inventory_update": max(last_updates) if last_updates else None,
        "data_source": target.official_source,
        "verification_status": verification_status,
        "accuracy_notice": ACCURACY_NOTICE,
    }
