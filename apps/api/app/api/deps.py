"""Request-scoped authentication, tenant context and authorization."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field

from app.core.config import settings
from app.core.errors import AuthenticationError, PermissionDenied
from app.core.permissions import all_permissions_for_roles
from app.core.scope import (
    assert_location_in_scope,
    resolve_allowed_location_ids,
    user_root_location_ids,
)
from app.core.security import ACCESS_TOKEN_TYPE, decode_token
from app.db.session import app_session_factory, apply_tenant_context, privileged_session
from app.models import User
from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

ACCESS_COOKIE = "roadguard_access"
REFRESH_COOKIE = "roadguard_refresh"
CSRF_COOKIE = "roadguard_csrf"


@dataclass(frozen=True)
class Principal:
    user_id: uuid.UUID
    organization_id: uuid.UUID
    role: str
    email: str
    full_name: str
    department_id: uuid.UUID | None
    permissions: frozenset[str] = field(default_factory=frozenset)
    authorized_location_ids: tuple[uuid.UUID, ...] = field(default_factory=tuple)

    def has(self, permission: str) -> bool:
        return permission in self.permissions


@dataclass
class RequestContext:
    session: Session
    principal: Principal
    request_id: str | None = None

    def require(self, permission: str) -> None:
        if permission not in self.principal.permissions:
            raise PermissionDenied(
                "Your role does not permit this action.", code="PERMISSION_DENIED"
            )

    def require_location_in_scope(self, location_id: uuid.UUID | None) -> None:
        assert_location_in_scope(
            self.session,
            organization_id=self.organization_id,
            role=self.principal.role,
            root_location_ids=self.principal.authorized_location_ids,
            location_id=location_id,
        )

    def allowed_location_ids(self) -> set[uuid.UUID] | None:
        return resolve_allowed_location_ids(
            self.session,
            organization_id=self.organization_id,
            role=self.principal.role,
            root_location_ids=self.principal.authorized_location_ids,
        )

    @property
    def organization_id(self) -> uuid.UUID:
        return self.principal.organization_id

    @property
    def user_id(self) -> uuid.UUID:
        return self.principal.user_id


def _raw_token(request: Request) -> str | None:
    header = request.headers.get("authorization")
    if header and header.lower().startswith("bearer "):
        return header[7:].strip()
    return request.cookies.get(ACCESS_COOKIE)


def _is_dev_auth_bypass() -> bool:
    return bool(settings.disable_auth and settings.environment == "development")


def _dev_bypass_identity() -> tuple[uuid.UUID, uuid.UUID]:
    """Resolve the default local-development user when DISABLE_AUTH=true."""
    with privileged_session() as lookup:
        user = lookup.execute(
            select(User)
            .where(User.is_active.is_(True), User.email == "ops@demo.roadguard.ai")
            .limit(1)
        ).scalar_one_or_none()
        if user is None:
            user = lookup.execute(
                select(User)
                .where(User.is_active.is_(True))
                .order_by(User.created_at)
                .limit(1)
            ).scalar_one_or_none()
        if user is None:
            raise AuthenticationError(
                "No active user found. Run scripts/seed_database.py or sign in."
            )
        return user.id, user.organization_id


def get_request_context(request: Request) -> Iterator[RequestContext]:
    """Authenticate, open a tenant-scoped session and yield it."""
    raw = _raw_token(request)
    dev_bypass = _is_dev_auth_bypass()
    organization_id: uuid.UUID | None = None
    user_id: uuid.UUID | None = None

    if raw and raw != "demo_session_token":
        try:
            payload = decode_token(raw, expected_type=ACCESS_TOKEN_TYPE)
            organization_id = uuid.UUID(str(payload["org"]))
            user_id = uuid.UUID(str(payload["sub"]))
        except AuthenticationError:
            if not dev_bypass:
                raise
        except (KeyError, ValueError) as exc:  # pragma: no cover - defensive
            if not dev_bypass:
                raise AuthenticationError("The supplied credential is not valid.") from exc

    if organization_id is None or user_id is None:
        if dev_bypass:
            user_id, organization_id = _dev_bypass_identity()
        else:
            raise AuthenticationError("Sign in to continue.")

    session = app_session_factory()()
    try:
        session.begin()
        apply_tenant_context(session, organization_id)
        user = session.get(User, user_id)
        if user is None or user.organization_id != organization_id or not user.is_active:
            raise AuthenticationError("Your session is no longer valid. Please sign in again.")

        scope_roots = user_root_location_ids(
            session, user_id=user.id, organization_id=user.organization_id
        )
        principal = Principal(
            user_id=user.id,
            organization_id=user.organization_id,
            role=user.role,
            email=user.email,
            full_name=user.full_name,
            department_id=user.department_id,
            permissions=all_permissions_for_roles([user.role]),
            authorized_location_ids=scope_roots,
        )
        context = RequestContext(
            session=session,
            principal=principal,
            request_id=getattr(request.state, "request_id", None),
        )
        request.state.auth = principal
        yield context
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


CurrentContext = Depends(get_request_context)
