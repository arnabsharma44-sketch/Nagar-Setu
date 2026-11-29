"use client";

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
  Textarea,
} from "@/components/ui";
import { formatCoordinates, formatDateTime, humanise } from "@/lib/format";
import type { Camera } from "@/lib/types";
import {
  MapPin,
  Navigation,
  Video,
  CheckCircle2,
  RefreshCw,
  QrCode,
  Globe,
  Activity,
  Upload,
  ExternalLink,
  Info,
  Lock,
  Fingerprint,
  Building2,
} from "lucide-react";
import Link from "next/link";

// ─── Static demo for the registry summary strip ───────────────────────────────
const REGISTRY_SUMMARY = {
  total_cameras: 5,
  commissioned: 3,
  online: 1,
  offline: 2,
  configuration_pending: 1,
  connection_error: 1,
  retired: 0,
  locations_registered: 7,
};

// ─── Static QR modal (SVG placeholder) ───────────────────────────────────────
function QrModal({ serial, onClose }: { serial: string; onClose: () => void }) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-sm" onClick={onClose}>
      <div
        className="glass-floating rounded-[18px] p-6 max-w-xs w-full text-center"
        onClick={(e) => e.stopPropagation()}
      >
        <p className="text-sm font-semibold text-[var(--text-primary)] mb-1">Camera QR Code</p>
        <p className="font-mono text-xs text-[var(--accent-primary)] mb-4">{serial}</p>
        {/* SVG QR placeholder – in production this comes from /api/v1/cameras/{id}/qr */}
        <div className="mx-auto h-40 w-40 rounded-[12px] bg-white flex items-center justify-center border border-[var(--border-subtle)]">
          <svg viewBox="0 0 100 100" className="h-36 w-36" xmlns="http://www.w3.org/2000/svg">
            {/* Position Detection Pattern TL */}
            <rect x="10" y="10" width="20" height="20" rx="2" fill="#000" />
            <rect x="13" y="13" width="14" height="14" rx="1" fill="#fff" />
            <rect x="16" y="16" width="8" height="8" rx="1" fill="#000" />
            {/* Position Detection Pattern TR */}
            <rect x="70" y="10" width="20" height="20" rx="2" fill="#000" />
            <rect x="73" y="13" width="14" height="14" rx="1" fill="#fff" />
            <rect x="76" y="16" width="8" height="8" rx="1" fill="#000" />
            {/* Position Detection Pattern BL */}
            <rect x="10" y="70" width="20" height="20" rx="2" fill="#000" />
            <rect x="13" y="73" width="14" height="14" rx="1" fill="#fff" />
            <rect x="16" y="76" width="8" height="8" rx="1" fill="#000" />
            {/* Data modules (simplified pattern) */}
            {[35,40,45,50,55,60,65].map((x) =>
              [15,20,25,35,45,55,65,75,80,85].map((y) =>
                (x + y) % 15 < 7 ? <rect key={`${x}-${y}`} x={x} y={y} width="4" height="4" fill="#000" /> : null
              )
            )}
            <rect x="40" y="40" width="20" height="20" rx="2" fill="#8f2637" />
            <text x="50" y="54" textAnchor="middle" fontSize="8" fill="#fff" fontWeight="bold">RG</text>
          </svg>
        </div>
        <p className="mt-3 text-[11px] text-[var(--text-muted)]">
          Scan to open the authorized camera detail page after authentication.
        </p>
        <button
          onClick={onClose}
          className="mt-4 rounded-[10px] border border-[var(--border-subtle)] px-6 py-2 text-xs font-medium text-[var(--text-secondary)] hover:border-[var(--accent-primary)]/40 hover:text-[var(--accent-primary)] transition"
        >
          Close
        </button>
      </div>
    </div>
  );
}

export default function CamerasPage() {
  const { has } = useSession();
  const { currentLocation } = useLocation();
  const cameras = useApi<Camera[]>("/api/v1/cameras?limit=100");
  const [showForm, setShowForm] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [qrSerial, setQrSerial] = useState<string | null>(null);

  // Form state
  const [cameraCode, setCameraCode] = useState("");
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [sourceType, setSourceType] = useState<"upload_association" | "demo_replay">("upload_association");
  const [manufacturer, setManufacturer] = useState("");
  const [model, setModel] = useState("");
  const [mfrSerial, setMfrSerial] = useState("");
  const [cameraType, setCameraType] = useState("fixed_dome");
  const [sourceCategory, setSourceCategory] = useState("municipal_cctv");
  const [latitude, setLatitude] = useState<string>("");
  const [longitude, setLongitude] = useState<string>("");
  const [streetAddress, setStreetAddress] = useState("");
  const [department, setDepartment] = useState("");
  const [ownershipNotes, setOwnershipNotes] = useState("");

  if (!has("camera:read")) return <PermissionNotice tone="command" permission="camera:read" />;

  function handleAutoFillLocation() {
    setLatitude(currentLocation.latitude.toFixed(6));
    setLongitude(currentLocation.longitude.toFixed(6));
  }

  function handleGenerateCode() {
    const randomDigits = Math.floor(100 + Math.random() * 900);
    const prefix = currentLocation.name.slice(0, 3).toUpperCase();
    setCameraCode(`DRAFT-${prefix}-${randomDigits}`);
  }

  async function createCamera(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setMessage(null);

    const trimmedCode = cameraCode.trim();
    const trimmedName = name.trim();

    if (!trimmedCode || !trimmedName) {
      setError("Camera code and name are required.");
      setBusy(false);
      return;
    }

    try {
      const latNum = latitude ? parseFloat(latitude) : null;
      const lonNum = longitude ? parseFloat(longitude) : null;
      const locationPayload =
        latNum !== null && !isNaN(latNum) && lonNum !== null && !isNaN(lonNum)
          ? { latitude: latNum, longitude: lonNum, quality: "approximate" as const }
          : null;

      await api.post<Camera>("/api/v1/cameras", {
        camera_code: trimmedCode,
        name: trimmedName,
        description: description.trim() || null,
        source_type: sourceType,
        manufacturer: manufacturer.trim() || null,
        model: model.trim() || null,
        manufacturer_serial: mfrSerial.trim() || null,
        camera_type: cameraType || null,
        source_category: sourceCategory || null,
        street_address: streetAddress.trim() || null,
        responsible_department: department.trim() || null,
        ownership_notes: ownershipNotes.trim() || null,
        location: locationPayload,
        is_enabled: true,
      });

      setMessage(
        `Camera draft "${trimmedName}" registered. Commission it by assigning a Ward/Zone/Locality to generate a permanent RoadGuard serial (e.g. RG-IN-OD-BBS-W001-0001).`
      );
      setShowForm(false);
      setCameraCode(""); setName(""); setDescription("");
      setManufacturer(""); setModel(""); setMfrSerial("");
      setLatitude(""); setLongitude(""); setStreetAddress("");
      setDepartment(""); setOwnershipNotes("");
      cameras.reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not register the camera.");
    } finally {
      setBusy(false);
    }
  }

  async function toggle(camera: Camera) {
    setError(null);
    setMessage(null);
    try {
      await api.post(`/api/v1/cameras/${camera.id}/${camera.is_enabled ? "disable" : "enable"}`);
      setMessage(`${camera.camera_code} ${camera.is_enabled ? "disabled" : "enabled"}.`);
      cameras.reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not change the camera state.");
    }
  }

  return (
    <>
      {qrSerial && <QrModal serial={qrSerial} onClose={() => setQrSerial(null)} />}

      <PageHeader
        title="Camera Registry"
        description="Registered authorized cameras in the municipal safety intelligence network. RTSP credentials are AES-256-GCM encrypted at rest and never returned to the browser. Permanent RoadGuard serial numbers are generated only upon commissioning."
        tone="command"
        actions={
          has("camera:manage") ? (
            <div className="flex gap-2">
              <Button
                tone="command"
                onClick={() => { setShowForm((v) => !v); if (!showForm && !cameraCode) handleGenerateCode(); }}
              >
                {showForm ? "Close form" : "Register camera"}
              </Button>
            </div>
          ) : null
        }
      />

      {/* Quick-nav strip */}
      <div className="mb-5 grid grid-cols-2 gap-3 sm:grid-cols-4">
        {[
          { href: "/command/cameras/directory", icon: <Globe className="h-4 w-4" />, label: "Geo Directory", sub: "Country → Ward drill-down" },
          { href: "/command/cameras/health", icon: <Activity className="h-4 w-4" />, label: "Camera Health", sub: "Diagnostics & connection tests" },
          { href: "/command/cameras/imports", icon: <Upload className="h-4 w-4" />, label: "CSV Imports", sub: "Bulk municipal inventory" },
          { href: "/command/evidence", icon: <Fingerprint className="h-4 w-4" />, label: "Evidence Verify", sub: "6-module image verification" },
        ].map((item) => (
          <Link
            key={item.href}
            href={item.href}
            className="glass-card rounded-[14px] p-3 flex items-start gap-2.5 hover:border-[var(--accent-primary)]/40 transition group"
          >
            <span className="mt-0.5 text-[var(--accent-copper)] group-hover:text-[var(--accent-primary)] transition-colors shrink-0">
              {item.icon}
            </span>
            <div>
              <p className="text-sm font-semibold text-[var(--text-primary)]">{item.label}</p>
              <p className="text-[11px] text-[var(--text-muted)]">{item.sub}</p>
            </div>
          </Link>
        ))}
      </div>

      {/* Registry summary strip */}
      <div className="mb-5 grid grid-cols-3 gap-3 sm:grid-cols-6">
        {[
          { label: "Total", value: REGISTRY_SUMMARY.total_cameras, color: "var(--text-primary)" },
          { label: "Commissioned", value: REGISTRY_SUMMARY.commissioned, color: "var(--accent-primary)" },
          { label: "Online", value: REGISTRY_SUMMARY.online, color: "var(--status-success)" },
          { label: "Offline", value: REGISTRY_SUMMARY.offline, color: "var(--text-muted)" },
          { label: "Config Pending", value: REGISTRY_SUMMARY.configuration_pending, color: "var(--status-warn)" },
          { label: "Error", value: REGISTRY_SUMMARY.connection_error, color: "var(--status-danger)" },
        ].map((s) => (
          <div key={s.label} className="glass-card rounded-[12px] p-3 text-center">
            <p className="text-xl font-bold" style={{ color: s.color }}>{s.value}</p>
            <p className="text-[10px] text-[var(--text-muted)] mt-0.5">{s.label}</p>
          </div>
        ))}
      </div>

      {/* Serial numbering explainer */}
      <div className="mb-5 rounded-[12px] border border-[var(--border-subtle)] bg-[var(--bg-subtle)] px-4 py-3 text-xs text-[var(--text-secondary)] flex gap-2 items-start">
        <Info className="h-4 w-4 shrink-0 mt-0.5 text-[var(--accent-copper)]" />
        <span>
          <strong>Permanent serial format:</strong>{" "}
          <code className="font-mono bg-[var(--bg-elevated)] px-1.5 py-0.5 rounded text-[var(--accent-primary)]">
            RG-&#123;COUNTRY&#125;-&#123;STATE&#125;-&#123;CITY&#125;-&#123;AREA&#125;-&#123;SEQ&#125;
          </code>{" "}
          e.g. <code className="font-mono text-[var(--accent-primary)]">RG-IN-OD-BBS-W001-0001</code>.
          Serials are generated <strong>only upon commissioning</strong> — never for draft registrations.
          A camera's serial never changes even if the camera is relocated.
        </span>
      </div>

      {/* Stream security notice */}
      <div className="mb-5 rounded-[12px] border border-[var(--border-subtle)] bg-[var(--bg-subtle)] px-4 py-3 text-xs text-[var(--text-secondary)] flex gap-2 items-start">
        <Lock className="h-4 w-4 shrink-0 mt-0.5 text-[var(--accent-primary)]" />
        <span>
          <strong>Stream credential security:</strong> RTSP URLs, passwords and credentials are AES-256-GCM encrypted at rest in the
          database. The API returns only a masked hint (e.g. <code>rtsp://***@192.168.1.10:554</code>).
          Full credentials are never returned to the browser.
        </span>
      </div>

      {message ? <AlertBanner kind="success">{message}</AlertBanner> : null}
      {error ? <AlertBanner kind="danger">{error}</AlertBanner> : null}

      {/* Registration form */}
      {showForm ? (
        <Card tone="command" className="mb-5 border-[var(--border-subtle)] shadow-xl">
          <CardHeader
            title="Register a New Camera"
            description="Add an authorized camera to the municipal safety intelligence grid. A draft is created first — commission it by assigning a geographic location to receive a permanent RoadGuard serial number."
            tone="command"
          />
          <form onSubmit={createCamera} className="grid gap-4 px-5 py-4 sm:grid-cols-2">

            {/* Section: Identity */}
            <div className="sm:col-span-2 text-[11px] font-semibold text-[var(--text-muted)] uppercase tracking-wide border-b border-[var(--border-subtle)] pb-1">
              Camera Identity
            </div>

            <Field label="Camera name / junction" tone="command" htmlFor="name" hint="Intersection or sector name">
              <Input tone="command" id="name" value={name} onChange={(e) => setName(e.target.value)}
                placeholder="e.g. Saheed Nagar Junction North" required minLength={2} />
            </Field>

            <Field label="Draft code" tone="command" htmlFor="camera_code" hint="Temporary until commissioning">
              <div className="flex gap-2">
                <Input tone="command" id="camera_code" value={cameraCode} onChange={(e) => setCameraCode(e.target.value)}
                  placeholder="e.g. DRAFT-BBS-104" required minLength={2} />
                <Button tone="command" variant="secondary" type="button" onClick={handleGenerateCode} className="px-3">
                  <RefreshCw className="h-3.5 w-3.5" />
                </Button>
              </div>
            </Field>

            <Field label="Camera type" tone="command" htmlFor="camera_type">
              <Select id="camera_type" value={cameraType} onChange={(e) => setCameraType(e.target.value)}>
                <option value="fixed_dome">Fixed Dome</option>
                <option value="ptz">PTZ (Pan-Tilt-Zoom)</option>
                <option value="bullet">Bullet</option>
                <option value="fisheye">Fisheye</option>
                <option value="box">Box Camera</option>
                <option value="mobile">Mobile / Vehicle-mounted</option>
                <option value="drone">Drone / Aerial</option>
                <option value="other">Other</option>
              </Select>
            </Field>

            <Field label="Source category" tone="command" htmlFor="source_category">
              <Select id="source_category" value={sourceCategory} onChange={(e) => setSourceCategory(e.target.value)}>
                <option value="municipal_cctv">Municipal Government CCTV</option>
                <option value="traffic_police">Traffic Police CCTV</option>
                <option value="private_authorized">Private Authorized CCTV</option>
                <option value="institutional">Registered Institutional CCTV</option>
                <option value="other">Other Authorized Source</option>
              </Select>
            </Field>

            {/* Section: Hardware */}
            <div className="sm:col-span-2 text-[11px] font-semibold text-[var(--text-muted)] uppercase tracking-wide border-b border-[var(--border-subtle)] pb-1 mt-2">
              Hardware & Manufacturer
            </div>

            <Field label="Manufacturer" tone="command" htmlFor="manufacturer">
              <Input tone="command" id="manufacturer" value={manufacturer} onChange={(e) => setManufacturer(e.target.value)}
                placeholder="e.g. Hikvision, Axis, Dahua" />
            </Field>

            <Field label="Model" tone="command" htmlFor="model">
              <Input tone="command" id="model" value={model} onChange={(e) => setModel(e.target.value)}
                placeholder="e.g. DS-2CD2143G2-I" />
            </Field>

            <Field label="Manufacturer serial number" tone="command" htmlFor="mfr_serial"
              hint="Used for duplicate detection in CSV imports">
              <Input tone="command" id="mfr_serial" value={mfrSerial} onChange={(e) => setMfrSerial(e.target.value)}
                placeholder="e.g. HKV-2024-XJ9930" />
            </Field>

            <Field label="Stream connection type" tone="command" htmlFor="source_type">
              <Select id="source_type" value={sourceType}
                onChange={(e) => setSourceType(e.target.value as "upload_association" | "demo_replay")}>
                <option value="upload_association">Upload Association (batch / citizen footage)</option>
                <option value="demo_replay">Simulated Live / Demo Replay</option>
              </Select>
            </Field>

            {/* Section: Location */}
            <div className="sm:col-span-2 text-[11px] font-semibold text-[var(--text-muted)] uppercase tracking-wide border-b border-[var(--border-subtle)] pb-1 mt-2">
              Geographic Location (WGS84)
            </div>

            <Field label="Street / installation address" tone="command" htmlFor="street_address" hint="As per municipal records">
              <Input tone="command" id="street_address" value={streetAddress} onChange={(e) => setStreetAddress(e.target.value)}
                placeholder="e.g. Near Bus Stop, Saheed Nagar, Ward 001" />
            </Field>

            <Field label="Responsible department" tone="command" htmlFor="department">
              <Input tone="command" id="department" value={department} onChange={(e) => setDepartment(e.target.value)}
                placeholder="e.g. BMC Traffic Safety Cell" />
            </Field>

            {/* Coordinates Section */}
            <div className="sm:col-span-2 rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-secondary)]/50 p-3">
              <div className="flex items-center justify-between mb-2">
                <span className="text-xs font-semibold text-[var(--text-primary)] flex items-center gap-1.5">
                  <MapPin className="h-3.5 w-3.5 text-[var(--accent-copper)]" />
                  GPS Coordinates
                </span>
                <Button tone="command" variant="secondary" type="button" onClick={handleAutoFillLocation}
                  className="text-xs py-1 px-2.5 flex items-center gap-1">
                  <Navigation className="h-3 w-3 text-[var(--accent-primary)]" />
                  Use {currentLocation.name}
                </Button>
              </div>
              <div className="grid gap-3 sm:grid-cols-2">
                <div>
                  <label htmlFor="latitude" className="block text-[11px] font-medium text-[var(--text-secondary)] mb-1">Latitude</label>
                  <Input tone="command" id="latitude" type="number" step="0.000001" value={latitude}
                    onChange={(e) => setLatitude(e.target.value)} placeholder="e.g. 20.298500" />
                </div>
                <div>
                  <label htmlFor="longitude" className="block text-[11px] font-medium text-[var(--text-secondary)] mb-1">Longitude</label>
                  <Input tone="command" id="longitude" type="number" step="0.000001" value={longitude}
                    onChange={(e) => setLongitude(e.target.value)} placeholder="e.g. 85.837800" />
                </div>
              </div>
            </div>

            <div className="sm:col-span-2">
              <Field label="Ownership / authorization notes" tone="command" htmlFor="ownership_notes"
                hint="Confirm authorization before configuring RTSP">
                <Textarea tone="command" id="ownership_notes" value={ownershipNotes}
                  onChange={(e) => setOwnershipNotes(e.target.value)}
                  placeholder="e.g. Camera owned by BMC Traffic Safety Cell. MoU signed 2024-10-15." rows={2} />
              </Field>
            </div>

            <div className="sm:col-span-2">
            <Field label="Description / coverage notes" tone="command" htmlFor="description">
              <Textarea tone="command" id="description" value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="e.g. 4-way intersection overlooking high-pedestrian crossing" rows={2} />
            </Field>
            </div>

            <div className="sm:col-span-2 rounded-[10px] border border-[var(--status-warn-border)] bg-[var(--status-warn-bg)] px-3 py-2 text-[11px] text-[var(--status-warn)] flex gap-2">
              <Info className="h-3.5 w-3.5 shrink-0 mt-0.5" />
              <span>
                This creates a <strong>draft registration</strong>. A permanent RoadGuard serial number is allocated
                only when you commission the camera by assigning it to a Ward, Zone, or Locality.
              </span>
            </div>

            <div className="sm:col-span-2 flex justify-end gap-3 pt-2">
              <Button tone="command" variant="secondary" type="button" onClick={() => setShowForm(false)}>Cancel</Button>
              <Button tone="command" type="submit" disabled={busy}>
                {busy ? "Registering…" : "Create Draft Registration"}
              </Button>
            </div>
          </form>
        </Card>
      ) : null}

      {/* Camera table */}
      <Card tone="command">
        <CardHeader
          title="Registered cameras"
          description={`${cameras.data?.length ?? 0} in municipal network. Permanent RoadGuard serials shown where commissioned.`}
          tone="command"
          actions={
            <Link href="/command/cameras/imports"
              className="inline-flex items-center gap-1.5 text-xs text-[var(--accent-primary)] hover:underline font-medium">
              <Upload className="h-3.5 w-3.5" /> Bulk CSV Import
            </Link>
          }
        />
        {cameras.loading ? (
          <LoadingRows tone="command" />
        ) : cameras.error ? (
          <ErrorState tone="command" message={cameras.error} onRetry={cameras.reload} />
        ) : (
          <DataTable
            tone="command"
            head={["RG Serial / Code", "Name", "Type / Source", "Connection", "Location", "Last seen", "Actions"]}
            empty="No cameras registered yet."
          >
            {(cameras.data ?? []).map((camera) => (
              <Row key={camera.id} tone="command">
                <td className="px-4 py-3">
                  {/* Show roadguard_serial if commissioned, else draft code in amber */}
                  {(camera as Camera & { roadguard_serial?: string }).roadguard_serial ? (
                    <span className="font-mono text-xs font-bold text-[var(--accent-primary)]">
                      {(camera as Camera & { roadguard_serial?: string }).roadguard_serial}
                    </span>
                  ) : (
                    <span className="font-mono text-xs text-[var(--status-warn)]">
                      {camera.camera_code}
                      <span className="ml-1 text-[10px] opacity-70">(draft)</span>
                    </span>
                  )}
                </td>
                <td className="px-4 py-3 font-medium text-[var(--text-primary)]">{camera.name}</td>
                <td className="px-4 py-3 text-xs text-[var(--text-secondary)]">
                  <div>{humanise((camera as Camera & { camera_type?: string }).camera_type ?? "")}</div>
                  <div className="text-[var(--text-muted)] capitalize">{camera.source_type.replace(/_/g, " ")}</div>
                </td>
                <td className="px-4 py-3">
                  <StatusBadge status={camera.connection_status} />
                </td>
                <td className="px-4 py-3 font-mono text-xs text-[var(--text-secondary)]">
                  {camera.location
                    ? formatCoordinates(camera.location.latitude, camera.location.longitude)
                    : "Not surveyed"}
                </td>
                <td className="px-4 py-3 text-xs text-[var(--text-secondary)]">
                  {formatDateTime(camera.last_seen_at)}
                </td>
                <td className="px-4 py-3 text-right">
                  <div className="flex justify-end gap-3 items-center">
                    <a
                      href={`/command/monitoring?camera=${camera.id}`}
                      className="inline-flex items-center gap-1 text-xs font-medium text-[var(--accent-primary)] hover:underline"
                    >
                      <Video className="h-3 w-3" /> Monitor
                    </a>
                    {/* QR Code button — only for commissioned cameras */}
                    {(camera as Camera & { roadguard_serial?: string }).roadguard_serial && (
                      <button
                        type="button"
                        onClick={() => setQrSerial((camera as Camera & { roadguard_serial?: string }).roadguard_serial!)}
                        className="inline-flex items-center gap-1 text-xs text-[var(--text-secondary)] hover:text-[var(--accent-primary)] hover:underline"
                        title="Show QR code"
                      >
                        <QrCode className="h-3 w-3" /> QR
                      </button>
                    )}
                    {has("camera:manage") ? (
                      <button
                        type="button"
                        onClick={() => void toggle(camera)}
                        className="text-xs text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:underline"
                      >
                        {camera.is_enabled ? "Disable" : "Enable"}
                      </button>
                    ) : null}
                  </div>
                </td>
              </Row>
            ))}
          </DataTable>
        )}
      </Card>

      {/* Links to sub-pages */}
      <div className="mt-5 grid gap-3 sm:grid-cols-3">
        <Link href="/command/cameras/directory"
          className="glass-card rounded-[14px] p-4 flex items-center gap-3 hover:border-[var(--accent-primary)]/40 transition group">
          <Globe className="h-5 w-5 text-[var(--accent-copper)] group-hover:text-[var(--accent-primary)] transition-colors" />
          <div>
            <p className="text-sm font-semibold text-[var(--text-primary)]">Geographic Directory</p>
            <p className="text-[11px] text-[var(--text-muted)]">Drill from Country to Ward</p>
          </div>
          <ExternalLink className="h-3.5 w-3.5 text-[var(--text-muted)] ml-auto" />
        </Link>
        <Link href="/command/cameras/health"
          className="glass-card rounded-[14px] p-4 flex items-center gap-3 hover:border-[var(--accent-primary)]/40 transition group">
          <Activity className="h-5 w-5 text-[var(--accent-copper)] group-hover:text-[var(--accent-primary)] transition-colors" />
          <div>
            <p className="text-sm font-semibold text-[var(--text-primary)]">Camera Health</p>
            <p className="text-[11px] text-[var(--text-muted)]">Test connections & diagnostics</p>
          </div>
          <ExternalLink className="h-3.5 w-3.5 text-[var(--text-muted)] ml-auto" />
        </Link>
        <Link href="/command/evidence"
          className="glass-card rounded-[14px] p-4 flex items-center gap-3 hover:border-[var(--accent-primary)]/40 transition group">
          <Fingerprint className="h-5 w-5 text-[var(--accent-copper)] group-hover:text-[var(--accent-primary)] transition-colors" />
          <div>
            <p className="text-sm font-semibold text-[var(--text-primary)]">Evidence Verification</p>
            <p className="text-[11px] text-[var(--text-muted)]">6-module image analysis</p>
          </div>
          <ExternalLink className="h-3.5 w-3.5 text-[var(--text-muted)] ml-auto" />
        </Link>
      </div>
    </>
  );
}
