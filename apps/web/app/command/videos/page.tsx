"use client";

import Link from "next/link";
import { useState } from "react";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";
import { api, ApiError } from "@/lib/api";
import { useLocation } from "@/lib/location";
import {
  AlertBanner,
  Button,
  Card,
  CardHeader,
  DataTable,
  ErrorState,
  Field,
  Input,
  LoadingRows,
  PageHeader,
  PermissionNotice,
  Row,
  Select,
  StatusBadge,
} from "@/components/ui";
import { formatBytes, formatDateTime, formatSeconds } from "@/lib/format";
import type { Camera, Incident, Job, UploadSession, Video } from "@/lib/types";
import { MapPin, Navigation, ShieldCheck } from "lucide-react";

type UploadStage = "idle" | "signing" | "uploading" | "completing" | "processing" | "done";

interface ForensicsSummary {
  total_reports: number;
  by_overall_status: Record<string, number>;
  pending_human_review: number;
  flagged_ai_or_manipulation: number;
}

export default function VideosPage() {
  const { has, meta } = useSession();
  const { currentLocation } = useLocation();
  const videos = useApi<Video[]>("/api/v1/videos?limit=25", { refreshMs: 5000 });
  const jobs = useApi<Job[]>("/api/v1/jobs?limit=25", { refreshMs: 4000 });
  const cameras = useApi<Camera[]>("/api/v1/cameras?limit=100");
  const incidents = useApi<Incident[]>("/api/v1/incidents?limit=50");
  const summary = useApi<ForensicsSummary>("/api/v1/videos/forensics/summary", { refreshMs: 6000 });

  const [stage, setStage] = useState<UploadStage>("idle");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [activeVideo, setActiveVideo] = useState<string | null>(null);
  const [opening, setOpening] = useState<string | null>(null);

  const [reportedLat, setReportedLat] = useState<string>("");
  const [reportedLon, setReportedLon] = useState<string>("");
  const [reportedLabel, setReportedLabel] = useState<string>("");
  const [reportedTime, setReportedTime] = useState<string>("");
  const [incidentCategory, setIncidentCategory] = useState<string>("collision_candidate");
  const [uploadSource, setUploadSource] = useState<string>("user_upload");
  const [incidentId, setIncidentId] = useState<string>("");

  if (!has("video:read")) return <PermissionNotice tone="command" permission="video:read" />;

  const maxBytes = meta?.max_upload_bytes ?? 200 * 1024 * 1024;

  function fillCurrentLocation() {
    setReportedLat(currentLocation.latitude.toFixed(6));
    setReportedLon(currentLocation.longitude.toFixed(6));
    setReportedLabel(currentLocation.name);
  }

  async function upload(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    setNotice(null);
    const form = new FormData(event.currentTarget);
    const file = form.get("file");
    const cameraId = form.get("camera_id");
    if (!(file instanceof File) || file.size === 0) {
      setError("Choose a video file first.");
      return;
    }
    if (file.size > maxBytes) {
      setError(`That file is ${formatBytes(file.size)}; the limit is ${formatBytes(maxBytes)}.`);
      return;
    }

    const latVal = reportedLat.trim() ? Number.parseFloat(reportedLat) : null;
    const lonVal = reportedLon.trim() ? Number.parseFloat(reportedLon) : null;
    if ((latVal !== null && Number.isNaN(latVal)) || (lonVal !== null && Number.isNaN(lonVal))) {
      setError("Reported latitude and longitude must be valid numbers.");
      return;
    }
    const isoTime = reportedTime.trim() ? new Date(reportedTime).toISOString() : null;
    const guessedMime =
      file.type ||
      (file.name.toLowerCase().endsWith(".avi")
        ? "video/x-msvideo"
        : file.name.toLowerCase().endsWith(".mov")
          ? "video/quicktime"
          : file.name.toLowerCase().endsWith(".mkv")
            ? "video/x-matroska"
            : "video/mp4");

    try {
      setStage("signing");
      const uploadSession = await api.post<UploadSession>("/api/v1/videos/upload-url", {
        filename: file.name,
        content_type: guessedMime,
        file_size_bytes: file.size,
        camera_id: cameraId ? String(cameraId) : null,
        incident_id: incidentId ? incidentId : null,
        incident_category: incidentCategory || null,
        upload_source: uploadSource,
        reported_latitude: latVal,
        reported_longitude: lonVal,
        reported_location_label: reportedLabel.trim() || null,
        reported_incident_at: isoTime,
        recorded_at: isoTime,
        source_type: cameraId && uploadSource === "rtsp_recording" ? "rtsp_recording" : "upload",
      });
      setStage("uploading");
      await api.uploadObject(uploadSession.upload_url, file, guessedMime);
      setStage("completing");
      await api.post(`/api/v1/videos/${uploadSession.video_id}/complete-upload`);
      setStage("processing");
      await api.post(`/api/v1/videos/${uploadSession.video_id}/process`, { force_reprocess: false });
      setActiveVideo(uploadSession.video_id);
      setStage("done");
      setNotice(
        "Upload completed, SHA-256 checksum sealed, and queued for background AI & forensic authenticity analysis.",
      );
      videos.reload();
      jobs.reload();
      summary.reload();
    } catch (err) {
      setStage("idle");
      setError(err instanceof ApiError ? err.message : "The upload failed.");
    }
  }

  async function retry(videoId: string) {
    setError(null);
    try {
      await api.post(`/api/v1/videos/${videoId}/process`, { force_reprocess: true });
      setNotice("Reprocessing and forensic analysis requested.");
      jobs.reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not request reprocessing.");
    }
  }

  async function play(videoId: string) {
    setError(null);
    const tab = window.open("about:blank", "_blank");
    try {
      setOpening(videoId);
      const result = await api.get<{ url: string }>(`/api/v1/videos/${videoId}/playback-url`);
      if (tab) {
        tab.opener = null;
        tab.location.href = result.url;
      } else {
        window.open(result.url, "_blank", "noopener,noreferrer");
      }
    } catch (err) {
      tab?.close();
      setError(err instanceof ApiError ? err.message : "Playback could not be opened.");
    } finally {
      setOpening(null);
    }
  }

  const busy = stage !== "idle" && stage !== "done";
  const stageLabel: Record<UploadStage, string> = {
    idle: "Upload & run forensic verification",
    signing: "Requesting signed upload URL…",
    uploading: "Uploading to private storage…",
    completing: "Computing SHA-256 & verifying signature…",
    processing: "Queueing AI & forensics worker…",
    done: "Queued for verification",
  };

  return (
    <>
      <PageHeader
        title="Videos, Processing Jobs & Forensic Verification"
        description="Uploads preserve immutable originals in private object storage with server-side SHA-256 hashing and server upload clock sealing. Background workers run object detection plus 9-module authenticity & manipulation checks."
        tone="command"
      />

      {/* Forensics Summary Strip */}
      {summary.data ? (
        <div className="mb-5 grid grid-cols-2 gap-3 sm:grid-cols-4">
          <div className="glass-card rounded-[14px] p-4">
            <p className="text-[11px] font-medium uppercase tracking-wide text-[var(--text-muted)]">
              Forensic Reports
            </p>
            <p className="mt-1 text-2xl font-semibold text-[var(--text-primary)]">
              {summary.data.total_reports}
            </p>
          </div>
          <div className="glass-card rounded-[14px] p-4">
            <p className="text-[11px] font-medium uppercase tracking-wide text-[var(--text-muted)]">
              Pending Human Review
            </p>
            <p className="mt-1 text-2xl font-semibold" style={{ color: "var(--status-warn)" }}>
              {summary.data.pending_human_review}
            </p>
          </div>
          <div className="glass-card rounded-[14px] p-4">
            <p className="text-[11px] font-medium uppercase tracking-wide text-[var(--text-muted)]">
              AI / Manipulation Flags
            </p>
            <p className="mt-1 text-2xl font-semibold" style={{ color: "var(--status-danger)" }}>
              {summary.data.flagged_ai_or_manipulation}
            </p>
          </div>
          <div className="glass-card rounded-[14px] p-4">
            <p className="text-[11px] font-medium uppercase tracking-wide text-[var(--text-muted)]">
              Verified Sources
            </p>
            <p className="mt-1 text-2xl font-semibold" style={{ color: "var(--status-success)" }}>
              {summary.data.by_overall_status["verified_source"] ?? 0}
            </p>
          </div>
        </div>
      ) : null}

      <div className="mb-5 flex items-start gap-2.5 rounded-[12px] border border-[var(--accent-primary)]/30 bg-[var(--accent-soft)] px-4 py-3 text-xs text-[var(--accent-primary)]">
        <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0" />
        <span>
          <strong>Advisory Forensics Policy:</strong> No single AI detector proves whether a video is real or fake.
          Missing metadata or silent CCTV footage never auto-flags tampering, and uploading a video never automatically
          confirms an accident. Human reviewers hold final authority.
        </span>
      </div>

      {notice ? <AlertBanner kind="success">{notice}</AlertBanner> : null}
      {error ? <AlertBanner kind="danger">{error}</AlertBanner> : null}

      {has("video:upload") ? (
        <Card tone="command" className="mb-5">
          <CardHeader
            title="Upload accident or CCTV footage"
            description={`Accepted: MP4, MOV, MKV, WebM, AVI · max ${formatBytes(maxBytes)} · max ${meta?.max_video_duration_seconds ?? 600}s`}
            tone="command"
          />
          <form onSubmit={upload} className="grid gap-4 px-5 py-4 sm:grid-cols-2 lg:grid-cols-3">
            <Field label="Video file" tone="command" htmlFor="file" hint="Signature & hash verified server-side">
              <Input
                tone="command"
                id="file"
                name="file"
                type="file"
                accept=".mp4,.mov,.mkv,.webm,.avi,video/mp4,video/quicktime,video/x-matroska,video/webm,video/x-msvideo"
                required
              />
            </Field>

            <Field label="Upload source" tone="command" htmlFor="upload_source">
              <Select
                id="upload_source"
                name="upload_source"
                value={uploadSource}
                onChange={(e) => setUploadSource(e.target.value)}
              >
                <option value="user_upload">User Upload (Citizen / Eyewitness)</option>
                <option value="cctv_export">Municipal CCTV Export</option>
                <option value="dashcam">Dashcam Recording</option>
                <option value="officer_upload">Traffic Officer Field Upload</option>
                <option value="rtsp_recording">RTSP Stream Capture</option>
              </Select>
            </Field>

            <Field label="Registered camera (optional)" tone="command" htmlFor="camera_id">
              <Select id="camera_id" name="camera_id">
                <option value="">User upload / Unassigned camera</option>
                {(cameras.data ?? []).map((camera) => (
                  <option key={camera.id} value={camera.id}>
                    {(camera as Camera & { roadguard_serial?: string }).roadguard_serial || camera.camera_code} — {camera.name}
                  </option>
                ))}
              </Select>
            </Field>

            <Field label="Incident category" tone="command" htmlFor="incident_category">
              <Select
                id="incident_category"
                name="incident_category"
                value={incidentCategory}
                onChange={(e) => setIncidentCategory(e.target.value)}
              >
                <option value="collision_candidate">Collision / Crash</option>
                <option value="near_miss_candidate">Near Miss</option>
                <option value="wrong_way_candidate">Wrong-Way Driving</option>
                <option value="pedestrian_vehicle_conflict_candidate">Pedestrian Conflict</option>
                <option value="manual_road_hazard">Road Hazard / Infrastructure</option>
              </Select>
            </Field>

            <Field label="Linked incident (optional)" tone="command" htmlFor="incident_id">
              <Select
                id="incident_id"
                name="incident_id"
                value={incidentId}
                onChange={(e) => setIncidentId(e.target.value)}
              >
                <option value="">Create standalone / match later</option>
                {(incidents.data ?? []).map((inc) => (
                  <option key={inc.id} value={inc.id}>
                    {inc.id.slice(0, 8)} — {inc.incident_type.replace(/_/g, " ")}
                  </option>
                ))}
              </Select>
            </Field>

            <Field label="Reported incident date & time" tone="command" htmlFor="reported_time" hint="Compared against container timestamps">
              <Input
                tone="command"
                id="reported_time"
                type="datetime-local"
                value={reportedTime}
                onChange={(e) => setReportedTime(e.target.value)}
              />
            </Field>

            <div className="sm:col-span-2 lg:col-span-3 rounded-[12px] border border-[var(--border-subtle)] bg-[var(--bg-subtle)] p-3.5">
              <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
                <span className="flex items-center gap-1.5 text-xs font-semibold text-[var(--text-primary)]">
                  <MapPin className="h-3.5 w-3.5 text-[var(--accent-copper)]" />
                  Reported Incident Location (used strictly for forensic cross-check)
                </span>
                <Button
                  tone="command"
                  variant="secondary"
                  type="button"
                  onClick={fillCurrentLocation}
                  className="px-2.5 py-1 text-xs"
                >
                  <Navigation className="h-3 w-3 text-[var(--accent-primary)]" />
                  Fill {currentLocation.name}
                </Button>
              </div>
              <div className="grid gap-3 sm:grid-cols-3">
                <Input
                  tone="command"
                  placeholder="Location label (e.g. Saheed Nagar Sq)"
                  value={reportedLabel}
                  onChange={(e) => setReportedLabel(e.target.value)}
                />
                <Input
                  tone="command"
                  type="number"
                  step="0.000001"
                  placeholder="Latitude (e.g. 20.2961)"
                  value={reportedLat}
                  onChange={(e) => setReportedLat(e.target.value)}
                />
                <Input
                  tone="command"
                  type="number"
                  step="0.000001"
                  placeholder="Longitude (e.g. 85.8245)"
                  value={reportedLon}
                  onChange={(e) => setReportedLon(e.target.value)}
                />
              </div>
            </div>

            <div className="sm:col-span-2 lg:col-span-3 flex flex-wrap items-center gap-3">
              <Button tone="command" type="submit" disabled={busy}>
                {stageLabel[stage]}
              </Button>
              <span className="text-xs text-[var(--text-muted)]">
                Original video bytes are never overwritten. Extracted previews and forensic metrics are stored separately.
              </span>
            </div>
          </form>
        </Card>
      ) : null}

      <div className="grid gap-5">
        <Card tone="command">
          <CardHeader
            title="Footage & Forensic Status"
            description="Click 'Forensic Review' to open video playback, frame extraction timeline, metadata audit, AI/manipulation screening, C2PA check, duplicate detection and human verdict."
            tone="command"
            actions={
              <Button tone="command" variant="secondary" onClick={() => { videos.reload(); jobs.reload(); summary.reload(); }}>
                Refresh
              </Button>
            }
          />
          {videos.loading ? (
            <LoadingRows tone="command" />
          ) : videos.error ? (
            <ErrorState tone="command" message={videos.error} onRetry={videos.reload} />
          ) : (
            <DataTable
              tone="command"
              head={["File & Hash", "Pipeline", "Forensic Status", "Duration", "Size", "Uploaded", "Actions"]}
              empty="No footage uploaded yet."
            >
              {(videos.data ?? []).map((video) => {
                const vr = video.verification_result as Record<string, unknown> | null | undefined;
                const overallStatus = typeof vr?.overall_status === "string" ? vr.overall_status : "pending";
                return (
                  <Row key={video.id} tone="command">
                    <td className="px-4 py-3">
                      <span className="block font-medium text-[var(--text-primary)]">{video.original_filename}</span>
                      <span className="font-mono text-[11px] text-[var(--text-muted)]">
                        {video.checksum_sha256 ? `sha256:${video.checksum_sha256.slice(0, 12)}…` : video.id.slice(0, 8)}
                      </span>
                    </td>
                    <td className="px-4 py-3">
                      <StatusBadge status={video.status} />
                    </td>
                    <td className="px-4 py-3">
                      <StatusBadge status={overallStatus} />
                    </td>
                    <td className="px-4 py-3 tabular-nums text-[var(--text-secondary)]">
                      {formatSeconds(video.duration_seconds)}
                    </td>
                    <td className="px-4 py-3 text-[var(--text-secondary)]">
                      {formatBytes(video.file_size_bytes)}
                    </td>
                    <td className="px-4 py-3 text-xs text-[var(--text-secondary)]">
                      {formatDateTime(video.uploaded_at || video.created_at)}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <div className="flex items-center justify-end gap-3">
                        <Link
                          href={`/command/videos/${video.id}`}
                          className="inline-flex items-center gap-1 text-xs font-semibold text-[var(--accent-primary)] hover:underline"
                        >
                          <ShieldCheck className="h-3.5 w-3.5" />
                          Forensic Review
                        </Link>
                        {video.status !== "pending_upload" ? (
                          <button
                            type="button"
                            onClick={() => void play(video.id)}
                            disabled={opening === video.id}
                            className="text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:underline disabled:opacity-60"
                          >
                            {opening === video.id ? "Opening…" : "Raw Play"}
                          </button>
                        ) : null}
                        {video.status === "failed" && has("video:process") ? (
                          <button
                            type="button"
                            onClick={() => void retry(video.id)}
                            className="text-xs font-medium text-[var(--accent-primary)] hover:underline"
                          >
                            Reprocess
                          </button>
                        ) : null}
                      </div>
                    </td>
                  </Row>
                );
              })}
            </DataTable>
          )}
        </Card>

        <Card tone="command">
          <CardHeader
            title="Processing & forensic jobs"
            description={`Detector: ${meta?.detector_backend ?? "synthetic_scene"} · background worker executes detection and forensic verification`}
            tone="command"
            actions={
              <Button tone="command" variant="secondary" onClick={() => jobs.reload()}>
                Refresh
              </Button>
            }
          />
          {jobs.loading ? (
            <LoadingRows tone="command" />
          ) : jobs.error ? (
            <ErrorState tone="command" message={jobs.error} onRetry={jobs.reload} />
          ) : (
            <DataTable
              tone="command"
              head={["Job", "Type", "Video", "Status", "Stage", "Progress", "Model", "Completed"]}
              empty="No jobs yet."
            >
              {(jobs.data ?? []).map((job) => (
                <Row key={job.id} tone="command">
                  <td className="px-4 py-3 font-mono text-xs text-[var(--text-secondary)]">{job.id.slice(0, 8)}</td>
                  <td className="px-4 py-3 text-xs text-[var(--text-secondary)]">
                    {(job.job_type ?? "video_analysis").replace(/_/g, " ")}
                  </td>
                  <td className="px-4 py-3 font-mono text-xs text-[var(--accent-primary)]">
                    <Link href={`/command/videos/${job.video_id}`} className="hover:underline">
                      {job.video_id.slice(0, 8)}
                    </Link>
                  </td>
                  <td className="px-4 py-3">
                    <StatusBadge status={job.status} />
                  </td>
                  <td className="px-4 py-3 text-xs text-[var(--text-secondary)]">{job.stage.replace(/_/g, " ")}</td>
                  <td className="px-4 py-3 text-xs font-mono tabular-nums text-[var(--text-primary)]">{job.progress}%</td>
                  <td className="px-4 py-3 text-xs text-[var(--text-secondary)]">
                    {job.model_name ? `${job.model_name} ${job.model_version ?? ""}` : "—"}
                  </td>
                  <td className="px-4 py-3 text-xs text-[var(--text-secondary)]">{formatDateTime(job.completed_at)}</td>
                </Row>
              ))}
            </DataTable>
          )}
          {activeVideo ? (
            <p className="border-t border-[var(--border-subtle)] px-5 py-2.5 text-xs text-[var(--text-muted)]">
              Most recent upload:{" "}
              <Link href={`/command/videos/${activeVideo}`} className="font-mono text-[var(--accent-primary)] hover:underline">
                {activeVideo}
              </Link>
            </p>
          ) : null}
        </Card>
      </div>
    </>
  );
}
