"""Geographic jurisdiction scope resolution and enforcement.

Enforces city-, district-, and ward-level access control on the backend so a
scoped administrator can only view or manage locations and cameras inside
their authorized administrative subtrees.
"""

from __future__ import annotations

import uuid
from collections import deque

from app.core.errors import PermissionDenied
from app.core.permissions import SCOPED_JURISDICTION_ROLES
from app.models import Location, UserJurisdictionScope
from sqlalchemy import select
from sqlalchemy.orm import Session


def user_root_location_ids(
    session: Session, *, user_id: uuid.UUID, organization_id: uuid.UUID
) -> tuple[uuid.UUID, ...]:
    """Load the direct jurisdiction location IDs assigned to a user."""
    rows = session.execute(
        select(UserJurisdictionScope.location_id).where(
            UserJurisdictionScope.organization_id == organization_id,
            UserJurisdictionScope.user_id == user_id,
        )
    ).scalars()
    return tuple(rows)


def expand_subtree_location_ids(
    session: Session,
    *,
    organization_id: uuid.UUID,
    root_location_ids: tuple[uuid.UUID, ...] | list[uuid.UUID],
) -> set[uuid.UUID]:
    """Expand authorized location roots downward through the hierarchy tree."""
    if not root_location_ids:
        return set()
    rows = session.execute(
        select(Location.id, Location.parent_location_id).where(
            Location.organization_id == organization_id
        )
    ).all()
    children: dict[uuid.UUID | None, list[uuid.UUID]] = {}
    valid_ids: set[uuid.UUID] = set()
    for loc_id, parent_id in rows:
        valid_ids.add(loc_id)
        children.setdefault(parent_id, []).append(loc_id)

    allowed: set[uuid.UUID] = set()
    queue: deque[uuid.UUID] = deque(loc_id for loc_id in root_location_ids if loc_id in valid_ids)
    while queue:
        current = queue.popleft()
        if current in allowed:
            continue
        allowed.add(current)
        for child_id in children.get(current, ()):
            if child_id not in allowed:
                queue.append(child_id)
    return allowed


def is_jurisdiction_scoped(role: str, root_location_ids: tuple[uuid.UUID, ...]) -> bool:
    """Return True when access must be filtered to specific geographic subtrees."""
    return role in SCOPED_JURISDICTION_ROLES or bool(root_location_ids)


def resolve_allowed_location_ids(
    session: Session,
    *,
    organization_id: uuid.UUID,
    role: str,
    root_location_ids: tuple[uuid.UUID, ...],
) -> set[uuid.UUID] | None:
    """Return the allowed location ID set, or None when organization-wide."""
    if not is_jurisdiction_scoped(role, root_location_ids):
        return None
    return expand_subtree_location_ids(
        session, organization_id=organization_id, root_location_ids=root_location_ids
    )


def assert_location_in_scope(
    session: Session,
    *,
    organization_id: uuid.UUID,
    role: str,
    root_location_ids: tuple[uuid.UUID, ...],
    location_id: uuid.UUID | None,
) -> None:
    """Raise PermissionDenied if a scoped administrator targets an unauthorized location."""
    allowed = resolve_allowed_location_ids(
        session,
        organization_id=organization_id,
        role=role,
        root_location_ids=root_location_ids,
    )
    if allowed is None:
        return
    if location_id is None or location_id not in allowed:
        raise PermissionDenied(
            "Your geographic jurisdiction does not permit access to this location.",
            code="JURISDICTION_DENIED",
        )
