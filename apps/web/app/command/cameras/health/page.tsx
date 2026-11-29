"use client";

import { useState } from "react";
import { Card, CardHeader, PageHeader, StatusBadge } from "@/components/ui";
import {
  Activity,
  Wifi,
  WifiOff,
  AlertTriangle,
  CheckCircle2,
  Clock,
  RefreshCw,
  Zap,
  Lock,
  Info,
  Eye,
} from "lucide-react";
import { formatDateTime } from "@/lib/format";

// ─── Demo data ────────────────────────────────────────────────────────────────
interface CameraHealthRow {
  id: string;
  roadguard_serial: string | null;
  camera_code: string;
  name: string;
  connection_status: string;
  source_type: string;
  location_path: string;
  last_seen_at: string | null;
  last_test_at: string | null;
  last_test_latency_ms: number | null;
  last_error_code: string | null;
  last_error_detail: string | null;
  frame_count: number;
  ownership_authorized: boolean;
}

const DEMO_CAMERAS: CameraHealthRow[] = [
  {
    id: "c1",
    roadguard_serial: "RG-IN-OD-BBS-W001-0001",
    camera_code: "RG-IN-OD-BBS-W001-0001",
    name: "Saheed Nagar Junction North",
    connection_status: "online",
    source_type: "demo_replay",
    location_path: "India / Odisha / Khordha / Bhubaneswar / Ward 001",
    last_seen_at: new Date(Date.now() - 42000).toISOString(),
    last_test_at: new Date(Date.now() - 42000).toISOString(),
    last_test_latency_ms: 38.4,
    last_error_code: null,
    last_error_detail: null,
    frame_count: 18540,
    ownership_authorized: true,
  },
  {
    id: "c2",
    roadguard_serial: "RG-IN-OD-BBS-W002-0001",
    camera_code: "RG-IN-OD-BBS-W002-0001",
    name: "Master Canteen Square",
    connection_status: "offline",
    source_type: "upload_association",
    location_path: "India / Odisha / Khordha / Bhubaneswar / Ward 002",
    last_seen_at: new Date(Date.now() - 3600 * 1000 * 2).toISOString(),
    last_test_at: new Date(Date.now() - 3600 * 1000 * 2).toISOString(),
    last_test_latency_ms: null,
    last_error_code: "HOST_UNREACHABLE",
    last_error_detail: "Stream endpoint did not respond on port 554.",
    frame_count: 5210,
    ownership_authorized: true,
  },
  {
    id: "c3",
    roadguard_serial: "RG-IN-OD-BBS-W002-0002",
    camera_code: "RG-IN-OD-BBS-W002-0002",
    name: "Bapuji Nagar Roundabout",
    connection_status: "configuration_pending",
    source_type: "rtsp",
    location_path: "India / Odisha / Khordha / Bhubaneswar / Ward 002",
    last_seen_at: null,
    last_test_at: null,
    last_test_latency_ms: null,
    last_error_code: "STREAM_CREDENTIALS_MISSING",
    last_error_detail: "RTSP BLOCKED: stream credentials are not configured.",
    frame_count: 0,
    ownership_authorized: false,
  },
  {
    id: "c4",
    roadguard_serial: "RG-IN-DL-NDL-CP-0001",
    camera_code: "RG-IN-DL-NDL-CP-0001",
    name: "Connaught Place Inner Circle",
    connection_status: "connection_error",
    source_type: "rtsp",
    location_path: "India / Delhi / New Delhi / NDMC / Connaught Place",
    last_seen_at: new Date(Date.now() - 3600 * 1000 * 5).toISOString(),
    last_test_at: new Date(Date.now() - 3600 * 1000 * 5).toISOString(),
    last_test_latency_ms: null,
    last_error_code: "RTSP_BLOCKED_DISABLED",
    last_error_detail: "RTSP BLOCKED: Live CCTV ingestion is disabled (LIVE_CCTV_ENABLED=false).",
    frame_count: 0,
    ownership_authorized: true,
  },
  {
    id: "c5",
    roadguard_serial: "RG-IN-OD-BBS-W001-0002",
    camera_code: "RG-IN-OD-BBS-W001-0002",
    name: "Vani Vihar Gate South",
    connection_status: "simulated",
    source_type: "demo_replay",
    location_path: "India / Odisha / Khordha / Bhubaneswar / Ward 001",
    last_seen_at: new Date(Date.now() - 120000).toISOString(),
    last_test_at: new Date(Date.now() - 120000).toISOString(),
    last_test_latency_ms: 12.1,
    last_error_code: null,
    last_error_detail: "Simulated demonstration replay source ready; not a physical live camera.",
    frame_count: 7892,
    ownership_authorized: true,
  },
];

const STATUS_CONFIG: Record<string, { icon: React.ReactNode; label: string; color: string }> = {
  online: {
    icon: <CheckCircle2 className="h-4 w-4" style={{ color: "var(--status-success)" }} />,
    label: "Online",
    color: "var(--status-success)",
  },
  offline: {
    icon: <WifiOff className="h-4 w-4" style={{ color: "var(--status-neutral)" }} />,
    label: "Offline",
    color: "var(--status-neutral)",
  },
  configuration_pending: {
    icon: <Clock className="h-4 w-4" style={{ color: "var(--status-warn)" }} />,
    label: "Config Pending",
    color: "var(--status-warn)",
  },
  connection_error: {
    icon: <AlertTriangle className="h-4 w-4" style={{ color: "var(--status-danger)" }} />,
    label: "Connection Error",
    color: "var(--status-danger)",
  },
  simulated: {
    icon: <Zap className="h-4 w-4" style={{ color: "var(--status-warn)" }} />,
    label: "Simulated",
    color: "var(--status-warn)",
  },
  retired: {
    icon: <Lock className="h-4 w-4" style={{ color: "var(--text-muted)" }} />,
    label: "Retired",
    color: "var(--text-muted)",
  },
};

function StatusSummaryCard({
  status,
  count,
}: {
  status: string;
  count: number;
}) {
  const cfg = STATUS_CONFIG[status] ?? {
    icon: <Info className="h-4 w-4" />,
    label: status,
    color: "var(--text-muted)",
  };
  return (
    <div className="glass-card rounded-[14px] p-4 flex items-center gap-3">
      {cfg.icon}
      <div>
        <p className="text-xl font-bold" style={{ color: cfg.color }}>
          {count}
        </p>
        <p className="text-[11px] text-[var(--text-muted)]">{cfg.label}</p>
      </div>
    </div>
  );
}

export default function CameraHealthPage() {
  const [filter, setFilter] = useState<string>("all");
  const [testingId, setTestingId] = useState<string | null>(null);
  const [testResults, setTestResults] = useState<Record<string, string>>({});

  const counts: Record<string, number> = {};
  for (const cam of DEMO_CAMERAS) {
    counts[cam.connection_status] = (counts[cam.connection_status] ?? 0) + 1;
  }

  const filtered = filter === "all" ? DEMO_CAMERAS : DEMO_CAMERAS.filter((c) => c.connection_status === filter);

  async function handleTest(cam: CameraHealthRow) {
    setTestingId(cam.id);
    // Simulate a 1.2 s test
    await new Promise((r) => setTimeout(r, 1200));
    if (cam.source_type === "demo_replay") {
      setTestResults((p) => ({ ...p, [cam.id]: "Simulated source ready. Not a physical live camera." }));
    } else if (!cam.ownership_authorized) {
      setTestResults((p) => ({ ...p, [cam.id]: "BLOCKED: Authorization confirmation required before testing stream." }));
    } else if (cam.last_error_code === "RTSP_BLOCKED_DISABLED") {
      setTestResults((p) => ({ ...p, [cam.id]: "RTSP BLOCKED: Live CCTV ingestion is disabled (LIVE_CCTV_ENABLED=false)." }));
    } else if (cam.last_error_code === "STREAM_CREDENTIALS_MISSING") {
      setTestResults((p) => ({ ...p, [cam.id]: "RTSP BLOCKED: Stream credentials not configured." }));
    } else {
      setTestResults((p) => ({ ...p, [cam.id]: "HOST_UNREACHABLE: Stream endpoint did not respond." }));
    }
    setTestingId(null);
  }

  return (
    <>
      <PageHeader
        title="Camera Health & Diagnostics"
        description="Live connection status and diagnostic logs for every registered camera. RTSP streams remain BLOCKED until credentials are configured AND LIVE_CCTV_ENABLED=true is set by the system administrator. Simulated sources are marked clearly."
        tone="command"
      />

      {/* RTSP security notice */}
      <div className="mb-5 rounded-[12px] border border-[var(--status-warn-border)] bg-[var(--status-warn-bg)] px-4 py-3 text-xs text-[var(--status-warn)] flex gap-2 items-start">
        <Lock className="h-4 w-4 shrink-0 mt-0.5" />
        <span>
          <strong>Stream credential security:</strong> RTSP URLs, passwords, and stream credentials are AES-256-GCM encrypted at rest and
          are <strong>never returned to the browser</strong>. Connection tests are performed server-side and results appear here.
        </span>
      </div>

      {/* Status summary */}
      <div className="mb-5 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
        {Object.entries(counts).map(([status, count]) => (
          <StatusSummaryCard key={status} status={status} count={count} />
        ))}
      </div>

      {/* Filter */}
      <div className="mb-4 flex flex-wrap gap-2">
        {["all", ...Object.keys(counts)].map((s) => (
          <button
            key={s}
            onClick={() => setFilter(s)}
            className={`rounded-[8px] border px-3 py-1 text-xs font-medium transition ${
              filter === s
                ? "border-[var(--accent-primary)] bg-[var(--accent-soft)] text-[var(--accent-primary)]"
                : "border-[var(--border-subtle)] text-[var(--text-secondary)] hover:border-[var(--accent-primary)]/40"
            }`}
          >
            {s === "all" ? `All (${DEMO_CAMERAS.length})` : `${STATUS_CONFIG[s]?.label ?? s} (${counts[s]})`}
          </button>
        ))}
      </div>

      {/* Camera cards */}
      <div className="space-y-3">
        {filtered.map((cam) => {
          const cfg = STATUS_CONFIG[cam.connection_status] ?? STATUS_CONFIG.offline;
          const testResult = testResults[cam.id];
          return (
            <Card key={cam.id} tone="command">
              <div className="p-4">
                <div className="flex items-start gap-3 flex-wrap">
                  <div className="flex-1 min-w-0">
                    <div className="flex items-center gap-2 flex-wrap">
                      {cfg.icon}
                      <span className="font-mono text-xs font-bold text-[var(--text-primary)]">
                        {cam.roadguard_serial ?? cam.camera_code}
                      </span>
                      <StatusBadge status={cam.connection_status} />
                      {cam.source_type === "demo_replay" && (
                        <span className="rounded-full border border-[var(--status-warn-border)] bg-[var(--status-warn-bg)] px-2 py-0.5 text-[10px] font-semibold text-[var(--status-warn)]">
                          DEMO
                        </span>
                      )}
                    </div>
                    <p className="mt-0.5 text-sm font-medium text-[var(--text-primary)]">{cam.name}</p>
                    <p className="text-[11px] text-[var(--text-muted)]">{cam.location_path}</p>
                  </div>

                  <div className="flex items-center gap-3 shrink-0">
                    {cam.last_test_latency_ms !== null && (
                      <div className="text-center hidden sm:block">
                        <p className="text-sm font-bold" style={{ color: "var(--status-success)" }}>
                          {cam.last_test_latency_ms} ms
                        </p>
                        <p className="text-[10px] text-[var(--text-muted)]">Latency</p>
                      </div>
                    )}
                    <div className="text-center hidden sm:block">
                      <p className="text-sm font-bold text-[var(--text-primary)]">
                        {cam.frame_count.toLocaleString()}
                      </p>
                      <p className="text-[10px] text-[var(--text-muted)]">Frames</p>
                    </div>
                    <button
                      onClick={() => void handleTest(cam)}
                      disabled={testingId === cam.id}
                      className="flex items-center gap-1.5 rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-3 py-1.5 text-xs font-medium text-[var(--text-primary)] transition hover:border-[var(--accent-primary)]/40 hover:text-[var(--accent-primary)] disabled:opacity-50"
                    >
                      {testingId === cam.id ? (
                        <RefreshCw className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <Wifi className="h-3.5 w-3.5" />
                      )}
                      {testingId === cam.id ? "Testing…" : "Test Connection"}
                    </button>
                  </div>
                </div>

                {/* Diagnostic details */}
                <div className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-2 text-xs">
                  <div className="rounded-[8px] bg-[var(--bg-subtle)] px-3 py-2">
                    <span className="text-[var(--text-muted)]">Last seen: </span>
                    <span className="text-[var(--text-primary)]">{formatDateTime(cam.last_seen_at)}</span>
                  </div>
                  <div className="rounded-[8px] bg-[var(--bg-subtle)] px-3 py-2">
                    <span className="text-[var(--text-muted)]">Last test: </span>
                    <span className="text-[var(--text-primary)]">{formatDateTime(cam.last_test_at)}</span>
                  </div>
                  {cam.last_error_code && (
                    <div className="sm:col-span-2 rounded-[8px] border border-[var(--status-danger-border)] bg-[var(--status-danger-bg)] px-3 py-2">
                      <span className="font-mono text-[var(--status-danger)] font-semibold">{cam.last_error_code}: </span>
                      <span className="text-[var(--status-danger)]">{cam.last_error_detail}</span>
                    </div>
                  )}
                  {testResult && (
                    <div className="sm:col-span-2 rounded-[8px] border border-[var(--status-info-border)] bg-[var(--status-info-bg)] px-3 py-2">
                      <span className="font-semibold text-[var(--status-info)]">Test result: </span>
                      <span className="text-[var(--status-info)]">{testResult}</span>
                    </div>
                  )}
                </div>
              </div>
            </Card>
          );
        })}
      </div>
    </>
  );
}
