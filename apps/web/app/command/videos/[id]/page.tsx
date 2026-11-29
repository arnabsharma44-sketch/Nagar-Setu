"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";
import { api, ApiError } from "@/lib/api";
import { MapPanel } from "@/components/MapPanel";
import type { MapPoint } from "@/components/MapInner";
import {
  AlertBanner,
  Button,
  Card,
  CardHeader,
  ErrorState,
  Field,
  KeyValue,
  LoadingRows,
  PageHeader,
  PermissionNotice,
  StatusBadge,
  TagList,
  Textarea,
} from "@/components/ui";
import { formatBytes, formatDateTime, formatSeconds, humanise } from "@/lib/format";
import type { AuditEntry, VideoForensicsBundle } from "@/lib/types";
import {
  Play,
  RefreshCw,
  ShieldAlert,
} from "lucide-react";

const CHECK_TITLES: Record<string, string> = {
  video_ai_generation: "AI-Generated Video Screening",
  video_temporal_consistency: "Temporal Consistency",
  video_manipulation: "Manipulation & Editing Analysis",
  video_audio: "Audio Verification",
  video_metadata: "Container & FFprobe Metadata",
  digital_provenance: "C2PA Content Credentials",
  video_duplicate: "Duplicate & Similarity Detection",
  video_location_time: "Location & Timestamp Cross-Check",
  video_source: "Source & Registered Camera Check",
};

const CHECK_ORDER = [
  "video_ai_generation",
  "video_temporal_consistency",
  "video_manipulation",
  "video_audio",
  "video_metadata",
  "digital_provenance",
  "video_duplicate",
  "video_location_time",
  "video_source",
];

const REVIEW_ACTIONS: Array<{ value: string; label: string; primary?: boolean; warn?: boolean }> = [
  { value: "accepted", label: "Accept Evidence", primary: true },
  { value: "rejected", label: "Reject Evidence", warn: true },
  { value: "request_additional_footage", label: "Request Additional Footage" },
  { value: "flag_ai_generation", label: "Flag Possible AI Generation", warn: true },
  { value: "flag_manipulation", label: "Flag Manipulation", warn: true },
  { value: "flag_location_mismatch", label: "Flag Location Mismatch", warn: true },
  { value: "note_added", label: "Add Investigator Note" },
];

export default function VideoForensicsDetailPage() {
  const params = useParams<{ id: string }>();
  const { has } = useSession();
  const bundle = useApi<VideoForensicsBundle>(`/api/v1/videos/${params.id}/forensics`, { refreshMs: 6000 });
  const auditPath =
    bundle.data?.report?.id && has("audit:read")
      ? `/api/v1/audit-logs?entity_id=${bundle.data.report.id}&limit=20`
      : null;
  const auditLogs = useApi<AuditEntry[]>(auditPath);

  const videoRef = useRef<HTMLVideoElement | null>(null);
  const [playbackUrl, setPlaybackUrl] = useState<string | null>(null);
  const [frameUrls, setFrameUrls] = useState<Record<number, string>>({});
  const [notes, setNotes] = useState("");
  const [busy, setBusy] = useState(false);
  const [analyzing, setAnalyzing] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Fetch signed playback URL when video is ready
  useEffect(() => {
    let active = true;
    const vid = bundle.data?.video;
    if (!vid || vid.status === "pending_upload") return;
    api
      .get<{ url: string }>(`/api/v1/videos/${vid.id}/playback-url`)
      .then((res) => {
        if (active) setPlaybackUrl(res.url);
      })
      .catch(() => {
        if (active) setPlaybackUrl(null);
      });
    return () => {
      active = false;
    };
  }, [bundle.data?.video?.id, bundle.data?.video?.status]);

  // Fetch signed URLs for extracted forensic frame thumbnails
  useEffect(() => {
    let active = true;
    const frames = bundle.data?.report?.extracted_frames ?? [];
    const videoId = bundle.data?.video?.id;
    if (!videoId || frames.length === 0) return;

    Promise.all(
      frames.map(async (f) => {
        try {
          const res = await api.get<{ url: string }>(
            `/api/v1/videos/${videoId}/forensics/frames/${f.frame_number}/url`,
          );
          return [f.frame_number, res.url] as const;
        } catch {
          return [f.frame_number, ""] as const;
        }
      }),
    ).then((entries) => {
      if (!active) return;
      const next: Record<number, string> = {};
      for (const [fno, url] of entries) {
        if (url) next[fno] = url;
      }
      setFrameUrls(next);
    });

    return () => {
      active = false;
    };
  }, [bundle.data?.video?.id, bundle.data?.report?.extracted_frames?.length]);

  const mapPoints = useMemo<MapPoint[]>(() => {
    const rep = bundle.data?.report;
    const vid = bundle.data?.video;
    if (!rep && !vid) return [];
    const pts: MapPoint[] = [];
    const rLat = rep?.reported_latitude ?? vid?.reported_latitude;
    const rLon = rep?.reported_longitude ?? vid?.reported_longitude;
    if (rLat !== null && rLat !== undefined && rLon !== null && rLon !== undefined) {
      pts.push({
        id: "reported",
        latitude: rLat,
        longitude: rLon,
        label: "Reported Incident Location",
        detail: rep?.reported_location_label ?? vid?.reported_location_label ?? undefined,
        layer: "event",
      });
    }
    const camSnap = rep?.camera_location_snapshot;
    if (
      camSnap &&
      typeof camSnap.latitude === "number" &&
      typeof camSnap.longitude === "number"
    ) {
      pts.push({
        id: "camera",
        latitude: camSnap.latitude,
        longitude: camSnap.longitude,
        label: `Registered Camera (${rep?.camera_serial_snapshot ?? "Camera"})`,
        detail: typeof camSnap.name === "string" ? camSnap.name : undefined,
        layer: "camera",
      });
    }
    if (
      rep?.extracted_gps_latitude !== null &&
      rep?.extracted_gps_latitude !== undefined &&
      rep?.extracted_gps_longitude !== null &&
      rep?.extracted_gps_longitude !== undefined
    ) {
      pts.push({
        id: "container-gps",
        latitude: rep.extracted_gps_latitude,
        longitude: rep.extracted_gps_longitude,
        label: "Video Container Metadata GPS",
        detail: "Extracted from ISO 6709 container tags (can be edited/spoofed).",
        layer: "pending_candidate",
      });
    }
    return pts;
  }, [bundle.data]);

  if (!has("video:read")) return <PermissionNotice tone="command" permission="video:read" />;
  if (bundle.loading) return <LoadingRows tone="command" label="Loading video forensics workspace…" />;
  if (bundle.error) return <ErrorState tone="command" message={bundle.error} onRetry={bundle.reload} />;
  if (!bundle.data) return <ErrorState tone="command" message="Video not found." />;

  const { video, report, checks, reviews, disclaimer } = bundle.data;
  const meta = (report?.ffprobe_metadata ?? {}) as Record<string, unknown>;
  const duration = (meta.duration_seconds as number | null | undefined) ?? video.duration_seconds ?? 1;

  const sortedChecks = [...checks].sort((a, b) => {
    const ia = CHECK_ORDER.indexOf(a.check_type);
    const ib = CHECK_ORDER.indexOf(b.check_type);
    return (ia === -1 ? 99 : ia) - (ib === -1 ? 99 : ib);
  });

  const allFlaggedTimestamps = Array.from(
    new Set(checks.flatMap((c) => c.relevant_timestamps ?? [])),
  ).sort((a, b) => a - b);

  function seekTo(seconds: number) {
    if (!videoRef.current) return;
    videoRef.current.currentTime = Math.max(0, seconds);
    void videoRef.current.play().catch(() => {
      // Autoplay may be blocked; seeking still moves playback frame cleanly
    });
  }

  async function runAnalysis(runVisual: boolean) {
    setAnalyzing(true);
    setError(null);
    setMessage(null);
    try {
      await api.post(`/api/v1/videos/${video.id}/forensics/analyze`, {
        force: true,
        run_visual_check: runVisual,
        async_job: false,
      });
      setMessage("Forensic authenticity analysis completed and persisted.");
      bundle.reload();
      auditLogs.reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not run forensic analysis.");
    } finally {
      setAnalyzing(false);
    }
  }

  async function submitDecision(decision: string) {
    if (notes.trim().length < 4) {
      setError("Please enter at least 4 characters explaining your forensic review decision.");
      return;
    }
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      await api.post(`/api/v1/videos/${video.id}/forensics/review`, {
        decision,
        notes: notes.trim(),
      });
      setNotes("");
      setMessage(
        `Decision '${humanise(decision)}' recorded in immutable review history and audit log. Accidents remain unconfirmed until incident review.`,
      );
      bundle.reload();
      auditLogs.reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not record review decision.");
    } finally {
      setBusy(false);
    }
  }

  const canReview = has("evidence:verify") || has("incident:review");

  return (
    <>
      <PageHeader
        tone="command"
        breadcrumb={{ label: "Videos & Forensics", href: "/command/videos" }}
        title={video.original_filename}
        description={disclaimer}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {report ? <StatusBadge status={report.overall_status} /> : <StatusBadge status={video.status} />}
            {has("video:process") ? (
              <Button
                tone="command"
                variant="secondary"
                onClick={() => void runAnalysis(false)}
                disabled={analyzing}
              >
                <RefreshCw className={`h-3.5 w-3.5 ${analyzing ? "animate-spin" : ""}`} />
                {analyzing ? "Running forensics…" : "Run / Re-run Forensics"}
              </Button>
            ) : null}
          </div>
        }
      />

      {message ? <AlertBanner kind="success">{message}</AlertBanner> : null}
      {error ? <AlertBanner kind="danger">{error}</AlertBanner> : null}

      {/* Top Safeguard Notice */}
      <div className="mb-5 flex items-start gap-2.5 rounded-[12px] border border-[var(--status-warn-border)] bg-[var(--status-warn-bg)] px-4 py-3 text-xs text-[var(--status-warn)]">
        <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" />
        <span>
          <strong>Forensic Safeguard:</strong> AI generation scores, spectral peaks, and metadata checks are advisory
          screening aids only — never definitive proof of authenticity or fault. Reviewing this video never auto-confirms an accident.
        </span>
      </div>

      {/* Main 3-Column Layout: Video + Checks Left (2 cols) | Metadata & Review Right (1 col) */}
      <div className="grid gap-5 lg:grid-cols-3">
        <div className="space-y-5 lg:col-span-2">
          {/* Video Player & Timeline (NO backdrop-blur over media pixels!) */}
          <Card tone="command">
            <CardHeader
              title="Video Player & Forensic Timeline"
              description="Click any flagged marker or frame thumbnail below to seek directly to that timestamp."
              tone="command"
            />
            <div className="px-5 pb-5">
              {playbackUrl ? (
                <div className="overflow-hidden rounded-[12px] border border-[var(--border-subtle)] bg-black">
                  <video
                    ref={videoRef}
                    src={playbackUrl}
                    controls
                    preload="metadata"
                    className="max-h-[420px] w-full object-contain"
                  />
                </div>
              ) : (
                <div className="flex h-56 items-center justify-center rounded-[12px] border border-[var(--border-subtle)] bg-[var(--bg-subtle)] text-xs text-[var(--text-muted)]">
                  Signed playback URL unavailable or upload pending.
                </div>
              )}

              {/* Interactive Timeline Scrubber Markers */}
              <div className="mt-4">
                <div className="mb-1.5 flex items-center justify-between text-[11px] text-[var(--text-muted)]">
                  <span>0:00</span>
                  <span>
                    {allFlaggedTimestamps.length
                      ? `${allFlaggedTimestamps.length} flagged event timestamp(s)`
                      : "No flagged anomaly timestamps"}
                  </span>
                  <span>{formatSeconds(duration)}</span>
                </div>
                <div className="relative h-6 w-full rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-subtle)]">
                  {allFlaggedTimestamps.map((ts) => {
                    const pct = Math.min(97, Math.max(1, (ts / Math.max(duration, 0.5)) * 100));
                    return (
                      <button
                        key={ts}
                        type="button"
                        onClick={() => seekTo(ts)}
                        title={`Seek to ${ts.toFixed(2)}s`}
                        style={{ left: `${pct}%`, backgroundColor: "var(--status-danger)" }}
                        className="absolute top-1 h-4 w-2 -translate-x-1/2 rounded-full transition hover:scale-125"
                      />
                    );
                  })}
                </div>
                {allFlaggedTimestamps.length > 0 ? (
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {allFlaggedTimestamps.map((ts) => (
                      <button
                        key={ts}
                        type="button"
                        onClick={() => seekTo(ts)}
                        className="inline-flex items-center gap-1 rounded-[6px] border border-[var(--status-danger-border)] bg-[var(--status-danger-bg)] px-2 py-0.5 font-mono text-[11px] font-medium text-[var(--status-danger)] hover:opacity-85"
                      >
                        <Play className="h-2.5 w-2.5" />
                        {ts.toFixed(2)}s
                      </button>
                    ))}
                  </div>
                ) : null}
              </div>

              {/* Extracted Frame Thumbnails */}
              {report?.extracted_frames?.length ? (
                <div className="mt-4">
                  <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-[var(--text-muted)]">
                    Extracted Keyframes ({report.extracted_frames.length})
                  </p>
                  <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
                    {report.extracted_frames.map((frame) => {
                      const imgUrl = frameUrls[frame.frame_number];
                      return (
                        <button
                          key={frame.frame_number}
                          type="button"
                          onClick={() => seekTo(frame.timestamp_seconds)}
                          className={`group overflow-hidden rounded-[10px] border text-left transition ${
                            frame.is_flagged
                              ? "border-[var(--status-danger-border)] bg-[var(--status-danger-bg)]"
                              : "border-[var(--border-subtle)] bg-[var(--bg-subtle)] hover:border-[var(--accent-primary)]/50"
                          }`}
                        >
                          <div className="aspect-video w-full bg-black/90">
                            {imgUrl ? (
                              // eslint-disable-next-line @next/next/no-img-element
                              <img
                                src={imgUrl}
                                alt={`Frame #${frame.frame_number}`}
                                className="h-full w-full object-cover"
                              />
                            ) : (
                              <div className="flex h-full items-center justify-center text-[10px] text-[var(--text-muted)]">
                                Loading frame…
                              </div>
                            )}
                          </div>
                          <div className="px-2 py-1.5 text-[10.5px]">
                            <div className="flex items-center justify-between font-mono text-[var(--text-primary)]">
                              <span>#{frame.frame_number}</span>
                              <span>{frame.timestamp_seconds.toFixed(2)}s</span>
                            </div>
                            {frame.flag_reasons.length ? (
                              <p className="mt-0.5 truncate font-medium text-[var(--status-danger)]">
                                {frame.flag_reasons.join(", ")}
                              </p>
                            ) : null}
                          </div>
                        </button>
                      );
                    })}
                  </div>
                </div>
              ) : null}
            </div>
          </Card>

          {/* 9 Forensic Verification Checks */}
          <Card tone="command">
            <CardHeader
              title="Forensic Verification Results"
              description="Each module evaluates independent authenticity signals with explicit methodology, confidence, and known limitations."
              tone="command"
            />
            {sortedChecks.length === 0 ? (
              <div className="px-5 py-8 text-center text-sm text-[var(--text-muted)]">
                Forensic analysis is {report ? report.job_status : "pending"}. Click &ldquo;Run / Re-run Forensics&rdquo; to inspect this footage.
              </div>
            ) : (
              <div className="divide-y divide-[var(--border-subtle)]">
                {sortedChecks.map((chk) => (
                  <div key={chk.id} className="px-5 py-4">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <span className="text-sm font-semibold text-[var(--text-primary)]">
                          {CHECK_TITLES[chk.check_type] ?? humanise(chk.check_type)}
                        </span>
                        {chk.confidence !== null && chk.confidence !== undefined ? (
                          <span className="rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-subtle)] px-2 py-0.5 font-mono text-[11px] text-[var(--text-secondary)]">
                            conf {(chk.confidence * 100).toFixed(0)}%
                          </span>
                        ) : null}
                      </div>
                      <StatusBadge status={chk.result} />
                    </div>

                    <p className="mt-1.5 text-sm leading-relaxed text-[var(--text-secondary)]">
                      {chk.explanation}
                    </p>

                    <div className="mt-2 flex flex-wrap items-center gap-3 text-[11px] text-[var(--text-muted)]">
                      {chk.model_version ? (
                        <span className="font-mono">Tool: {chk.model_version}</span>
                      ) : null}
                      {chk.relevant_timestamps.length > 0 ? (
                        <span className="flex flex-wrap items-center gap-1">
                          Segments:
                          {chk.relevant_timestamps.slice(0, 8).map((ts) => (
                            <button
                              key={ts}
                              type="button"
                              onClick={() => seekTo(ts)}
                              className="rounded border border-[var(--border-subtle)] px-1.5 py-0.5 font-mono text-[10px] text-[var(--accent-primary)] hover:underline"
                            >
                              {ts.toFixed(1)}s
                            </button>
                          ))}
                        </span>
                      ) : null}
                    </div>

                    {chk.limitations.length > 0 ? (
                      <p className="mt-2 text-[11px] italic text-[var(--text-muted)]">
                        Limitation: {chk.limitations[0]}
                      </p>
                    ) : null}

                    {Object.keys(chk.supporting_data).length > 0 ? (
                      <details className="surface-data mt-2 rounded-[8px] px-3 py-1.5">
                        <summary className="cursor-pointer text-[11px] font-medium text-[var(--text-secondary)]">
                          Technical evidence details
                        </summary>
                        <pre className="mt-1.5 max-h-48 overflow-auto font-mono text-[10.5px] text-[var(--text-secondary)]">
                          {JSON.stringify(chk.supporting_data, null, 2)}
                        </pre>
                      </details>
                    ) : null}
                  </div>
                ))}
              </div>
            )}
          </Card>

          {/* Location Comparison Map */}
          <MapPanel
            tone="command"
            points={mapPoints}
            title="Location Verification Comparison"
            description="Compares reported incident coordinates against registered camera coordinates and embedded video container GPS tags (when present)."
            height={340}
            showFilters={false}
          />
        </div>

        {/* Right Sidebar: Video Metadata, Duplicates, C2PA, Human Review & History */}
        <div className="space-y-5">
          {/* Video Information */}
          <Card tone="command">
            <CardHeader title="Video Information" description="Preserved source attributes." tone="command" />
            <div className="px-5 py-4">
              <KeyValue
                tone="command"
                items={[
                  ["Filename", video.original_filename],
                  ["Duration", formatSeconds(duration)],
                  ["Resolution", (meta.resolution as string | null) ?? (video.width && video.height ? `${video.width}x${video.height}` : "—")],
                  ["FPS / Mode", `${meta.fps ?? video.frame_rate ?? "—"} (${(meta.frame_rate_mode as string) ?? "—"})`],
                  ["Video Codec", (meta.video_codec as string | null) ?? "—"],
                  ["Audio Codec", meta.has_audio ? ((meta.audio_codec as string | null) ?? "Present") : "Silent / None"],
                  ["Container", (meta.container_format as string | null) ?? video.content_type],
                  ["Size", formatBytes(video.file_size_bytes)],
                  ["Upload Source", humanise(video.upload_source)],
                  ["Server Upload Time", formatDateTime(video.uploaded_at || video.created_at)],
                  ["Camera Serial", report?.camera_serial_snapshot ?? "User Upload (None)"],
                ]}
              />
              {video.checksum_sha256 ? (
                <div className="mt-3 rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-subtle)] p-2.5">
                  <p className="text-[10px] font-semibold uppercase tracking-wide text-[var(--text-muted)]">
                    Immutable Original SHA-256
                  </p>
                  <p className="mt-0.5 break-all font-mono text-[10.5px] text-[var(--text-primary)]">
                    {video.checksum_sha256}
                  </p>
                </div>
              ) : null}
            </div>
          </Card>

          {/* C2PA & Duplicate Matches */}
          {report ? (
            <Card tone="command">
              <CardHeader title="Provenance & Duplicate Screening" tone="command" />
              <div className="space-y-3 px-5 py-4 text-xs">
                <div className="flex items-center justify-between">
                  <span className="font-medium text-[var(--text-primary)]">C2PA Content Credentials</span>
                  <StatusBadge status={report.c2pa_state} />
                </div>
                <div className="flex items-center justify-between">
                  <span className="font-medium text-[var(--text-primary)]">Duplicate Detection</span>
                  <StatusBadge status={report.duplicate_match_kind} />
                </div>
                {report.timestamp_delta_seconds !== null && report.timestamp_delta_seconds !== undefined ? (
                  <p className="text-[var(--text-secondary)]">
                    Container vs reported time delta: <strong>{Math.round(report.timestamp_delta_seconds)}s</strong> (UTC assumed)
                  </p>
                ) : null}
                {report.location_delta_meters !== null && report.location_delta_meters !== undefined ? (
                  <p className="text-[var(--text-secondary)]">
                    Location delta: <strong>{report.location_delta_meters.toFixed(1)} m</strong>
                  </p>
                ) : null}

                {report.similar_videos.length > 0 ? (
                  <div className="rounded-[10px] border border-[var(--status-warn-border)] bg-[var(--status-warn-bg)] p-3">
                    <p className="mb-1.5 font-semibold text-[var(--status-warn)]">
                      Linked Prior Submissions ({report.similar_videos.length})
                    </p>
                    <ul className="space-y-1.5">
                      {report.similar_videos.map((m) => (
                        <li key={m.video_id} className="text-[11px] text-[var(--text-primary)]">
                          <Link href={`/command/videos/${m.video_id}`} className="font-semibold text-[var(--accent-primary)] hover:underline">
                            {m.original_filename}
                          </Link>{" "}
                          · {m.match_type} ({Math.round(m.similarity * 100)}%) · {formatDateTime(m.uploaded_at)}
                        </li>
                      ))}
                    </ul>
                  </div>
                ) : null}
              </div>
            </Card>
          ) : null}

          {/* Human Reviewer Verdict & Audit Panel */}
          <Card tone="command">
            <CardHeader
              title="Human Reviewer Decision"
              description="Only authorized reviewers may accept, reject, or flag forensic findings."
              tone="command"
            />
            <div className="space-y-3 px-5 py-4">
              {report?.human_verdict ? (
                <div className="surface-data rounded-[10px] px-3.5 py-2.5 text-xs">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-[var(--text-muted)]">Current decision:</span>
                    <StatusBadge status={report.human_verdict} />
                  </div>
                  <p className="mt-1 text-[var(--text-primary)]">{report.human_verdict_notes}</p>
                  <p className="mt-1 text-[10px] text-[var(--text-muted)]">
                    Recorded {formatDateTime(report.human_verdict_at)}
                  </p>
                </div>
              ) : null}

              {canReview ? (
                <>
                  <Field label="Reviewer notes" tone="command" htmlFor="forensic_notes" hint="Mandatory for audit trail">
                    <Textarea
                      tone="command"
                      id="forensic_notes"
                      rows={3}
                      value={notes}
                      onChange={(e) => setNotes(e.target.value)}
                      placeholder="Summarize what you observed across playback, frames, location and metadata…"
                    />
                  </Field>
                  <div className="grid gap-2">
                    {REVIEW_ACTIONS.map((act) => (
                      <Button
                        key={act.value}
                        tone="command"
                        variant={act.primary ? "primary" : "secondary"}
                        disabled={busy || !report}
                        onClick={() => void submitDecision(act.value)}
                      >
                        {act.label}
                      </Button>
                    ))}
                  </div>
                </>
              ) : (
                <p className="text-xs text-[var(--text-muted)]">
                  Your account does not hold forensic review permissions (`evidence:verify` or `incident:review`).
                </p>
              )}

              {/* Review History */}
              {reviews.length > 0 ? (
                <div className="border-t border-[var(--border-subtle)] pt-3">
                  <p className="mb-2 text-[11px] font-semibold uppercase tracking-wide text-[var(--text-muted)]">
                    Review History ({reviews.length})
                  </p>
                  <ul className="space-y-2 text-xs">
                    {reviews.map((rev) => (
                      <li key={rev.id} className="rounded-[8px] bg-[var(--bg-subtle)] px-3 py-2">
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-medium text-[var(--text-primary)]">
                            {rev.reviewer_label ?? rev.reviewer_id.slice(0, 8)}
                          </span>
                          <StatusBadge status={rev.decision} />
                        </div>
                        <p className="mt-1 text-[var(--text-secondary)]">{rev.notes}</p>
                        <p className="mt-0.5 text-[10px] text-[var(--text-muted)]">
                          {formatDateTime(rev.reviewed_at)}
                        </p>
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}

              {/* Audit Trail */}
              {auditLogs.data?.length ? (
                <div className="border-t border-[var(--border-subtle)] pt-3">
                  <p className="mb-2 text-[11px] font-semibold uppercase tracking-wide text-[var(--text-muted)]">
                    Audit Trail ({auditLogs.data.length})
                  </p>
                  <ul className="space-y-1.5 text-[11px]">
                    {auditLogs.data.map((entry) => (
                      <li key={entry.id} className="rounded-[8px] border border-[var(--border-subtle)] px-2.5 py-1.5">
                        <p className="font-medium text-[var(--text-primary)]">{entry.summary ?? entry.action}</p>
                        <p className="text-[10px] text-[var(--text-muted)]">
                          {entry.actor_label ?? "system"} · {formatDateTime(entry.created_at)}
                        </p>
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}

              {/* Known Limitations */}
              {report?.limitations?.length ? (
                <div className="border-t border-[var(--border-subtle)] pt-3">
                  <p className="mb-1.5 text-[11px] font-semibold uppercase tracking-wide text-[var(--text-muted)]">
                    Disclosed Limitations
                  </p>
                  <TagList tone="command" items={report.limitations} emptyLabel="None" />
                </div>
              ) : null}
            </div>
          </Card>
        </div>
      </div>
    </>
  );
}
