"""Geographic camera registry, serial sequences, relocation history, CSV imports & evidence verification.

Revision ID: d4e5f6a7b8c9
Revises: c9d1e2f3a4b5
Create Date: 2026-11-29 04:00:00.000000+00:00
"""

from __future__ import annotations

import geoalchemy2
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "d4e5f6a7b8c9"
down_revision = "c9d1e2f3a4b5"
branch_labels = None
depends_on = None

NEW_TENANT_TABLES = [
    "locations",
    "user_jurisdiction_scopes",
    "camera_sequence_registry",
    "camera_location_history",
    "camera_connection_logs",
    "camera_inventory_imports",
    "evidence_verification_checks",
    "evidence_review_history",
]


def upgrade() -> None:
    op.execute("SET lock_timeout = '5s'")
    connection = op.get_bind()
    app_role = op.get_context().config.get_main_option("roadguard_app_role") or "roadguard_app"

    # --- 1. locations -------------------------------------------------------
    op.create_table(
        "locations",
        sa.Column("parent_location_id", sa.UUID(), nullable=True),
        sa.Column("location_level", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("canonical_code", sa.String(length=32), nullable=False),
        sa.Column("location_code_key", sa.String(length=256), nullable=False),
        sa.Column("country_code", sa.String(length=16), nullable=True),
        sa.Column("state_code", sa.String(length=16), nullable=True),
        sa.Column("district_code", sa.String(length=24), nullable=True),
        sa.Column("city_code", sa.String(length=24), nullable=True),
        sa.Column("zone_code", sa.String(length=24), nullable=True),
        sa.Column("ward_code", sa.String(length=24), nullable=True),
        sa.Column("locality_code", sa.String(length=24), nullable=True),
        sa.Column("municipal_corporation", sa.String(length=200), nullable=True),
        sa.Column("full_path", sa.String(length=600), nullable=True),
        sa.Column(
            "boundary_geometry",
            geoalchemy2.types.Geometry(
                geometry_type="GEOMETRY",
                srid=4326,
                dimension=2,
                spatial_index=False,
                from_text="ST_GeomFromEWKT",
                name="geometry",
            ),
            nullable=True,
        ),
        sa.Column("centroid_latitude", sa.Float(), nullable=True),
        sa.Column("centroid_longitude", sa.Float(), nullable=True),
        sa.Column("official_source", sa.String(length=255), nullable=True),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "coverage_status",
            sa.String(length=64),
            nullable=False,
            server_default=sa.text("'unknown'"),
        ),
        sa.Column("inventory_last_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_demo", sa.Boolean(), nullable=False, server_default=sa.text("true")),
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
            name=op.f("fk_locations_organization_id_organizations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["parent_location_id", "organization_id"],
            ["locations.id", "locations.organization_id"],
            name="fk_locations_parent_tenant",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_locations")),
        sa.UniqueConstraint("id", "organization_id", name="uq_locations_id_organization_id"),
        sa.UniqueConstraint("organization_id", "location_code_key", name="uq_locations_org_code_key"),
    )
    op.create_index("ix_locations_boundary_gist", "locations", ["boundary_geometry"], postgresql_using="gist")
    op.create_index("ix_locations_org_level", "locations", ["organization_id", "location_level"])
    op.create_index("ix_locations_org_parent", "locations", ["organization_id", "parent_location_id"])
    op.create_index(
        "ix_locations_org_state_city", "locations", ["organization_id", "state_code", "city_code"]
    )
    op.create_index(op.f("ix_locations_organization_id"), "locations", ["organization_id"])
    op.create_index(op.f("ix_locations_parent_location_id"), "locations", ["parent_location_id"])

    # --- 2. user_jurisdiction_scopes ----------------------------------------
    op.create_table(
        "user_jurisdiction_scopes",
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("location_id", sa.UUID(), nullable=False),
        sa.Column("granted_by", sa.UUID(), nullable=True),
        sa.Column("notes", sa.String(length=500), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["location_id", "organization_id"],
            ["locations.id", "locations.organization_id"],
            name="fk_user_jurisdiction_location_tenant",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_user_jurisdiction_scopes_organization_id_organizations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["user_id", "organization_id"],
            ["users.id", "users.organization_id"],
            name="fk_user_jurisdiction_user_tenant",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_user_jurisdiction_scopes")),
        sa.UniqueConstraint("user_id", "location_id", name="uq_user_jurisdiction_user_location"),
    )
    op.create_index(
        "ix_user_jurisdiction_org_user", "user_jurisdiction_scopes", ["organization_id", "user_id"]
    )
    op.create_index(
        op.f("ix_user_jurisdiction_scopes_location_id"), "user_jurisdiction_scopes", ["location_id"]
    )
    op.create_index(
        op.f("ix_user_jurisdiction_scopes_organization_id"),
        "user_jurisdiction_scopes",
        ["organization_id"],
    )
    op.create_index(
        op.f("ix_user_jurisdiction_scopes_user_id"), "user_jurisdiction_scopes", ["user_id"]
    )

    # --- 3. extend cameras --------------------------------------------------
    camera_cols = [
        sa.Column("roadguard_serial", sa.String(length=64), nullable=True),
        sa.Column("manufacturer_serial", sa.String(length=120), nullable=True),
        sa.Column("manufacturer", sa.String(length=120), nullable=True),
        sa.Column("model", sa.String(length=120), nullable=True),
        sa.Column("camera_type", sa.String(length=64), nullable=False, server_default=sa.text("'other'")),
        sa.Column(
            "source_category",
            sa.String(length=64),
            nullable=False,
            server_default=sa.text("'municipal_government_cctv'"),
        ),
        sa.Column("ownership", sa.String(length=200), nullable=True),
        sa.Column("current_location_id", sa.UUID(), nullable=True),
        sa.Column("street_address", sa.String(length=400), nullable=True),
        sa.Column("gps_accuracy_meters", sa.Float(), nullable=True),
        sa.Column("encrypted_stream_config", sa.Text(), nullable=True),
        sa.Column(
            "ownership_authorized", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column("responsible_department_id", sa.UUID(), nullable=True),
        sa.Column("notes", sa.String(length=2000), nullable=True),
        sa.Column("frame_count", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("registered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("installed_at", sa.Date(), nullable=True),
        sa.Column("commissioned_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("retired_by", sa.UUID(), nullable=True),
        sa.Column("retirement_reason", sa.String(length=500), nullable=True),
    ]
    for col in camera_cols:
        op.add_column("cameras", col)

    op.create_foreign_key(
        "fk_cameras_current_location_tenant",
        "cameras",
        "locations",
        ["current_location_id", "organization_id"],
        ["id", "organization_id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_cameras_department_tenant",
        "cameras",
        "departments",
        ["responsible_department_id", "organization_id"],
        ["id", "organization_id"],
        ondelete="RESTRICT",
    )
    op.create_index("ix_cameras_current_location_id", "cameras", ["current_location_id"])
    op.create_index("ix_cameras_org_status", "cameras", ["organization_id", "connection_status"])
    op.create_index(op.f("ix_cameras_roadguard_serial"), "cameras", ["roadguard_serial"])
    op.create_index(op.f("ix_cameras_manufacturer_serial"), "cameras", ["manufacturer_serial"])

    # Strict uniqueness on non-null permanent RoadGuard serials & manufacturer serials
    op.execute(
        "CREATE UNIQUE INDEX ix_cameras_roadguard_serial_global_unique "
        "ON cameras (roadguard_serial) WHERE roadguard_serial IS NOT NULL"
    )
    op.execute(
        "CREATE UNIQUE INDEX ix_cameras_org_mfr_serial_unique "
        "ON cameras (organization_id, lower(trim(manufacturer_serial))) "
        "WHERE manufacturer_serial IS NOT NULL AND trim(manufacturer_serial) <> ''"
    )

    # --- 4. camera_sequence_registry ----------------------------------------
    op.create_table(
        "camera_sequence_registry",
        sa.Column("area_id", sa.UUID(), nullable=False),
        sa.Column("serial_prefix", sa.String(length=64), nullable=False),
        sa.Column("last_sequence", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["area_id", "organization_id"],
            ["locations.id", "locations.organization_id"],
            name="fk_camera_sequence_registry_area_tenant",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_camera_sequence_registry_organization_id_organizations"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_camera_sequence_registry")),
        sa.UniqueConstraint("area_id", name="uq_camera_sequence_registry_area_id"),
        sa.UniqueConstraint("organization_id", "serial_prefix", name="uq_camera_seq_org_prefix"),
    )
    op.create_index(
        op.f("ix_camera_sequence_registry_area_id"), "camera_sequence_registry", ["area_id"]
    )
    op.create_index(
        op.f("ix_camera_sequence_registry_organization_id"),
        "camera_sequence_registry",
        ["organization_id"],
    )

    # --- 5. camera_location_history -----------------------------------------
    op.create_table(
        "camera_location_history",
        sa.Column("camera_id", sa.UUID(), nullable=False),
        sa.Column("previous_location_id", sa.UUID(), nullable=True),
        sa.Column("new_location_id", sa.UUID(), nullable=True),
        sa.Column("previous_latitude", sa.Float(), nullable=True),
        sa.Column("previous_longitude", sa.Float(), nullable=True),
        sa.Column("new_latitude", sa.Float(), nullable=True),
        sa.Column("new_longitude", sa.Float(), nullable=True),
        sa.Column("effective_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("effective_to", sa.DateTime(timezone=True), nullable=True),
        sa.Column("changed_by", sa.UUID(), nullable=True),
        sa.Column("reason", sa.String(length=500), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["camera_id", "organization_id"],
            ["cameras.id", "cameras.organization_id"],
            name="fk_cam_loc_hist_camera_tenant",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["new_location_id", "organization_id"],
            ["locations.id", "locations.organization_id"],
            name="fk_cam_loc_hist_new_loc_tenant",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_camera_location_history_organization_id_organizations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["previous_location_id", "organization_id"],
            ["locations.id", "locations.organization_id"],
            name="fk_cam_loc_hist_prev_loc_tenant",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_camera_location_history")),
    )
    op.create_index(
        "ix_cam_loc_hist_camera_effective",
        "camera_location_history",
        ["camera_id", sa.literal_column("effective_from DESC")],
    )
    op.create_index(
        op.f("ix_camera_location_history_camera_id"), "camera_location_history", ["camera_id"]
    )
    op.create_index(
        op.f("ix_camera_location_history_organization_id"),
        "camera_location_history",
        ["organization_id"],
    )

    # --- 6. camera_connection_logs ------------------------------------------
    op.create_table(
        "camera_connection_logs",
        sa.Column("camera_id", sa.UUID(), nullable=False),
        sa.Column("test_status", sa.String(length=64), nullable=False),
        sa.Column("protocol", sa.String(length=40), nullable=True),
        sa.Column("tested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_frame_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("latency_ms", sa.Float(), nullable=True),
        sa.Column("error_code", sa.String(length=80), nullable=True),
        sa.Column("detail", sa.String(length=1000), nullable=True),
        sa.Column("tested_by", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["camera_id", "organization_id"],
            ["cameras.id", "cameras.organization_id"],
            name="fk_camera_connection_logs_camera_tenant",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_camera_connection_logs_organization_id_organizations"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_camera_connection_logs")),
    )
    op.create_index(
        "ix_camera_conn_logs_camera_tested",
        "camera_connection_logs",
        ["camera_id", sa.literal_column("tested_at DESC")],
    )
    op.create_index(
        "ix_camera_conn_logs_org_status",
        "camera_connection_logs",
        ["organization_id", "test_status", sa.literal_column("tested_at DESC")],
    )
    op.create_index(
        op.f("ix_camera_connection_logs_camera_id"), "camera_connection_logs", ["camera_id"]
    )
    op.create_index(
        op.f("ix_camera_connection_logs_organization_id"),
        "camera_connection_logs",
        ["organization_id"],
    )

    # --- 7. camera_inventory_imports ----------------------------------------
    op.create_table(
        "camera_inventory_imports",
        sa.Column("source", sa.String(length=200), nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("imported_by", sa.UUID(), nullable=False),
        sa.Column(
            "imported_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("total_rows", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("successful_rows", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("failed_rows", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("status", sa.String(length=40), nullable=False, server_default=sa.text("'completed'")),
        sa.Column(
            "summary",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "failed_rows_report",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["imported_by", "organization_id"],
            ["users.id", "users.organization_id"],
            name="fk_camera_imports_user_tenant",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_camera_inventory_imports_organization_id_organizations"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_camera_inventory_imports")),
    )
    op.create_index(
        "ix_camera_imports_org_imported_at",
        "camera_inventory_imports",
        ["organization_id", sa.literal_column("imported_at DESC")],
    )
    op.create_index(
        op.f("ix_camera_inventory_imports_organization_id"),
        "camera_inventory_imports",
        ["organization_id"],
    )

    # --- 8. extend incidents & evidence -------------------------------------
    op.add_column("incidents", sa.Column("incident_code", sa.String(length=64), nullable=True))
    op.create_index(op.f("ix_incidents_incident_code"), "incidents", ["incident_code"])

    evidence_cols = [
        sa.Column("evidence_code", sa.String(length=64), nullable=True),
        sa.Column("camera_id", sa.UUID(), nullable=True),
        sa.Column("camera_serial_snapshot", sa.String(length=64), nullable=True),
        sa.Column(
            "source_type",
            sa.String(length=64),
            nullable=False,
            server_default=sa.text("'cctv_frame'"),
        ),
        sa.Column("capture_method", sa.String(length=64), nullable=True),
        sa.Column("original_file_reference", sa.String(length=512), nullable=True),
        sa.Column("perceptual_hash", sa.String(length=64), nullable=True),
        sa.Column("stream_session_id", sa.UUID(), nullable=True),
        sa.Column("frame_number", sa.Integer(), nullable=True),
        sa.Column("frame_hash", sa.String(length=64), nullable=True),
        sa.Column("reported_latitude", sa.Float(), nullable=True),
        sa.Column("reported_longitude", sa.Float(), nullable=True),
        sa.Column("reported_incident_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("capture_latitude", sa.Float(), nullable=True),
        sa.Column("capture_longitude", sa.Float(), nullable=True),
        sa.Column("capture_accuracy_meters", sa.Float(), nullable=True),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("upload_latitude", sa.Float(), nullable=True),
        sa.Column("upload_longitude", sa.Float(), nullable=True),
        sa.Column("upload_accuracy_meters", sa.Float(), nullable=True),
        sa.Column("camera_latitude_snapshot", sa.Float(), nullable=True),
        sa.Column("camera_longitude_snapshot", sa.Float(), nullable=True),
        sa.Column(
            "metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "verification_status",
            sa.String(length=64),
            nullable=False,
            server_default=sa.text("'INSUFFICIENT_EVIDENCE'"),
        ),
        sa.Column("duplicate_of_evidence_id", sa.UUID(), nullable=True),
    ]
    for col in evidence_cols:
        op.add_column("evidence", col)

    op.create_foreign_key(
        "fk_evidence_camera_tenant",
        "evidence",
        "cameras",
        ["camera_id", "organization_id"],
        ["id", "organization_id"],
    )
    op.create_index("ix_evidence_camera_id", "evidence", ["camera_id"])
    op.create_index("ix_evidence_checksum_sha256", "evidence", ["organization_id", "checksum_sha256"])
    op.create_index("ix_evidence_perceptual_hash", "evidence", ["organization_id", "perceptual_hash"])
    op.create_index(op.f("ix_evidence_evidence_code"), "evidence", ["evidence_code"])

    # --- 9. evidence_verification_checks ------------------------------------
    op.create_table(
        "evidence_verification_checks",
        sa.Column("evidence_id", sa.UUID(), nullable=False),
        sa.Column("check_type", sa.String(length=64), nullable=False),
        sa.Column("result", sa.String(length=64), nullable=False),
        sa.Column("reason", sa.String(length=1000), nullable=False),
        sa.Column(
            "algorithm_version", sa.String(length=64), nullable=False, server_default=sa.text("'1.0.0'")
        ),
        sa.Column(
            "checked_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "supporting_data",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["evidence_id", "organization_id"],
            ["evidence.id", "evidence.organization_id"],
            name="fk_evd_checks_evidence_tenant",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_evidence_verification_checks_organization_id_organizations"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_evidence_verification_checks")),
    )
    op.create_index(
        "ix_evd_checks_evidence_checked",
        "evidence_verification_checks",
        ["evidence_id", sa.literal_column("checked_at DESC")],
    )
    op.create_index(
        op.f("ix_evidence_verification_checks_evidence_id"),
        "evidence_verification_checks",
        ["evidence_id"],
    )
    op.create_index(
        op.f("ix_evidence_verification_checks_organization_id"),
        "evidence_verification_checks",
        ["organization_id"],
    )

    # --- 10. evidence_review_history ----------------------------------------
    op.create_table(
        "evidence_review_history",
        sa.Column("evidence_id", sa.UUID(), nullable=False),
        sa.Column("reviewer_id", sa.UUID(), nullable=False),
        sa.Column("decision", sa.String(length=64), nullable=False),
        sa.Column("notes", sa.String(length=2000), nullable=False),
        sa.Column(
            "reviewed_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["evidence_id", "organization_id"],
            ["evidence.id", "evidence.organization_id"],
            name="fk_evd_review_evidence_tenant",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_evidence_review_history_organization_id_organizations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["reviewer_id", "organization_id"],
            ["users.id", "users.organization_id"],
            name="fk_evd_review_reviewer_tenant",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_evidence_review_history")),
    )
    op.create_index(
        "ix_evd_review_evidence_reviewed",
        "evidence_review_history",
        ["evidence_id", sa.literal_column("reviewed_at DESC")],
    )
    op.create_index(
        op.f("ix_evidence_review_history_evidence_id"), "evidence_review_history", ["evidence_id"]
    )
    op.create_index(
        op.f("ix_evidence_review_history_organization_id"),
        "evidence_review_history",
        ["organization_id"],
    )

    # --- 11. Row-Level Security + App Role Grants ---------------------------
    for table in NEW_TENANT_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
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

    # Backfill human-readable codes cleanly for any existing seeded rows
    op.execute(
        """
        WITH numbered AS (
            SELECT id, row_number() OVER (PARTITION BY organization_id ORDER BY created_at, id) AS rn
            FROM incidents
            WHERE incident_code IS NULL
        )
        UPDATE incidents i
        SET incident_code = 'INC-' || to_char(COALESCE(i.event_time, now()), 'YYYY') || '-' || lpad(numbered.rn::text, 4, '0')
        FROM numbered
        WHERE i.id = numbered.id
        """
    )
    op.execute(
        """
        WITH numbered AS (
            SELECT id, row_number() OVER (PARTITION BY organization_id ORDER BY created_at, id) AS rn
            FROM evidence
            WHERE evidence_code IS NULL
        )
        UPDATE evidence e
        SET evidence_code = 'EVD-' || to_char(COALESCE(e.created_at, now()), 'YYYY') || '-' || lpad(numbered.rn::text, 5, '0')
        FROM numbered
        WHERE e.id = numbered.id
        """
    )


def downgrade() -> None:
    op.execute("SET lock_timeout = '5s'")
    for table in reversed(NEW_TENANT_TABLES):
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")

    op.drop_table("evidence_review_history")
    op.drop_table("evidence_verification_checks")

    op.drop_index(op.f("ix_evidence_evidence_code"), table_name="evidence")
    op.drop_index("ix_evidence_perceptual_hash", table_name="evidence")
    op.drop_index("ix_evidence_checksum_sha256", table_name="evidence")
    op.drop_index("ix_evidence_camera_id", table_name="evidence")
    op.drop_constraint("fk_evidence_camera_tenant", "evidence", type_="foreignkey")
    for col_name in (
        "duplicate_of_evidence_id",
        "verification_status",
        "metadata",
        "camera_longitude_snapshot",
        "camera_latitude_snapshot",
        "upload_accuracy_meters",
        "upload_longitude",
        "upload_latitude",
        "captured_at",
        "capture_accuracy_meters",
        "capture_longitude",
        "capture_latitude",
        "reported_incident_at",
        "reported_longitude",
        "reported_latitude",
        "frame_hash",
        "frame_number",
        "stream_session_id",
        "perceptual_hash",
        "original_file_reference",
        "capture_method",
        "source_type",
        "camera_serial_snapshot",
        "camera_id",
        "evidence_code",
    ):
        op.drop_column("evidence", col_name)

    op.drop_index(op.f("ix_incidents_incident_code"), table_name="incidents")
    op.drop_column("incidents", "incident_code")

    op.drop_table("camera_inventory_imports")
    op.drop_table("camera_connection_logs")
    op.drop_table("camera_location_history")
    op.drop_table("camera_sequence_registry")

    op.execute("DROP INDEX IF EXISTS ix_cameras_org_mfr_serial_unique")
    op.execute("DROP INDEX IF EXISTS ix_cameras_roadguard_serial_global_unique")
    op.drop_index(op.f("ix_cameras_manufacturer_serial"), table_name="cameras")
    op.drop_index(op.f("ix_cameras_roadguard_serial"), table_name="cameras")
    op.drop_index("ix_cameras_org_status", table_name="cameras")
    op.drop_index("ix_cameras_current_location_id", table_name="cameras")
    op.drop_constraint("fk_cameras_department_tenant", "cameras", type_="foreignkey")
    op.drop_constraint("fk_cameras_current_location_tenant", "cameras", type_="foreignkey")
    for col_name in (
        "retirement_reason",
        "retired_by",
        "retired_at",
        "commissioned_at",
        "installed_at",
        "registered_at",
        "frame_count",
        "notes",
        "responsible_department_id",
        "ownership_authorized",
        "encrypted_stream_config",
        "gps_accuracy_meters",
        "street_address",
        "current_location_id",
        "ownership",
        "source_category",
        "camera_type",
        "model",
        "manufacturer",
        "manufacturer_serial",
        "roadguard_serial",
    ):
        op.drop_column("cameras", col_name)

    op.drop_table("user_jurisdiction_scopes")
    op.drop_table("locations")
