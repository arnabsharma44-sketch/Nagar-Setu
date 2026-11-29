"use client";

import { useState } from "react";
import { PageHeader, Card, CardHeader } from "@/components/ui";
import {
  ShieldCheck,
  CheckCircle2,
  XCircle,
  AlertCircle,
  HelpCircle,
  FileImage,
  MapPin,
  Clock,
  Camera,
  Upload,
  Eye,
  Fingerprint,
  Globe,
  Layers,
  Link2,
} from "lucide-react";
import { formatDateTime } from "@/lib/format";

// ─── Demo evidence rows ───────────────────────────────────────────────────────
interface VerificationCheck {
  check_type: string;
  result: "VERIFIED" | "CONSISTENT" | "PARTIALLY_VERIFIED" | "MISMATCH_DETECTED" | "INSUFFICIENT_EVIDENCE" | "NOT_AVAILABLE";
  reason: string;
}

interface EvidenceItem {
  id: string;
  evidence_code: string;
  label: string;
  source_type: "DEVICE_CAMERA" | "GALLERY_UPLOAD" | "SCREEN_RECORDING" | "AI_ANNOTATED_FRAME";
  capture_method: "DIRECT_CAPTURE" | "GALLERY_IMPORT" | "AI_EXTRACTION";
  verification_status: "VERIFIED" | "PARTIALLY_VERIFIED" | "MISMATCH_DETECTED" | "INSUFFICIENT_EVIDENCE";
  incident_code: string | null;
  camera_serial: string | null;
  reported_location: string;
  reported_at: string;
  upload_at: string;
  checks: VerificationCheck[];
  human_review_verdict: string | null;
}

const CHECK_ICONS: Record<string, React.ReactNode> = {
  FILE_INTEGRITY: <Layers className="h-4 w-4" />,
  LOCATION_CONSISTENCY: <MapPin className="h-4 w-4" />,
  METADATA_INTEGRITY: <Fingerprint className="h-4 w-4" />,
  DUPLICATE_DETECTION: <Link2 className="h-4 w-4" />,
  DIGITAL_PROVENANCE: <ShieldCheck className="h-4 w-4" />,
  VISUAL_LOCATION_CONSISTENCY: <Globe className="h-4 w-4" />,
};

const RESULT_CONFIG = {
  VERIFIED: { color: "var(--status-success)", bg: "var(--status-success-bg)", border: "var(--status-success-border)", icon: <CheckCircle2 className="h-3.5 w-3.5" />, label: "Verified" },
  CONSISTENT: { color: "var(--status-success)", bg: "var(--status-success-bg)", border: "var(--status-success-border)", icon: <CheckCircle2 className="h-3.5 w-3.5" />, label: "Consistent" },
  PARTIALLY_VERIFIED: { color: "var(--status-warn)", bg: "var(--status-warn-bg)", border: "var(--status-warn-border)", icon: <AlertCircle className="h-3.5 w-3.5" />, label: "Partial" },
  MISMATCH_DETECTED: { color: "var(--status-danger)", bg: "var(--status-danger-bg)", border: "var(--status-danger-border)", icon: <XCircle className="h-3.5 w-3.5" />, label: "Mismatch" },
  INSUFFICIENT_EVIDENCE: { color: "var(--text-muted)", bg: "var(--bg-subtle)", border: "var(--border-subtle)", icon: <HelpCircle className="h-3.5 w-3.5" />, label: "Insufficient" },
  NOT_AVAILABLE: { color: "var(--text-muted)", bg: "var(--bg-subtle)", border: "var(--border-subtle)", icon: <HelpCircle className="h-3.5 w-3.5" />, label: "N/A" },
};

const DEMO_EVIDENCE: EvidenceItem[] = [
  {
    id: "ev1",
    evidence_code: "EVD-2026-00001",
    label: "Citizen photo — pothole at Saheed Nagar Junction",
    source_type: "DEVICE_CAMERA",
    capture_method: "DIRECT_CAPTURE",
    verification_status: "VERIFIED",
    incident_code: "INC-2026-A3F9C2",
    camera_serial: "RG-IN-OD-BBS-W001-0001",
    reported_location: "Saheed Nagar, Bhubaneswar, Odisha",
    reported_at: new Date(Date.now() - 3600 * 1000 * 4).toISOString(),
    upload_at: new Date(Date.now() - 3600 * 1000 * 3.9).toISOString(),
    human_review_verdict: "ACCEPTED",
    checks: [
      { check_type: "FILE_INTEGRITY", result: "VERIFIED", reason: "Valid JPEG image (3024×4032, 2.8 MB). Format recognized, decodable, no corruption." },
      { check_type: "METADATA_INTEGRITY", result: "CONSISTENT", reason: "EXIF camera/capture metadata present. Device: Samsung Galaxy S24. No editing software indicators." },
      { check_type: "LOCATION_CONSISTENCY", result: "VERIFIED", reason: "EXIF GPS (20.2985°N 85.8378°E) is 38 m from reported incident location — within 200 m tolerance." },
      { check_type: "DUPLICATE_DETECTION", result: "VERIFIED", reason: "Perceptual hash distance 0 — unique evidence, no duplicates found in this organization." },
      { check_type: "DIGITAL_PROVENANCE", result: "INSUFFICIENT_EVIDENCE", reason: "No C2PA manifest detected. Absence does not indicate forgery; most consumer devices do not embed C2PA." },
      { check_type: "VISUAL_LOCATION_CONSISTENCY", result: "NOT_AVAILABLE", reason: "Visual location check not requested for this submission." },
    ],
  },
  {
    id: "ev2",
    evidence_code: "EVD-2026-00002",
    label: "Gallery photo — overflowing drain near Master Canteen",
    source_type: "GALLERY_UPLOAD",
    capture_method: "GALLERY_IMPORT",
    verification_status: "PARTIALLY_VERIFIED",
    incident_code: "INC-2026-B77D10",
    camera_serial: null,
    reported_location: "Master Canteen Square, Bhubaneswar, Odisha",
    reported_at: new Date(Date.now() - 3600 * 1000 * 2).toISOString(),
    upload_at: new Date(Date.now() - 3600 * 1000 * 1.8).toISOString(),
    human_review_verdict: null,
    checks: [
      { check_type: "FILE_INTEGRITY", result: "VERIFIED", reason: "Valid JPEG image (1920×1080, 1.1 MB). Format recognized, decodable." },
      { check_type: "METADATA_INTEGRITY", result: "INSUFFICIENT_EVIDENCE", reason: "EXIF metadata stripped or absent (common for messaging apps and gallery re-saves). Missing metadata does not indicate forgery." },
      { check_type: "LOCATION_CONSISTENCY", result: "INSUFFICIENT_EVIDENCE", reason: "No EXIF GPS found. Gallery upload GPS not used as capture coordinates. Location cannot be corroborated from image metadata alone." },
      { check_type: "DUPLICATE_DETECTION", result: "VERIFIED", reason: "Perceptual hash distance 0 — unique. No duplicates found." },
      { check_type: "DIGITAL_PROVENANCE", result: "INSUFFICIENT_EVIDENCE", reason: "No C2PA manifest detected." },
      { check_type: "VISUAL_LOCATION_CONSISTENCY", result: "NOT_AVAILABLE", reason: "Visual check skipped." },
    ],
  },
  {
    id: "ev3",
    evidence_code: "EVD-2026-00003",
    label: "AI annotated near-miss frame — Ward 002 camera",
    source_type: "AI_ANNOTATED_FRAME",
    capture_method: "AI_EXTRACTION",
    verification_status: "VERIFIED",
    incident_code: "INC-2026-C1E2F3",
    camera_serial: "RG-IN-OD-BBS-W002-0001",
    reported_location: "Master Canteen Square, Bhubaneswar (from camera GPS)",
    reported_at: new Date(Date.now() - 3600 * 1000 * 1).toISOString(),
    upload_at: new Date(Date.now() - 3600 * 1000 * 1).toISOString(),
    human_review_verdict: null,
    checks: [
      { check_type: "FILE_INTEGRITY", result: "VERIFIED", reason: "Valid PNG frame (1280×720). AI pipeline output — deterministic extraction." },
      { check_type: "METADATA_INTEGRITY", result: "VERIFIED", reason: "AI pipeline metadata: frame_number=742, frame_hash=sha256:a3f9c2…, perceptual_hash=d4e5f6a7. No manual editing." },
      { check_type: "LOCATION_CONSISTENCY", result: "VERIFIED", reason: "Camera coordinates (registered) used as capture GPS. Camera serial RG-IN-OD-BBS-W002-0001 matches incident location." },
      { check_type: "DUPLICATE_DETECTION", result: "VERIFIED", reason: "Frame hash unique — not a duplicate of any prior evidence." },
      { check_type: "DIGITAL_PROVENANCE", result: "VERIFIED", reason: "Internal AI pipeline provenance chain intact. Source video job ID and frame number recorded." },
      { check_type: "VISUAL_LOCATION_CONSISTENCY", result: "NOT_AVAILABLE", reason: "Visual check not applicable to AI-extracted frames." },
    ],
  },
  {
    id: "ev4",
    evidence_code: "EVD-2026-00004",
    label: "Screen recording — suspicious road marking tampering",
    source_type: "SCREEN_RECORDING",
    capture_method: "GALLERY_IMPORT",
    verification_status: "MISMATCH_DETECTED",
    incident_code: "INC-2026-D9A1B2",
    camera_serial: null,
    reported_location: "Connaught Place Inner Circle, New Delhi",
    reported_at: new Date(Date.now() - 3600 * 1000 * 0.5).toISOString(),
    upload_at: new Date(Date.now() - 3600 * 1000 * 0.4).toISOString(),
    human_review_verdict: null,
    checks: [
      { check_type: "FILE_INTEGRITY", result: "VERIFIED", reason: "Valid JPEG image. Decodable." },
      { check_type: "METADATA_INTEGRITY", result: "MISMATCH_DETECTED", reason: "Advisory metadata anomaly detected: software='Adobe Photoshop 25.0' present in EXIF. Requires human inspection." },
      { check_type: "LOCATION_CONSISTENCY", result: "INSUFFICIENT_EVIDENCE", reason: "EXIF GPS not found. Reported location provided by uploader cannot be corroborated against capture GPS." },
      { check_type: "DUPLICATE_DETECTION", result: "VERIFIED", reason: "No duplicates found." },
      { check_type: "DIGITAL_PROVENANCE", result: "INSUFFICIENT_EVIDENCE", reason: "No C2PA manifest." },
      { check_type: "VISUAL_LOCATION_CONSISTENCY", result: "NOT_AVAILABLE", reason: "Visual check skipped." },
    ],
  },
];

const SOURCE_LABELS: Record<string, string> = {
  DEVICE_CAMERA: "Device Camera",
  GALLERY_UPLOAD: "Gallery Upload",
  SCREEN_RECORDING: "Screen Recording",
  AI_ANNOTATED_FRAME: "AI Frame",
};

function OverallBadge({ status }: { status: string }) {
  const cfg = RESULT_CONFIG[status as keyof typeof RESULT_CONFIG] ?? RESULT_CONFIG.NOT_AVAILABLE;
  return (
    <span
      className="inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-[11px] font-semibold"
      style={{ color: cfg.color, backgroundColor: cfg.bg, borderColor: cfg.border }}
    >
      {cfg.icon}
      {cfg.label}
    </span>
  );
}

export default function EvidenceVerificationPage() {
  const [expanded, setExpanded] = useState<string | null>("ev1");
  const [reviewingId, setReviewingId] = useState<string | null>(null);
  const [verdicts, setVerdicts] = useState<Record<string, string>>({});
  const [filterStatus, setFilterStatus] = useState("all");

  const filtered = filterStatus === "all"
    ? DEMO_EVIDENCE
    : DEMO_EVIDENCE.filter((e) => e.verification_status === filterStatus);

  function handleVerdict(id: string, verdict: string) {
    setVerdicts((p) => ({ ...p, [id]: verdict }));
    setReviewingId(null);
  }

  return (
    <>
      <PageHeader
        title="Image Evidence Verification"
        description="Every submitted image is run through 6 independent verification modules: file integrity, location consistency, metadata integrity, duplicate detection, digital provenance (C2PA), and visual location consistency. Results are advisory — human verification is always required before municipal action."
        tone="command"
      />

      {/* Responsible AI guardrail notice */}
      <div className="mb-5 rounded-[12px] border border-[var(--accent-primary)]/30 bg-[var(--accent-soft)] px-4 py-3 text-xs text-[var(--accent-primary)] flex gap-2 items-start">
        <ShieldCheck className="h-4 w-4 shrink-0 mt-0.5" />
        <span>
          <strong>Responsible AI guardrails:</strong> Verification results are candidate assessments, never definitive legal findings.
          Missing EXIF metadata does <em>not</em> indicate forgery. Gallery upload browser GPS is <em>never</em> used as capture coordinates.
          Camera serial numbers are <em>never</em> fabricated for gallery uploads. All results require human review before action.
        </span>
      </div>

      {/* Stats strip */}
      <div className="mb-5 grid grid-cols-2 gap-3 sm:grid-cols-4">
        {[
          { label: "Total Evidence", value: String(DEMO_EVIDENCE.length), color: "var(--text-primary)" },
          { label: "Verified", value: String(DEMO_EVIDENCE.filter(e => e.verification_status === "VERIFIED").length), color: "var(--status-success)" },
          { label: "Partial / Warn", value: String(DEMO_EVIDENCE.filter(e => e.verification_status === "PARTIALLY_VERIFIED").length), color: "var(--status-warn)" },
          { label: "Mismatch / Alert", value: String(DEMO_EVIDENCE.filter(e => e.verification_status === "MISMATCH_DETECTED").length), color: "var(--status-danger)" },
        ].map((s) => (
          <div key={s.label} className="glass-card rounded-[14px] p-4 text-center">
            <p className="text-2xl font-bold" style={{ color: s.color }}>{s.value}</p>
            <p className="text-[11px] text-[var(--text-muted)] mt-1">{s.label}</p>
          </div>
        ))}
      </div>

      {/* Filter */}
      <div className="mb-4 flex flex-wrap gap-2">
        {["all", "VERIFIED", "PARTIALLY_VERIFIED", "MISMATCH_DETECTED", "INSUFFICIENT_EVIDENCE"].map((s) => (
          <button
            key={s}
            onClick={() => setFilterStatus(s)}
            className={`rounded-[8px] border px-3 py-1 text-xs font-medium transition ${
              filterStatus === s
                ? "border-[var(--accent-primary)] bg-[var(--accent-soft)] text-[var(--accent-primary)]"
                : "border-[var(--border-subtle)] text-[var(--text-secondary)] hover:border-[var(--accent-primary)]/40"
            }`}
          >
            {s === "all" ? `All (${DEMO_EVIDENCE.length})` : RESULT_CONFIG[s as keyof typeof RESULT_CONFIG]?.label ?? s}
          </button>
        ))}
      </div>

      {/* Evidence list */}
      <div className="space-y-3">
        {filtered.map((ev) => {
          const isExpanded = expanded === ev.id;
          const humanVerdict = verdicts[ev.id] ?? ev.human_review_verdict;
          return (
            <Card key={ev.id} tone="command">
              {/* Header row */}
              <div
                className="flex items-start gap-3 px-4 py-3 cursor-pointer hover:bg-[var(--bg-hover)] transition rounded-[inherit]"
                onClick={() => setExpanded(isExpanded ? null : ev.id)}
              >
                <FileImage className="h-5 w-5 shrink-0 mt-0.5 text-[var(--accent-copper)]" />
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="font-mono text-xs font-bold text-[var(--text-primary)]">{ev.evidence_code}</span>
                    <OverallBadge status={ev.verification_status} />
                    <span className="rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-subtle)] px-2 py-0.5 text-[10px] font-medium text-[var(--text-secondary)]">
                      {SOURCE_LABELS[ev.source_type] ?? ev.source_type}
                    </span>
                    {ev.camera_serial && (
                      <span className="font-mono text-[10px] text-[var(--accent-primary)]">
                        📷 {ev.camera_serial}
                      </span>
                    )}
                    {humanVerdict && (
                      <span className={`text-[10px] font-semibold uppercase ${humanVerdict === "ACCEPTED" ? "text-[var(--status-success)]" : "text-[var(--status-danger)]"}`}>
                        Human: {humanVerdict}
                      </span>
                    )}
                  </div>
                  <p className="text-sm font-medium text-[var(--text-primary)] mt-0.5 truncate">{ev.label}</p>
                  <p className="text-[11px] text-[var(--text-muted)]">
                    {ev.reported_location} · Reported {formatDateTime(ev.reported_at)}
                    {ev.incident_code && <> · <span className="font-mono">{ev.incident_code}</span></>}
                  </p>
                </div>
                <div className="shrink-0 flex items-center gap-2">
                  {!humanVerdict && (
                    <button
                      onClick={(e) => { e.stopPropagation(); setReviewingId(ev.id); }}
                      className="text-xs text-[var(--accent-primary)] hover:underline font-medium flex items-center gap-1"
                    >
                      <Eye className="h-3.5 w-3.5" /> Review
                    </button>
                  )}
                  <span className="text-[var(--text-muted)]">{isExpanded ? "▲" : "▼"}</span>
                </div>
              </div>

              {/* Human review modal inline */}
              {reviewingId === ev.id && (
                <div className="mx-4 mb-3 rounded-[10px] border border-[var(--accent-primary)]/30 bg-[var(--accent-soft)] p-4">
                  <p className="text-sm font-semibold text-[var(--text-primary)] mb-3">Human Review Verdict</p>
                  <p className="text-xs text-[var(--text-secondary)] mb-3">
                    You are reviewing <strong>{ev.evidence_code}</strong>. Your decision will be recorded in the immutable audit trail.
                    AI verification results are advisory only — the final determination is yours.
                  </p>
                  <div className="flex gap-2">
                    <button
                      onClick={() => handleVerdict(ev.id, "ACCEPTED")}
                      className="rounded-[8px] bg-[var(--status-success-bg)] border border-[var(--status-success-border)] px-4 py-2 text-xs font-semibold text-[var(--status-success)] transition hover:opacity-90"
                    >
                      ✓ Accept Evidence
                    </button>
                    <button
                      onClick={() => handleVerdict(ev.id, "REJECTED")}
                      className="rounded-[8px] bg-[var(--status-danger-bg)] border border-[var(--status-danger-border)] px-4 py-2 text-xs font-semibold text-[var(--status-danger)] transition hover:opacity-90"
                    >
                      ✗ Reject Evidence
                    </button>
                    <button
                      onClick={() => setReviewingId(null)}
                      className="rounded-[8px] border border-[var(--border-subtle)] px-4 py-2 text-xs text-[var(--text-secondary)] hover:border-[var(--accent-primary)]/40"
                    >
                      Cancel
                    </button>
                  </div>
                </div>
              )}

              {/* 6-module verification breakdown */}
              {isExpanded && (
                <div className="border-t border-[var(--border-subtle)] px-4 py-4">
                  <p className="text-xs font-semibold text-[var(--text-muted)] uppercase tracking-wide mb-3">
                    6-Module Verification Report
                  </p>
                  <div className="grid gap-2 sm:grid-cols-2">
                    {ev.checks.map((check) => {
                      const cfg = RESULT_CONFIG[check.result] ?? RESULT_CONFIG.NOT_AVAILABLE;
                      const icon = CHECK_ICONS[check.check_type];
                      return (
                        <div
                          key={check.check_type}
                          className="rounded-[10px] border p-3"
                          style={{ borderColor: cfg.border, backgroundColor: cfg.bg }}
                        >
                          <div className="flex items-center gap-2 mb-1" style={{ color: cfg.color }}>
                            {icon}
                            <span className="text-xs font-semibold capitalize">
                              {check.check_type.replace(/_/g, " ").toLowerCase().replace(/\b\w/g, c => c.toUpperCase())}
                            </span>
                            <span className="ml-auto flex items-center gap-1 text-[10px] font-bold">
                              {cfg.icon} {cfg.label}
                            </span>
                          </div>
                          <p className="text-[11px] leading-relaxed" style={{ color: cfg.color }}>
                            {check.reason}
                          </p>
                        </div>
                      );
                    })}
                  </div>

                  {/* Location separation note for gallery uploads */}
                  {ev.source_type === "GALLERY_UPLOAD" && (
                    <div className="mt-3 rounded-[8px] bg-[var(--bg-subtle)] border border-[var(--border-subtle)] px-3 py-2 text-[11px] text-[var(--text-secondary)]">
                      <strong>Gallery upload GPS policy:</strong> Browser-provided GPS coordinates are recorded as{" "}
                      <em>reported_location</em> only. They are never used as <em>capture_latitude/capture_longitude</em>.
                      Only EXIF GPS embedded in the image file qualifies as capture coordinates.
                    </div>
                  )}
                </div>
              )}
            </Card>
          );
        })}
      </div>
    </>
  );
}
