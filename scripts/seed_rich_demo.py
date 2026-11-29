"""Idempotent script to enrich the DEMO tenant with broad realistic safety data.

Adds Bhubaneswar demonstration cameras, assets, historical accident records,
candidate & confirmed incidents, investigations, work orders, and imports the
local CARLA sample clip ``vdos/Town04_rear-end_clear_00.mp4`` (if present) into
object storage with honest imported provenance.

All records are synthetic/imported and labelled ``DEMO``. Safe to re-run.

Usage (inside the Compose stack)::

    docker compose run --rm --no-deps \\
      -v ./scripts:/app/scripts:ro -v ./vdos:/app/vdos:ro \\
      api python /app/scripts/seed_rich_demo.py
"""

from __future__ import annotations

import hashlib
import os
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "apps" / "api"))

from app.core.config import settings  # noqa: E402
from app.db.session import privileged_session  # noqa: E402
from app.models import (  # noqa: E402
    AccidentRecord,
    AccidentVerificationStatus,
    Asset,
    AssetType,
    Camera,
    CameraConnectionStatus,
    CameraSourceType,
    ConditionStatus,
    Contract,
    ContractAsset,
    Department,
    Evidence,
    EvidenceType,
    Incident,
    IncidentSourceKind,
    IncidentType,
    Investigation,
    InvestigationStatus,
    LocationQuality,
    Organization,
    Priority,
    ReviewStatus,
    Severity,
    User,
    Video,
    VideoSourceType,
    VideoStatus,
    WorkOrder,
    WorkOrderStatus,
)
from app.services.storage import build_storage_key, get_storage  # noqa: E402
from geoalchemy2.elements import WKTElement  # noqa: E402
from sqlalchemy import select  # noqa: E402

NAMESPACE = uuid.UUID("9a4c2d10-7b31-4e8a-91d2-00c04fc964ff")
CARLA_SAMPLE = REPO_ROOT / "vdos" / "Town04_rear-end_clear_00.mp4"


def stable_id(key: str) -> uuid.UUID:
    return uuid.uuid5(NAMESPACE, f"rich-demo:{key}")


def point(latitude: float, longitude: float) -> WKTElement:
    return WKTElement(f"POINT({longitude} {latitude})", srid=4326)


def upsert(session, model, key: str, values: dict) -> object:  # noqa: ANN001
    identifier = stable_id(key)
    existing = session.get(model, identifier)
    if existing is None:
        instance = model(id=identifier, **values)
        session.add(instance)
        return instance
    for field, value in values.items():
        setattr(existing, field, value)
    return existing


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def probe_video(path: Path) -> dict | None:
    try:
        import cv2
    except Exception:
        return None
    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        capture.release()
        return None
    fps = float(capture.get(cv2.CAP_PROP_FPS) or 0)
    frames = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
    height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
    capture.release()
    return {
        "width": width or 1280,
        "height": height or 720,
        "frame_rate": round(fps, 3) if fps else 25.0,
        "duration_seconds": round(frames / fps, 3) if fps and frames else 10.0,
    }


def seed() -> None:
    now = datetime.now(UTC)

    with privileged_session() as session:
        org = session.execute(
            select(Organization).where(Organization.slug == "demo-city")
        ).scalar_one_or_none()
        if org is None:
            raise SystemExit("Organization 'demo-city' not found. Run scripts/seed_database.py first.")

        users = {
            row.email: row
            for row in session.execute(select(User).where(User.organization_id == org.id)).scalars()
        }
        ops_user = users["ops@demo.roadguard.ai"]
        reviewer_user = users.get("reviewer@demo.roadguard.ai", ops_user)
        engineer_user = users.get("engineer@demo.roadguard.ai", ops_user)

        depts = {
            row.department_type: row
            for row in session.execute(
                select(Department).where(Department.organization_id == org.id)
            ).scalars()
        }
        roads_dept = depts.get("roads") or next(iter(depts.values()))
        traffic_dept = depts.get("traffic") or roads_dept

        contract_active = session.execute(
            select(Contract).where(
                Contract.organization_id == org.id,
                Contract.contract_number == "DEMO-CON-001",
            )
        ).scalar_one_or_none()

        # 1. Additional Bhubaneswar Cameras (bringing total to 9 in demo-city, 6 online)
        camera_specs = [
            ("DEMO-CAM-004", "DEMO Master Canteen Square", "Primary 4-way junction feed near railway approach.", 20.2689, 85.8435, CameraSourceType.RTSP, CameraConnectionStatus.ONLINE),
            ("DEMO-CAM-005", "DEMO Jaydev Vihar Crossing", "NH-16 service road merge and signalised crossing.", 20.2994, 85.8189, CameraSourceType.RTSP, CameraConnectionStatus.ONLINE),
            ("DEMO-CAM-006", "DEMO Vani Vihar Flyover Ramp", "High-density arterial ramp and bus bay corridor.", 20.2952, 85.8421, CameraSourceType.RTSP, CameraConnectionStatus.ONLINE),
            ("DEMO-CAM-007", "DEMO Acharya Vihar Square", "Signalised urban intersection south of flyover.", 20.2974, 85.8325, CameraSourceType.RTSP, CameraConnectionStatus.ONLINE),
            ("DEMO-CAM-008", "DEMO Khandagiri Square", "Heavy-vehicle highway approach corridor.", 20.2569, 85.7792, CameraSourceType.RTSP, CameraConnectionStatus.ONLINE),
            ("DEMO-CAM-009", "DEMO Rasulgarh Square Replay", "Simulated replay node for corridor analytics.", 20.2908, 85.8624, CameraSourceType.DEMO_REPLAY, CameraConnectionStatus.SIMULATED),
        ]
        cameras: dict[str, Camera] = {}
        for code, name, desc, lat, lng, src_type, conn_status in camera_specs:
            cameras[code] = upsert(
                session,
                Camera,
                f"camera:{code}",
                {
                    "organization_id": org.id,
                    "camera_code": code,
                    "name": name,
                    "description": desc,
                    "location": point(lat, lng),
                    "latitude": lat,
                    "longitude": lng,
                    "location_quality": LocationQuality.SURVEYED,
                    "source_type": src_type,
                    "connection_status": conn_status,
                    "last_seen_at": now - timedelta(minutes=2),
                    "is_enabled": True,
                    "is_demo": True,
                },
            )
        session.flush()

        # 2. Additional Municipal Infrastructure Assets
        asset_specs = [
            ("DEMO-AST-007", "DEMO Master Canteen Signal Gantry", AssetType.TRAFFIC_SIGNAL, traffic_dept.id, 20.2689, 85.8435, ConditionStatus.FAIR, "Master Canteen Square"),
            ("DEMO-AST-008", "DEMO Master Canteen East Zebra Crossing", AssetType.PEDESTRIAN_CROSSING, roads_dept.id, 20.2692, 85.8441, ConditionStatus.POOR, "Master Canteen East Approach"),
            ("DEMO-AST-009", "DEMO Jaydev Vihar Service Merge Segment", AssetType.ROAD_SEGMENT, roads_dept.id, 20.2994, 85.8189, ConditionStatus.POOR, "Jaydev Vihar NH-16 Merge"),
            ("DEMO-AST-010", "DEMO Vani Vihar High-Mast Light", AssetType.STREET_LIGHT, roads_dept.id, 20.2952, 85.8421, ConditionStatus.GOOD, "Vani Vihar Flyover Ramp"),
            ("DEMO-AST-011", "DEMO Acharya Vihar Warning Signage", AssetType.ROAD_SIGN, traffic_dept.id, 20.2974, 85.8325, ConditionStatus.FAIR, "Acharya Vihar Square"),
            ("DEMO-AST-012", "DEMO Khandagiri Median Barrier Segment", AssetType.ROAD_SEGMENT, roads_dept.id, 20.2569, 85.7792, ConditionStatus.POOR, "Khandagiri NH-16 Corridor"),
        ]
        for code, name, atype, dept_id, lat, lng, cond, addr in asset_specs:
            asset = upsert(
                session,
                Asset,
                f"asset:{code}",
                {
                    "organization_id": org.id,
                    "department_id": dept_id,
                    "asset_code": code,
                    "name": name,
                    "asset_type": atype,
                    "address": f"DEMO {addr}, Bhubaneswar",
                    "location": point(lat, lng),
                    "latitude": lat,
                    "longitude": lng,
                    "location_quality": LocationQuality.SURVEYED,
                    "condition_status": cond,
                    "source_reference": f"DEMO-ASSET-REG-2026-{code[-3:]}",
                    "last_inspected_at": now - timedelta(days=12),
                    "is_demo": True,
                },
            )
            session.flush()
            if contract_active is not None:
                upsert(
                    session,
                    ContractAsset,
                    f"contract-asset:{code}",
                    {
                        "organization_id": org.id,
                        "contract_id": contract_active.id,
                        "asset_id": asset.id,
                        "scope_notes": "Synthetic corridor maintenance coverage.",
                    },
                )
        session.flush()

        # 3. Additional Historical Accident Records across Bhubaneswar hotspots
        accident_specs = [
            ("DEMO-ACC-0009", 20.2689, 85.8435, "rear_end", "major", "DEMO Master Canteen Square", AccidentVerificationStatus.VERIFIED, 18),
            ("DEMO-ACC-0010", 20.2693, 85.8439, "pedestrian_strike", "serious", "DEMO Master Canteen Square", AccidentVerificationStatus.VERIFIED, 34),
            ("DEMO-ACC-0011", 20.2686, 85.8432, "side_impact", "minor", "DEMO Master Canteen Square", AccidentVerificationStatus.VERIFIED, 52),
            ("DEMO-ACC-0012", 20.2994, 85.8189, "side_impact", "serious", "DEMO Jaydev Vihar Crossing", AccidentVerificationStatus.VERIFIED, 14),
            ("DEMO-ACC-0013", 20.2997, 85.8193, "rear_end", "major", "DEMO Jaydev Vihar Crossing", AccidentVerificationStatus.VERIFIED, 29),
            ("DEMO-ACC-0014", 20.2991, 85.8186, "sideswipe", "minor", "DEMO Jaydev Vihar Crossing", AccidentVerificationStatus.UNVERIFIED, 61),
            ("DEMO-ACC-0015", 20.2952, 85.8421, "rear_end", "major", "DEMO Vani Vihar Flyover Ramp", AccidentVerificationStatus.VERIFIED, 9),
            ("DEMO-ACC-0016", 20.2955, 85.8425, "overturn", "serious", "DEMO Vani Vihar Flyover Ramp", AccidentVerificationStatus.VERIFIED, 44),
            ("DEMO-ACC-0017", 20.2974, 85.8325, "pedestrian_strike", "serious", "DEMO Acharya Vihar Square", AccidentVerificationStatus.VERIFIED, 22),
            ("DEMO-ACC-0018", 20.2977, 85.8328, "rear_end", "minor", "DEMO Acharya Vihar Square", AccidentVerificationStatus.VERIFIED, 47),
            ("DEMO-ACC-0019", 20.2569, 85.7792, "head_on", "major", "DEMO Khandagiri Square", AccidentVerificationStatus.VERIFIED, 11),
            ("DEMO-ACC-0020", 20.2572, 85.7796, "rear_end", "serious", "DEMO Khandagiri Square", AccidentVerificationStatus.VERIFIED, 39),
            ("DEMO-ACC-0021", 20.2962, 85.8247, "sideswipe", "minor", "DEMO Janpath Junction", AccidentVerificationStatus.VERIFIED, 6),
            ("DEMO-ACC-0022", 20.3013, 85.8305, "pedestrian_strike", "serious", "DEMO Ring Road Sector 4", AccidentVerificationStatus.VERIFIED, 16),
        ]
        for ref, lat, lng, atype, sev, road, vstatus, days_ago in accident_specs:
            t = now - timedelta(days=days_ago, hours=days_ago % 12)
            upsert(
                session,
                AccidentRecord,
                f"accident:{ref}",
                {
                    "organization_id": org.id,
                    "external_reference": ref,
                    "source_name": "DEMO Synthetic Accident Register (fictional)",
                    "source_reference": f"DEMO-REG-2026-{ref[-4:]}",
                    "location": point(lat, lng),
                    "latitude": lat,
                    "longitude": lng,
                    "location_quality": LocationQuality.APPROXIMATE,
                    "accident_time": t,
                    "accident_date": t.date(),
                    "accident_type": atype,
                    "severity": sev,
                    "road_name": road,
                    "verification_status": vstatus,
                    "is_demo": True,
                },
            )
        session.flush()

        # 4. Rich AI Candidate & Confirmed Incidents across Bhubaneswar cameras
        incident_specs = [
            (
                "inc-01", "DEMO-CAM-004", 20.2689, 85.8435,
                IncidentType.PEDESTRIAN_VEHICLE_CONFLICT_CANDIDATE, IncidentSourceKind.AI_CANDIDATE,
                Severity.HIGH, 0.89, ReviewStatus.PENDING, 0.4,
                "DEMO candidate: pedestrian crossing east approach intersected turning bus trajectory (requires human verification).",
                ["pedestrian_zone_overlap", "trajectory_convergence"],
            ),
            (
                "inc-02", "DEMO-CAM-005", 20.2994, 85.8189,
                IncidentType.NEAR_MISS_CANDIDATE, IncidentSourceKind.AI_CANDIDATE,
                Severity.HIGH, 0.84, ReviewStatus.PENDING, 1.2,
                "DEMO candidate: two-wheeler and SUV converged on NH-16 service merge ramp.",
                ["bounding_box_proximity_threshold", "rapid_iou_overlap"],
            ),
            (
                "inc-03", "DEMO-CAM-006", 20.2952, 85.8421,
                IncidentType.COLLISION_CANDIDATE, IncidentSourceKind.AI_CANDIDATE,
                Severity.HIGH, 0.91, ReviewStatus.PENDING, 2.5,
                "DEMO candidate: abrupt trajectory halt and box overlap on Vani Vihar ramp; human review required.",
                ["abrupt_motion_stop", "multi_frame_overlap"],
            ),
            (
                "inc-04", "DEMO-CAM-007", 20.2974, 85.8325,
                IncidentType.SIGNAL_LINE_CROSSING_CANDIDATE, IncidentSourceKind.AI_CANDIDATE,
                Severity.MEDIUM, 0.78, ReviewStatus.PENDING, 3.8,
                "DEMO candidate: tracked heavy vehicle crossed stop-bar ROI during red-phase window.",
                ["roi_stop_line_crossing"],
            ),
            (
                "inc-05", "DEMO-CAM-008", 20.2569, 85.7792,
                IncidentType.WRONG_WAY_CANDIDATE, IncidentSourceKind.AI_CANDIDATE,
                Severity.HIGH, 0.86, ReviewStatus.PENDING, 5.1,
                "DEMO candidate: tracked motorcycle moved counter to configured lane flow vector.",
                ["lane_vector_reversal"],
            ),
            (
                "inc-06", "DEMO-CAM-004", 20.2691, 85.8437,
                IncidentType.RAPID_MOTION_CHANGE_CANDIDATE, IncidentSourceKind.AI_CANDIDATE,
                Severity.LOW, 0.64, ReviewStatus.PENDING, 7.5,
                "DEMO candidate: sudden relative deceleration pattern observed near bus bay.",
                ["pixel_displacement_drop"],
            ),
            (
                "inc-07", "DEMO-CAM-005", 20.2996, 85.8191,
                IncidentType.NEAR_MISS_CANDIDATE, IncidentSourceKind.AI_CANDIDATE,
                Severity.MEDIUM, 0.79, ReviewStatus.NEEDS_MORE_INFORMATION, 10.0,
                "DEMO candidate: merge conflict flagged at dusk; low visibility requires manual clip check.",
                ["low_contrast_advisory", "proximity_convergence"],
            ),
            (
                "inc-08", "DEMO-CAM-006", 20.2954, 85.8423,
                IncidentType.NEAR_MISS_CANDIDATE, IncidentSourceKind.AI_CANDIDATE,
                Severity.HIGH, 0.88, ReviewStatus.CONFIRMED, 14.0,
                "DEMO confirmed: close vehicle merge event verified by safety reviewer.",
                ["trajectory_convergence", "human_verified"],
            ),
            (
                "inc-09", "DEMO-CAM-007", 20.2975, 85.8327,
                IncidentType.PEDESTRIAN_VEHICLE_CONFLICT_CANDIDATE, IncidentSourceKind.AI_CANDIDATE,
                Severity.HIGH, 0.83, ReviewStatus.CONFIRMED, 20.0,
                "DEMO confirmed: faded crosswalk conflict verified for signage & repainting action.",
                ["pedestrian_zone_overlap", "human_verified"],
            ),
            (
                "inc-10", "DEMO-CAM-008", 20.2571, 85.7794,
                IncidentType.MANUAL_ROAD_HAZARD, IncidentSourceKind.MANUAL_OBSERVATION,
                Severity.MEDIUM, None, ReviewStatus.CONFIRMED, 26.0,
                "DEMO field observation: damaged median reflector and pothole on Khandagiri approach.",
                ["field_inspector_report"],
            ),
            (
                "inc-11", "DEMO-CAM-009", 20.2908, 85.8624,
                IncidentType.RAPID_MOTION_CHANGE_CANDIDATE, IncidentSourceKind.AI_CANDIDATE,
                Severity.LOW, 0.51, ReviewStatus.REJECTED_FALSE_POSITIVE, 32.0,
                "DEMO rejected candidate: cloud shadow caused transient false bounding-box shift.",
                ["shadow_artifact"],
            ),
        ]

        created_incidents: dict[str, Incident] = {}
        for key, cam_code, lat, lng, itype, skind, sev, score, rstatus, hours_ago, desc, reasons in incident_specs:
            cam = cameras[cam_code]
            evt_time = now - timedelta(hours=hours_ago)
            is_reviewed = rstatus != ReviewStatus.PENDING
            created_incidents[key] = upsert(
                session,
                Incident,
                f"incident:{key}",
                {
                    "organization_id": org.id,
                    "camera_id": cam.id,
                    "incident_type": itype,
                    "source_kind": skind,
                    "severity": sev,
                    "model_score": score,
                    "event_time": evt_time,
                    "start_offset_seconds": 2.0,
                    "end_offset_seconds": 7.5,
                    "location": point(lat, lng),
                    "latitude": lat,
                    "longitude": lng,
                    "location_quality": LocationQuality.SURVEYED,
                    "description": desc,
                    "review_status": rstatus,
                    "reviewed_by": reviewer_user.id if is_reviewed else None,
                    "reviewed_at": evt_time + timedelta(minutes=35) if is_reviewed else None,
                    "model_name": "synthetic-scene-colour-marker" if skind == IncidentSourceKind.AI_CANDIDATE else None,
                    "model_version": "1.0" if skind == IncidentSourceKind.AI_CANDIDATE else None,
                    "rule_name": "near_miss_v1" if skind == IncidentSourceKind.AI_CANDIDATE else None,
                    "rule_version": "1.0.0" if skind == IncidentSourceKind.AI_CANDIDATE else None,
                    "reason_codes": reasons,
                    "limitations": [
                        "DEMO synthetic observation for platform demonstration only.",
                        "Uncalibrated 2D camera view: speed is never estimated.",
                    ],
                    "is_demo": True,
                },
            )
        session.flush()

        # 5. Import vdos/Town04_rear-end_clear_00.mp4 if present in repo
        if CARLA_SAMPLE.is_file():
            storage = get_storage()
            raw_bytes = CARLA_SAMPLE.read_bytes()
            meta = probe_video(CARLA_SAMPLE) or {
                "width": 1280,
                "height": 720,
                "frame_rate": 25.0,
                "duration_seconds": 10.0,
            }
            vid_id = stable_id("video:carla-town04")
            storage_key = build_storage_key(str(org.id), "videos", str(vid_id), CARLA_SAMPLE.name)
            if not storage.stat(storage_key).exists:
                storage.put_bytes(storage_key, raw_bytes, "video/mp4")

            carla_video = upsert(
                session,
                Video,
                "video:carla-town04",
                {
                    "organization_id": org.id,
                    "camera_id": cameras["DEMO-CAM-004"].id,
                    "uploaded_by": ops_user.id,
                    "storage_key": storage_key,
                    "original_filename": CARLA_SAMPLE.name,
                    "content_type": "video/mp4",
                    "file_size_bytes": len(raw_bytes),
                    "checksum_sha256": sha256_bytes(raw_bytes),
                    "source_type": VideoSourceType.UPLOAD,
                    "recorded_at": now - timedelta(hours=1),
                    "duration_seconds": meta["duration_seconds"],
                    "width": meta["width"],
                    "height": meta["height"],
                    "frame_rate": meta["frame_rate"],
                    "status": VideoStatus.PROCESSED,
                    "retention_expires_at": now + timedelta(days=settings.video_retention_days),
                    "is_demo": True,
                },
            )
            session.flush()
            carla_inc = upsert(
                session,
                Incident,
                "incident:carla-town04",
                {
                    "organization_id": org.id,
                    "camera_id": cameras["DEMO-CAM-004"].id,
                    "video_id": carla_video.id,
                    "incident_type": IncidentType.COLLISION_CANDIDATE,
                    "source_kind": IncidentSourceKind.IMPORTED,
                    "severity": Severity.MEDIUM,
                    "model_score": None,
                    "event_time": now - timedelta(minutes=25),
                    "start_offset_seconds": 0.0,
                    "end_offset_seconds": meta["duration_seconds"],
                    "location": point(20.2689, 85.8435),
                    "latitude": 20.2689,
                    "longitude": 85.8435,
                    "location_quality": LocationQuality.SURVEYED,
                    "description": (
                        f"DEMO imported simulated CARLA clip ({CARLA_SAMPLE.name}, rear-end scenario, clear weather). "
                        "Human review required; category comes from clip metadata."
                    ),
                    "review_status": ReviewStatus.PENDING,
                    "reason_codes": ["imported_sample_corpus"],
                    "limitations": [
                        "Simulated CARLA environment; not real traffic footage.",
                        "Source kind is imported — category comes from filename, not AI inference.",
                    ],
                    "is_demo": True,
                },
            )
            session.flush()
            upsert(
                session,
                Evidence,
                "evidence:carla-town04",
                {
                    "organization_id": org.id,
                    "incident_id": carla_inc.id,
                    "storage_key": storage_key,
                    "evidence_type": EvidenceType.SOURCE_VIDEO,
                    "label": f"DEMO source video ({CARLA_SAMPLE.name})",
                    "content_type": "video/mp4",
                    "original_filename": CARLA_SAMPLE.name,
                    "file_size_bytes": len(raw_bytes),
                    "checksum_sha256": sha256_bytes(raw_bytes),
                    "created_by": ops_user.id,
                    "is_demo": True,
                },
            )
            session.flush()

        # 6. Investigations & Work Orders across workflow states
        inv_specs = [
            (
                "inv-02", "DEMO-INV-0002", created_incidents["inc-08"], roads_dept.id,
                "DEMO investigation: Vani Vihar ramp lane-merge geometry",
                InvestigationStatus.UNDER_REVIEW,
                ["DEMO: vehicle merge trajectories intersect within short weaving distance."],
                ["DEMO: evaluate chevron lane markings and ramp metering."],
                ["DEMO: site sight-distance measurement pending."],
            ),
            (
                "inv-03", "DEMO-INV-0003", created_incidents["inc-09"], traffic_dept.id,
                "DEMO investigation: Acharya Vihar pedestrian crossing visibility",
                InvestigationStatus.PENDING_FIELD_VERIFICATION,
                ["DEMO: confirmed pedestrian-vehicle conflict at faded east crosswalk."],
                ["DEMO: high-contrast thermoplastic zebra striping and pedestrian signal head check."],
                ["DEMO: contractor inspection report awaited."],
            ),
            (
                "inv-04", "DEMO-INV-0004", created_incidents["inc-10"], roads_dept.id,
                "DEMO investigation: Khandagiri approach median barrier repair",
                InvestigationStatus.CLOSED,
                ["DEMO: field report confirmed damaged reflective bollards and edge spalling."],
                ["DEMO: replace reflectors and patch shoulder."],
                [],
            ),
        ]
        invs: dict[str, Investigation] = {}
        for key, num, inc, dept_id, title, istatus, facts, hyps, missing in inv_specs:
            invs[key] = upsert(
                session,
                Investigation,
                f"investigation:{key}",
                {
                    "organization_id": org.id,
                    "case_number": num,
                    "incident_id": inc.id,
                    "assigned_department_id": dept_id,
                    "title": title,
                    "summary": "Synthetic investigation case created for workflow demonstration.",
                    "observed_facts": facts,
                    "hypotheses": hyps,
                    "missing_information": missing,
                    "status": istatus,
                    "opened_by": ops_user.id,
                    "closed_at": now - timedelta(days=1) if istatus == InvestigationStatus.CLOSED else None,
                    "is_demo": True,
                },
            )
        session.flush()

        wo_specs = [
            (
                "wo-02", "DEMO-WO-0002", invs["inv-02"], roads_dept.id,
                "DEMO work order: paint chevron markings on Vani Vihar ramp",
                WorkOrderStatus.ASSIGNED, Priority.HIGH, 5,
            ),
            (
                "wo-03", "DEMO-WO-0003", invs["inv-03"], traffic_dept.id,
                "DEMO work order: inspect signal timing & crosswalk beacons at Acharya Vihar",
                WorkOrderStatus.IN_PROGRESS, Priority.HIGH, 3,
            ),
            (
                "wo-04", "DEMO-WO-0004", invs["inv-03"], roads_dept.id,
                "DEMO work order: refresh thermoplastic pedestrian crosswalk lines",
                WorkOrderStatus.COMPLETED_PENDING_VERIFICATION, Priority.MEDIUM, -1,
            ),
            (
                "wo-05", "DEMO-WO-0005", invs["inv-04"], roads_dept.id,
                "DEMO work order: install replacement median reflectors at Khandagiri",
                WorkOrderStatus.VERIFIED, Priority.MEDIUM, -4,
            ),
        ]
        for key, num, inv, dept_id, title, wstatus, prio, due_offset_days in wo_specs:
            upsert(
                session,
                WorkOrder,
                f"work-order:{key}",
                {
                    "organization_id": org.id,
                    "work_order_number": num,
                    "investigation_id": inv.id,
                    "assigned_department_id": dept_id,
                    "assigned_to": engineer_user.id,
                    "title": title,
                    "description": "Synthetic municipal corrective-action work order (DEMO).",
                    "status": wstatus,
                    "priority": prio,
                    "due_date": (now + timedelta(days=due_offset_days)).date(),
                    "completed_at": now - timedelta(hours=6) if wstatus in (WorkOrderStatus.COMPLETED_PENDING_VERIFICATION, WorkOrderStatus.VERIFIED) else None,
                    "verified_at": now - timedelta(hours=2) if wstatus == WorkOrderStatus.VERIFIED else None,
                    "created_by": ops_user.id,
                    "is_demo": True,
                },
            )
        session.flush()

    print("Rich DEMO seed complete.")


if __name__ == "__main__":
    seed()
