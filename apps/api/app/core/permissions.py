"""Role → permission mapping and authorization helpers.

Permissions are explicit strings (see docs/05_API_SPEC.md §13). The frontend
uses the same strings only to hide controls; the backend remains authoritative.
"""

from __future__ import annotations

from enum import StrEnum


class Permission(StrEnum):
    LOCATION_READ = "location:read"
    LOCATION_MANAGE = "location:manage"
    CAMERA_READ = "camera:read"
    CAMERA_MANAGE = "camera:manage"
    CAMERA_RETIRE = "camera:retire"
    CAMERA_IMPORT = "camera:import"
    VIDEO_UPLOAD = "video:upload"
    VIDEO_READ = "video:read"
    VIDEO_PROCESS = "video:process"
    INCIDENT_READ = "incident:read"
    INCIDENT_REVIEW = "incident:review"
    INCIDENT_CREATE = "incident:create"
    ASSET_READ = "asset:read"
    ASSET_MANAGE = "asset:manage"
    CONTRACT_READ = "contract:read"
    CONTRACT_MANAGE = "contract:manage"
    CONTRACTOR_READ = "contractor:read"
    CONTRACTOR_MANAGE = "contractor:manage"
    DEPARTMENT_READ = "department:read"
    DEPARTMENT_MANAGE = "department:manage"
    INVESTIGATION_READ = "investigation:read"
    INVESTIGATION_CREATE = "investigation:create"
    INVESTIGATION_MANAGE = "investigation:manage"
    INVESTIGATION_ASSIGN = "investigation:assign"
    RECOMMENDATION_CREATE = "recommendation:create"
    RECOMMENDATION_REVIEW = "recommendation:review"
    WORK_ORDER_READ = "work_order:read"
    WORK_ORDER_CREATE = "work_order:create"
    WORK_ORDER_MANAGE = "work_order:manage"
    WORK_ORDER_COMPLETE = "work_order:complete"
    WORK_ORDER_VERIFY = "work_order:verify"
    USER_MANAGE = "user:manage"
    AUDIT_READ = "audit:read"
    ANALYTICS_READ = "analytics:read"
    ACCIDENT_READ = "accident:read"
    ACCIDENT_IMPORT = "accident:import"
    HOTSPOT_ANALYZE = "hotspot:analyze"
    EVIDENCE_READ = "evidence:read"
    EVIDENCE_UPLOAD = "evidence:upload"
    EVIDENCE_VERIFY = "evidence:verify"
    SYSTEM_ADMIN = "system:admin"


class Role(StrEnum):
    SUPER_ADMIN = "super_admin"
    PLATFORM_ADMIN = "platform_admin"
    MUNICIPAL_ADMIN = "municipal_admin"
    ORG_ADMIN = "org_admin"
    POLICE_ADMIN = "police_admin"
    CITY_ADMIN = "city_admin"
    DISTRICT_ADMIN = "district_admin"
    WARD_ADMIN = "ward_admin"
    EVIDENCE_REVIEWER = "evidence_reviewer"
    REVIEWER = "reviewer"
    DEPARTMENT_ENGINEER = "department_engineer"
    AUDITOR = "auditor"
    VIEWER = "viewer"


ALL_PERMISSIONS: frozenset[str] = frozenset(permission.value for permission in Permission)

_READ_ONLY: set[Permission] = {
    Permission.LOCATION_READ,
    Permission.CAMERA_READ,
    Permission.VIDEO_READ,
    Permission.INCIDENT_READ,
    Permission.ASSET_READ,
    Permission.CONTRACT_READ,
    Permission.CONTRACTOR_READ,
    Permission.DEPARTMENT_READ,
    Permission.INVESTIGATION_READ,
    Permission.WORK_ORDER_READ,
    Permission.ANALYTICS_READ,
    Permission.ACCIDENT_READ,
    Permission.EVIDENCE_READ,
}

_JURISDICTION_ADMIN_PERMISSIONS: frozenset[str] = frozenset(
    {
        p.value
        for p in _READ_ONLY
        | {
            Permission.LOCATION_MANAGE,
            Permission.CAMERA_MANAGE,
            Permission.CAMERA_RETIRE,
            Permission.CAMERA_IMPORT,
            Permission.VIDEO_UPLOAD,
            Permission.VIDEO_PROCESS,
            Permission.EVIDENCE_UPLOAD,
            Permission.EVIDENCE_VERIFY,
            Permission.INCIDENT_REVIEW,
            Permission.INCIDENT_CREATE,
            Permission.ASSET_MANAGE,
            Permission.HOTSPOT_ANALYZE,
            Permission.AUDIT_READ,
        }
    }
)

_REVIEWER_PERMISSIONS: frozenset[str] = frozenset(
    {
        p.value
        for p in _READ_ONLY
        | {
            Permission.INCIDENT_REVIEW,
            Permission.INCIDENT_CREATE,
            Permission.EVIDENCE_UPLOAD,
            Permission.EVIDENCE_VERIFY,
            Permission.INVESTIGATION_CREATE,
            Permission.INVESTIGATION_MANAGE,
            Permission.RECOMMENDATION_CREATE,
            Permission.RECOMMENDATION_REVIEW,
            Permission.WORK_ORDER_CREATE,
            Permission.WORK_ORDER_VERIFY,
            Permission.VIDEO_UPLOAD,
        }
    }
)

ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    Role.SUPER_ADMIN: ALL_PERMISSIONS,
    Role.PLATFORM_ADMIN: ALL_PERMISSIONS,
    Role.MUNICIPAL_ADMIN: ALL_PERMISSIONS - {Permission.SYSTEM_ADMIN},
    Role.ORG_ADMIN: ALL_PERMISSIONS - {Permission.SYSTEM_ADMIN},
    Role.POLICE_ADMIN: frozenset(
        {
            p.value
            for p in _READ_ONLY
            | {
                Permission.LOCATION_MANAGE,
                Permission.CAMERA_MANAGE,
                Permission.CAMERA_RETIRE,
                Permission.CAMERA_IMPORT,
                Permission.VIDEO_UPLOAD,
                Permission.VIDEO_PROCESS,
                Permission.EVIDENCE_UPLOAD,
                Permission.EVIDENCE_VERIFY,
                Permission.INCIDENT_REVIEW,
                Permission.INCIDENT_CREATE,
                Permission.INVESTIGATION_CREATE,
                Permission.INVESTIGATION_MANAGE,
                Permission.INVESTIGATION_ASSIGN,
                Permission.RECOMMENDATION_CREATE,
                Permission.RECOMMENDATION_REVIEW,
                Permission.WORK_ORDER_CREATE,
                Permission.WORK_ORDER_MANAGE,
                Permission.WORK_ORDER_VERIFY,
                Permission.AUDIT_READ,
                Permission.HOTSPOT_ANALYZE,
                Permission.ACCIDENT_IMPORT,
            }
        }
    ),
    Role.CITY_ADMIN: _JURISDICTION_ADMIN_PERMISSIONS,
    Role.DISTRICT_ADMIN: _JURISDICTION_ADMIN_PERMISSIONS,
    Role.WARD_ADMIN: _JURISDICTION_ADMIN_PERMISSIONS,
    Role.EVIDENCE_REVIEWER: _REVIEWER_PERMISSIONS,
    Role.REVIEWER: _REVIEWER_PERMISSIONS,
    Role.DEPARTMENT_ENGINEER: frozenset(
        {
            p.value
            for p in {
                Permission.LOCATION_READ,
                Permission.ASSET_READ,
                Permission.CONTRACT_READ,
                Permission.CONTRACTOR_READ,
                Permission.DEPARTMENT_READ,
                Permission.INVESTIGATION_READ,
                Permission.INCIDENT_READ,
                Permission.VIDEO_READ,
                Permission.WORK_ORDER_READ,
                Permission.WORK_ORDER_MANAGE,
                Permission.WORK_ORDER_COMPLETE,
                Permission.ANALYTICS_READ,
                Permission.EVIDENCE_READ,
                Permission.EVIDENCE_UPLOAD,
            }
        }
    ),
    Role.AUDITOR: frozenset({p.value for p in _READ_ONLY} | {Permission.AUDIT_READ}),
    Role.VIEWER: frozenset({p.value for p in _READ_ONLY}),
}

SCOPED_JURISDICTION_ROLES: frozenset[str] = frozenset(
    {Role.CITY_ADMIN.value, Role.DISTRICT_ADMIN.value, Role.WARD_ADMIN.value}
)


def permissions_for_role(role: str) -> frozenset[str]:
    return ROLE_PERMISSIONS.get(role, frozenset())


def role_has_permission(role: str, permission: str | Permission) -> bool:
    value = permission.value if isinstance(permission, Permission) else permission
    return value in permissions_for_role(role)


def all_permissions_for_roles(roles: list[str]) -> frozenset[str]:
    granted: set[str] = set()
    for role in roles:
        granted |= permissions_for_role(role)
    return frozenset(granted)
