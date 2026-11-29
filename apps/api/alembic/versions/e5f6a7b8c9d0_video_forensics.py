"""Video authenticity, forensic analysis reports, verification checks and review log.

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-11-29 05:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "e5f6a7b8c9d0"
down_revision = "d4e5f6a7b8c9"
branch_labels = None
depends_on = None

NEW_TENANT_TABLES = [
    "video_forensics_reports",
    "video_verification_results",
    "video_review_history",
]


def upgrade() -> None:
    op.execute("SET lock_timeout = '5s'")
    app_role = op.get_context().config.get_main_option("roadguard_app_role") or "roadguard_app"

    # --- 1. Extend videos table with incident/location/upload provenance ---
    op.add_column("videos", sa.Column("incident_id", sa.UUID(), nullable=True))
    op.add_column("videos", sa.Column("incident_category", sa.String(length=80), nullable=True))
    op.add_column(
        "videos",
        sa.Column(
            "upload_source",
            sa.String(length=64),
            nullable=False,
            server_default=sa.text("'user_upload'"),
        ),
    )
    op.add_column("videos", sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("videos", sa.Column("reported_latitude", sa.Float(), nullable=True))
    op.add_column("videos", sa.Column("reported_longitude", sa.Float(), nullable=True))
    op.add_column(
        "videos", sa.Column("reported_location_label", sa.String(length=300), nullable=True)
    )
    op.add_column(
        "videos", sa.Column("reported_incident_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_foreign_key(
        "fk_videos_incident_tenant",
        "videos",
        "incidents",
        ["incident_id", "organization_id"],
        ["id", "organization_id"],
        ondelete="SET NULL",
    )
    op.create_index(op.f("ix_videos_incident_id"), "videos", ["incident_id"])
    op.create_index(
        "ix_videos_checksum_sha256", "videos", ["organization_id", "checksum_sha256"]
    )

    # --- 2. video_forensics_reports -----------------------------------------
    op.create_table(
        "video_forensics_reports",
        sa.Column("video_id", sa.UUID(), nullable=False),
        sa.Column("ai_job_id", sa.UUID(), nullable=True),
        sa.Column(
            "job_status",
            sa.String(length=64),
            nullable=False,
            server_default=sa.text("'queued'"),
        ),
        sa.Column("job_progress", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("analysis_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("analysis_completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_details", sa.String(length=1000), nullable=True),
        sa.Column(
            "analysis_version",
            sa.String(length=64),
            nullable=False,
            server_default=sa.text("'1.0.0'"),
        ),
        sa.Column(
            "overall_status",
            sa.String(length=64),
            nullable=False,
            server_default=sa.text("'human_review_required'"),
        ),
        sa.Column(
            "ffprobe_metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("original_sha256", sa.String(length=64), nullable=True),
        sa.Column("video_fingerprint", sa.String(length=128), nullable=True),
        sa.Column(
            "frame_phashes",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("audio_fingerprint", sa.String(length=128), nullable=True),
        sa.Column(
            "duplicate_match_kind",
            sa.String(length=64),
            nullable=False,
            server_default=sa.text("'insufficient_comparison_data'"),
        ),
        sa.Column("exact_duplicate_video_id", sa.UUID(), nullable=True),
        sa.Column(
            "similar_videos",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "c2pa_state",
            sa.String(length=64),
            nullable=False,
            server_default=sa.text("'NOT_PRESENT'"),
        ),
        sa.Column(
            "c2pa_details",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("reported_latitude", sa.Float(), nullable=True),
        sa.Column("reported_longitude", sa.Float(), nullable=True),
        sa.Column("reported_location_label", sa.String(length=300), nullable=True),
        sa.Column("reported_incident_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("extracted_gps_latitude", sa.Float(), nullable=True),
        sa.Column("extracted_gps_longitude", sa.Float(), nullable=True),
        sa.Column("extracted_creation_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("timestamp_delta_seconds", sa.Float(), nullable=True),
        sa.Column("location_delta_meters", sa.Float(), nullable=True),
        sa.Column("camera_id", sa.UUID(), nullable=True),
        sa.Column("camera_serial_snapshot", sa.String(length=64), nullable=True),
        sa.Column(
            "camera_location_snapshot",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column(
            "camera_health_snapshot",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column(
            "extracted_frames",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "limitations",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("human_verdict", sa.String(length=64), nullable=True),
        sa.Column("human_verdict_by", sa.UUID(), nullable=True),
        sa.Column("human_verdict_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("human_verdict_notes", sa.String(length=2000), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_video_forensics_reports_organization_id_organizations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["video_id", "organization_id"],
            ["videos.id", "videos.organization_id"],
            name="fk_vfr_video_tenant",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["ai_job_id", "organization_id"],
            ["ai_jobs.id", "ai_jobs.organization_id"],
            name="fk_vfr_ai_job_tenant",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["camera_id", "organization_id"],
            ["cameras.id", "cameras.organization_id"],
            name="fk_vfr_camera_tenant",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_video_forensics_reports")),
        sa.UniqueConstraint("id", "organization_id", name="uq_vfr_id_organization_id"),
        sa.UniqueConstraint("video_id", "organization_id", name="uq_vfr_video_organization"),
    )
    op.create_index(op.f("ix_video_forensics_reports_video_id"), "video_forensics_reports", ["video_id"])
    op.create_index(op.f("ix_video_forensics_reports_ai_job_id"), "video_forensics_reports", ["ai_job_id"])
    op.create_index(
        op.f("ix_video_forensics_reports_organization_id"),
        "video_forensics_reports",
        ["organization_id"],
    )
    op.create_index("ix_vfr_org_status", "video_forensics_reports", ["organization_id", "overall_status"])
    op.create_index(
        "ix_vfr_video_fingerprint", "video_forensics_reports", ["organization_id", "video_fingerprint"]
    )

    # --- 3. video_verification_results --------------------------------------
    op.create_table(
        "video_verification_results",
        sa.Column("report_id", sa.UUID(), nullable=False),
        sa.Column("video_id", sa.UUID(), nullable=False),
        sa.Column("check_type", sa.String(length=80), nullable=False),
        sa.Column("result", sa.String(length=64), nullable=False),
        sa.Column("explanation", sa.String(length=2000), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("model_version", sa.String(length=160), nullable=True),
        sa.Column(
            "relevant_timestamps",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "supporting_data",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "limitations",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_video_verification_results_organization_id_organizations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["report_id", "organization_id"],
            ["video_forensics_reports.id", "video_forensics_reports.organization_id"],
            name="fk_vvr_report_tenant",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["video_id", "organization_id"],
            ["videos.id", "videos.organization_id"],
            name="fk_vvr_video_tenant",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_video_verification_results")),
    )
    op.create_index("ix_vvr_report_id", "video_verification_results", ["report_id"])
    op.create_index("ix_vvr_video_check", "video_verification_results", ["video_id", "check_type"])
    op.create_index(
        op.f("ix_video_verification_results_organization_id"),
        "video_verification_results",
        ["organization_id"],
    )

    # --- 4. video_review_history --------------------------------------------
    op.create_table(
        "video_review_history",
        sa.Column("report_id", sa.UUID(), nullable=False),
        sa.Column("video_id", sa.UUID(), nullable=False),
        sa.Column("reviewer_id", sa.UUID(), nullable=False),
        sa.Column("decision", sa.String(length=64), nullable=False),
        sa.Column("notes", sa.String(length=2000), nullable=False),
        sa.Column(
            "reviewed_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_video_review_history_organization_id_organizations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["report_id", "organization_id"],
            ["video_forensics_reports.id", "video_forensics_reports.organization_id"],
            name="fk_vrh_report_tenant",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["video_id", "organization_id"],
            ["videos.id", "videos.organization_id"],
            name="fk_vrh_video_tenant",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["reviewer_id", "organization_id"],
            ["users.id", "users.organization_id"],
            name="fk_vrh_reviewer_tenant",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_video_review_history")),
    )
    op.create_index(
        "ix_vrh_video_reviewed",
        "video_review_history",
        ["video_id", sa.literal_column("reviewed_at DESC")],
    )
    op.create_index(
        op.f("ix_video_review_history_organization_id"),
        "video_review_history",
        ["organization_id"],
    )

    # --- 5. Enforce RLS + Grants on all new tenant tables -------------------
    for table in NEW_TENANT_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"""
            CREATE POLICY tenant_isolation ON {table}
            USING (organization_id = nullif(current_setting('app.current_organization_id', true), '')::uuid)
            WITH CHECK (organization_id = nullif(current_setting('app.current_organization_id', true), '')::uuid)
            """
        )
        op.execute(
            f"""
            DO $$
            BEGIN
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{app_role}') THEN
                    EXECUTE format(
                        'GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE %I TO %I',
                        '{table}', '{app_role}'
                    );
                END IF;
            END
            $$
            """
        )


def downgrade() -> None:
    op.execute("SET lock_timeout = '5s'")
    for table in reversed(NEW_TENANT_TABLES):
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")

    op.drop_table("video_review_history")
    op.drop_table("video_verification_results")
    op.drop_table("video_forensics_reports")

    op.drop_index("ix_videos_checksum_sha256", table_name="videos")
    op.drop_index(op.f("ix_videos_incident_id"), table_name="videos")
    op.drop_constraint("fk_videos_incident_tenant", "videos", type_="foreignkey")
    for col in (
        "reported_incident_at",
        "reported_location_label",
        "reported_longitude",
        "reported_latitude",
        "uploaded_at",
        "upload_source",
        "incident_category",
        "incident_id",
    ):
        op.drop_column("videos", col)
