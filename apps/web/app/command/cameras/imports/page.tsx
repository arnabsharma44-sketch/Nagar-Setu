"use client";

import { useState, useRef } from "react";
import { PageHeader, Card, CardHeader } from "@/components/ui";
import {
  Upload,
  Download,
  FileText,
  CheckCircle2,
  XCircle,
  AlertCircle,
  ChevronRight,
  Eye,
  RefreshCw,
  Info,
} from "lucide-react";

// ─── CSV Template columns ─────────────────────────────────────────────────────
const CSV_COLUMNS = [
  "name", "camera_type", "manufacturer", "model", "manufacturer_serial",
  "country_code", "state_code", "district_code", "city_code", "zone_code",
  "ward_code", "locality_code", "street_address", "latitude", "longitude",
  "gps_accuracy_meters", "installation_date", "commissioning_date",
  "ownership", "source_category", "source_type", "responsible_department", "notes",
];

// ─── Demo import history ──────────────────────────────────────────────────────
interface ImportRecord {
  id: string;
  filename: string;
  created_at: string;
  status: "completed" | "partial" | "failed";
  total_rows: number;
  valid_rows: number;
  invalid_rows: number;
  commissioned: number;
  skipped_duplicate: number;
}

const DEMO_IMPORTS: ImportRecord[] = [
  {
    id: "imp1",
    filename: "bhubaneswar_cctv_inventory_2024.csv",
    created_at: new Date(Date.now() - 3600 * 1000 * 72).toISOString(),
    status: "completed",
    total_rows: 42,
    valid_rows: 39,
    invalid_rows: 3,
    commissioned: 39,
    skipped_duplicate: 0,
  },
  {
    id: "imp2",
    filename: "delhi_ndmc_camera_registry.csv",
    created_at: new Date(Date.now() - 3600 * 1000 * 24).toISOString(),
    status: "partial",
    total_rows: 15,
    valid_rows: 12,
    invalid_rows: 3,
    commissioned: 10,
    skipped_duplicate: 2,
  },
];

// ─── Demo dry-run preview rows ────────────────────────────────────────────────
interface PreviewRow {
  row: number;
  name: string;
  serial: string;
  location: string;
  status: "valid" | "duplicate" | "invalid_coords" | "missing_required";
  issue?: string;
  would_assign_serial?: string;
}

const DEMO_PREVIEW: PreviewRow[] = [
  {
    row: 2,
    name: "Nayapalli Square Camera 1",
    serial: "CAM-BBS-2024-NP-001",
    location: "Odisha / Khordha / BBS / Ward 005 / Nayapalli",
    status: "valid",
    would_assign_serial: "RG-IN-OD-BBS-W005-0001",
  },
  {
    row: 3,
    name: "Saheed Nagar Junction North",
    serial: "CAM-BBS-2023-SN-001",
    location: "Odisha / Khordha / BBS / Ward 001",
    status: "duplicate",
    issue: "Manufacturer serial already registered as RG-IN-OD-BBS-W001-0001.",
  },
  {
    row: 4,
    name: "Infocity Gate 3",
    serial: "MFR-XYZ-9988",
    location: "Odisha / Khordha / BBS / Ward 012 / Infocity",
    status: "valid",
    would_assign_serial: "RG-IN-OD-BBS-W012-0003",
  },
  {
    row: 5,
    name: "Unknown Street Camera",
    serial: "MFR-XXXX",
    location: "Odisha / ???",
    status: "invalid_coords",
    issue: "Latitude 999.99 is out of valid WGS84 range (-90 to 90).",
  },
  {
    row: 6,
    name: "Rasulgarh Circle",
    serial: "",
    location: "Odisha / Khordha / BBS / Ward 007",
    status: "missing_required",
    issue: "manufacturer_serial is required for duplicate detection.",
  },
];

const STATUS_CONFIG_ROW = {
  valid: { icon: <CheckCircle2 className="h-4 w-4" style={{ color: "var(--status-success)" }} />, label: "Valid", color: "var(--status-success)" },
  duplicate: { icon: <AlertCircle className="h-4 w-4" style={{ color: "var(--status-warn)" }} />, label: "Duplicate", color: "var(--status-warn)" },
  invalid_coords: { icon: <XCircle className="h-4 w-4" style={{ color: "var(--status-danger)" }} />, label: "Invalid Coords", color: "var(--status-danger)" },
  missing_required: { icon: <XCircle className="h-4 w-4" style={{ color: "var(--status-danger)" }} />, label: "Missing Required", color: "var(--status-danger)" },
};

function ImportHistoryRow({ rec }: { rec: ImportRecord }) {
  const statusColor =
    rec.status === "completed"
      ? "var(--status-success)"
      : rec.status === "partial"
        ? "var(--status-warn)"
        : "var(--status-danger)";
  return (
    <div className="flex items-start gap-4 border-b border-[var(--border-subtle)] px-4 py-3 last:border-0">
      <FileText className="h-4 w-4 shrink-0 mt-0.5 text-[var(--accent-copper)]" />
      <div className="flex-1 min-w-0">
        <p className="text-sm font-medium text-[var(--text-primary)] truncate">{rec.filename}</p>
        <p className="text-[11px] text-[var(--text-muted)]">
          {new Date(rec.created_at).toLocaleDateString()} ·{" "}
          <span className="font-semibold" style={{ color: statusColor }}>
            {rec.valid_rows}/{rec.total_rows} valid
          </span>
          {rec.commissioned > 0 && (
            <> · <span className="text-[var(--status-success)]">{rec.commissioned} commissioned</span></>
          )}
          {rec.skipped_duplicate > 0 && (
            <> · <span className="text-[var(--status-warn)]">{rec.skipped_duplicate} duplicate skipped</span></>
          )}
          {rec.invalid_rows > 0 && (
            <> · <span className="text-[var(--status-danger)]">{rec.invalid_rows} failed</span></>
          )}
        </p>
      </div>
      <div className="shrink-0 flex gap-2">
        {rec.invalid_rows > 0 && (
          <button className="flex items-center gap-1 text-xs text-[var(--status-danger)] hover:underline">
            <Download className="h-3 w-3" /> Failed rows
          </button>
        )}
      </div>
    </div>
  );
}

type Stage = "idle" | "preview" | "committing" | "done";

export default function CameraImportsPage() {
  const fileRef = useRef<HTMLInputElement>(null);
  const [stage, setStage] = useState<Stage>("idle");
  const [filename, setFilename] = useState<string | null>(null);

  function handleFileChange(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    setFilename(file.name);
    setStage("preview");
  }

  function handleCommit() {
    setStage("committing");
    setTimeout(() => setStage("done"), 1800);
  }

  function handleReset() {
    setStage("idle");
    setFilename(null);
    if (fileRef.current) fileRef.current.value = "";
  }

  const validCount = DEMO_PREVIEW.filter((r) => r.status === "valid").length;
  const invalidCount = DEMO_PREVIEW.filter((r) => r.status !== "valid").length;

  return (
    <>
      <PageHeader
        title="Camera Inventory Imports"
        description="Bulk import existing municipal CCTV inventories from CSV. Only valid, authorized records receive permanent RoadGuard serial numbers. The import runs as a dry-run preview first — no cameras are commissioned until you explicitly confirm."
        tone="command"
      />

      {/* Info notice */}
      <div className="mb-5 rounded-[12px] border border-[var(--status-info-border)] bg-[var(--status-info-bg)] px-4 py-3 text-xs text-[var(--status-info)] flex gap-2 items-start">
        <Info className="h-4 w-4 shrink-0 mt-0.5" />
        <span>
          <strong>Serial assignment rule:</strong> Permanent RoadGuard serial numbers (e.g. <code>RG-IN-OD-BBS-W001-0001</code>) are
          generated <em>only after</em> you confirm the import commit. Draft previews never trigger serial allocation.
          Duplicate manufacturer serials and invalid coordinates are blocked before commit.
        </span>
      </div>

      <div className="grid gap-5 lg:grid-cols-3">
        {/* Upload panel */}
        <div className="lg:col-span-2 space-y-5">
          {/* Template download */}
          <Card tone="command">
            <CardHeader title="Step 1 — Download Template" tone="command" />
            <div className="px-4 pb-4">
              <p className="text-sm text-[var(--text-secondary)] mb-3">
                Download the official column template, fill in your municipal camera inventory, and upload below.
              </p>
              <a
                href="#"
                onClick={(e) => e.preventDefault()}
                className="inline-flex items-center gap-2 rounded-[10px] border border-[var(--accent-primary)]/40 bg-[var(--accent-soft)] px-4 py-2.5 text-sm font-medium text-[var(--accent-primary)] transition hover:bg-[var(--accent-soft)]/80"
              >
                <Download className="h-4 w-4" />
                Download CSV Template ({CSV_COLUMNS.length} columns)
              </a>
              <div className="mt-3 flex flex-wrap gap-1.5">
                {CSV_COLUMNS.map((col) => (
                  <span
                    key={col}
                    className="rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-subtle)] px-2 py-0.5 font-mono text-[10px] text-[var(--text-secondary)]"
                  >
                    {col}
                  </span>
                ))}
              </div>
            </div>
          </Card>

          {/* Upload */}
          <Card tone="command">
            <CardHeader title="Step 2 — Upload CSV" tone="command" />
            <div className="px-4 pb-4">
              {stage === "idle" && (
                <label className="flex flex-col items-center justify-center gap-3 rounded-[12px] border-2 border-dashed border-[var(--border-subtle)] bg-[var(--bg-subtle)] px-6 py-10 cursor-pointer transition hover:border-[var(--accent-primary)]/40 hover:bg-[var(--bg-hover)]">
                  <Upload className="h-8 w-8 text-[var(--accent-copper)]" />
                  <span className="text-sm font-medium text-[var(--text-secondary)]">
                    Click to upload or drag & drop your CSV
                  </span>
                  <span className="text-[11px] text-[var(--text-muted)]">Max 50 MB · UTF-8 CSV only</span>
                  <input ref={fileRef} type="file" accept=".csv" className="hidden" onChange={handleFileChange} />
                </label>
              )}

              {stage === "preview" && (
                <div>
                  <div className="mb-3 flex items-center justify-between">
                    <div>
                      <p className="text-sm font-semibold text-[var(--text-primary)]">Dry-Run Preview</p>
                      <p className="text-xs text-[var(--text-muted)]">
                        {filename} · {DEMO_PREVIEW.length} rows scanned ·{" "}
                        <span style={{ color: "var(--status-success)" }}>{validCount} valid</span> ·{" "}
                        <span style={{ color: "var(--status-danger)" }}>{invalidCount} blocked</span>
                      </p>
                    </div>
                    <button onClick={handleReset} className="text-xs text-[var(--text-muted)] hover:underline flex items-center gap-1">
                      <RefreshCw className="h-3 w-3" /> Reset
                    </button>
                  </div>

                  {/* Preview table */}
                  <div className="rounded-[10px] border border-[var(--border-subtle)] overflow-hidden">
                    {DEMO_PREVIEW.map((row) => {
                      const cfg = STATUS_CONFIG_ROW[row.status];
                      return (
                        <div
                          key={row.row}
                          className={`flex items-start gap-3 px-3 py-2.5 border-b border-[var(--border-subtle)] last:border-0 text-xs ${
                            row.status !== "valid" ? "bg-[var(--bg-subtle)]" : ""
                          }`}
                        >
                          <span className="shrink-0 mt-0.5">{cfg.icon}</span>
                          <div className="flex-1 min-w-0">
                            <div className="flex items-center gap-2 flex-wrap">
                              <span className="font-mono text-[10px] text-[var(--text-muted)]">Row {row.row}</span>
                              <span className="font-medium text-[var(--text-primary)]">{row.name}</span>
                              <span className="font-semibold" style={{ color: cfg.color }}>{cfg.label}</span>
                            </div>
                            <p className="text-[var(--text-muted)] truncate">{row.location}</p>
                            {row.would_assign_serial && (
                              <p className="font-mono text-[10px] mt-0.5" style={{ color: "var(--accent-primary)" }}>
                                → Will assign: {row.would_assign_serial}
                              </p>
                            )}
                            {row.issue && (
                              <p style={{ color: cfg.color }} className="mt-0.5">{row.issue}</p>
                            )}
                          </div>
                        </div>
                      );
                    })}
                  </div>

                  <div className="mt-4 flex gap-3">
                    <button
                      onClick={handleCommit}
                      className="flex items-center gap-2 rounded-[10px] bg-[var(--accent-primary)] px-4 py-2 text-sm font-semibold text-white transition hover:opacity-90"
                    >
                      <CheckCircle2 className="h-4 w-4" />
                      Commit {validCount} Valid Cameras
                    </button>
                    <button onClick={handleReset} className="rounded-[10px] border border-[var(--border-subtle)] px-4 py-2 text-sm font-medium text-[var(--text-secondary)] hover:border-[var(--status-danger-border)] hover:text-[var(--status-danger)]">
                      Cancel
                    </button>
                    {invalidCount > 0 && (
                      <button className="flex items-center gap-1.5 text-sm text-[var(--status-danger)] hover:underline ml-auto">
                        <Download className="h-3.5 w-3.5" /> Download {invalidCount} failed rows
                      </button>
                    )}
                  </div>
                </div>
              )}

              {stage === "committing" && (
                <div className="flex flex-col items-center gap-3 py-10 text-sm text-[var(--text-secondary)]">
                  <RefreshCw className="h-8 w-8 animate-spin text-[var(--accent-primary)]" />
                  <p>Committing {validCount} cameras with atomic transaction…</p>
                  <p className="text-xs text-[var(--text-muted)]">Allocating permanent RoadGuard serial numbers under advisory lock.</p>
                </div>
              )}

              {stage === "done" && (
                <div className="rounded-[12px] border border-[var(--status-success-border)] bg-[var(--status-success-bg)] p-5 text-center">
                  <CheckCircle2 className="h-8 w-8 mx-auto text-[var(--status-success)] mb-2" />
                  <p className="font-semibold text-[var(--status-success)]">{validCount} cameras commissioned successfully.</p>
                  <p className="text-xs text-[var(--status-success)] mt-1">
                    Permanent RoadGuard serial numbers allocated. {invalidCount} rows were rejected and can be downloaded.
                  </p>
                  <button onClick={handleReset} className="mt-3 text-xs text-[var(--accent-primary)] hover:underline">
                    Import another batch
                  </button>
                </div>
              )}
            </div>
          </Card>
        </div>

        {/* Import history */}
        <div>
          <Card tone="command">
            <CardHeader title="Import History" description="Previous CSV inventory imports." tone="command" />
            {DEMO_IMPORTS.map((rec) => (
              <ImportHistoryRow key={rec.id} rec={rec} />
            ))}
            {DEMO_IMPORTS.length === 0 && (
              <p className="px-4 py-6 text-center text-xs text-[var(--text-muted)]">No imports yet.</p>
            )}
          </Card>
        </div>
      </div>
    </>
  );
}
