"use client";

import { useState } from "react";
import {
  Card,
  CardHeader,
  PageHeader,
  StatusBadge,
} from "@/components/ui";
import {
  Globe,
  ChevronRight,
  MapPin,
  Camera,
  CheckCircle2,
  AlertCircle,
  Clock,
  Home,
} from "lucide-react";

// ─── Static demo hierarchy ────────────────────────────────────────────────────
type Level = "country" | "state" | "district" | "city" | "zone" | "ward" | "locality";

interface LocationNode {
  id: string;
  code: string;
  name: string;
  level: Level;
  full_path: string;
  registered_cameras: number;
  online: number;
  offline: number;
  connection_error: number;
  children?: LocationNode[];
  coverage_status: "verified_complete" | "partial" | "unknown";
  official_source?: string;
}

const DEMO_TREE: LocationNode[] = [
  {
    id: "IN",
    code: "IN",
    name: "India",
    level: "country",
    full_path: "India",
    registered_cameras: 12,
    online: 3,
    offline: 7,
    connection_error: 2,
    coverage_status: "partial",
    children: [
      {
        id: "OD",
        code: "OD",
        name: "Odisha",
        level: "state",
        full_path: "India / Odisha",
        registered_cameras: 8,
        online: 2,
        offline: 5,
        connection_error: 1,
        coverage_status: "partial",
        official_source: "Odisha Smart City Mission",
        children: [
          {
            id: "KHD",
            code: "KHD",
            name: "Khordha District",
            level: "district",
            full_path: "India / Odisha / Khordha",
            registered_cameras: 8,
            online: 2,
            offline: 5,
            connection_error: 1,
            coverage_status: "partial",
            children: [
              {
                id: "BBS",
                code: "BBS",
                name: "Bhubaneswar Municipal Corporation",
                level: "city",
                full_path: "India / Odisha / Khordha / Bhubaneswar",
                registered_cameras: 8,
                online: 2,
                offline: 5,
                connection_error: 1,
                coverage_status: "partial",
                official_source: "BMC Camera Registry 2024",
                children: [
                  {
                    id: "BBS-Z1",
                    code: "Z1",
                    name: "Central Zone",
                    level: "zone",
                    full_path: "India / Odisha / Khordha / Bhubaneswar / Central Zone",
                    registered_cameras: 5,
                    online: 2,
                    offline: 3,
                    connection_error: 0,
                    coverage_status: "verified_complete",
                    children: [
                      {
                        id: "BBS-W001",
                        code: "W001",
                        name: "Ward 001 — Saheed Nagar",
                        level: "ward",
                        full_path: "India / Odisha / Khordha / Bhubaneswar / Central Zone / Ward 001",
                        registered_cameras: 2,
                        online: 1,
                        offline: 1,
                        connection_error: 0,
                        coverage_status: "verified_complete",
                      },
                      {
                        id: "BBS-W002",
                        code: "W002",
                        name: "Ward 002 — Master Canteen",
                        level: "ward",
                        full_path: "India / Odisha / Khordha / Bhubaneswar / Central Zone / Ward 002",
                        registered_cameras: 3,
                        online: 1,
                        offline: 2,
                        connection_error: 0,
                        coverage_status: "partial",
                      },
                    ],
                  },
                  {
                    id: "BBS-Z2",
                    code: "Z2",
                    name: "South Zone",
                    level: "zone",
                    full_path: "India / Odisha / Khordha / Bhubaneswar / South Zone",
                    registered_cameras: 3,
                    online: 0,
                    offline: 2,
                    connection_error: 1,
                    coverage_status: "unknown",
                  },
                ],
              },
            ],
          },
        ],
      },
      {
        id: "DL",
        code: "DL",
        name: "Delhi",
        level: "state",
        full_path: "India / Delhi",
        registered_cameras: 4,
        online: 1,
        offline: 2,
        connection_error: 1,
        coverage_status: "partial",
        official_source: "NDMC Camera Registry",
        children: [
          {
            id: "NDL",
            code: "NDL",
            name: "New Delhi District",
            level: "district",
            full_path: "India / Delhi / New Delhi District",
            registered_cameras: 4,
            online: 1,
            offline: 2,
            connection_error: 1,
            coverage_status: "partial",
            children: [
              {
                id: "NDMC",
                code: "NDMC",
                name: "New Delhi Municipal Council",
                level: "city",
                full_path: "India / Delhi / New Delhi District / NDMC",
                registered_cameras: 4,
                online: 1,
                offline: 2,
                connection_error: 1,
                coverage_status: "partial",
                children: [
                  {
                    id: "CP",
                    code: "CP",
                    name: "Connaught Place Locality",
                    level: "locality",
                    full_path: "India / Delhi / New Delhi District / NDMC / Connaught Place",
                    registered_cameras: 4,
                    online: 1,
                    offline: 2,
                    connection_error: 1,
                    coverage_status: "partial",
                  },
                ],
              },
            ],
          },
        ],
      },
    ],
  },
];

const LEVEL_COLORS: Record<Level, string> = {
  country: "var(--accent-primary)",
  state: "var(--accent-copper)",
  district: "var(--accent-champagne)",
  city: "var(--status-info)",
  zone: "var(--status-success)",
  ward: "var(--text-secondary)",
  locality: "var(--text-muted)",
};

const COVERAGE_ICON: Record<string, React.ReactNode> = {
  verified_complete: <CheckCircle2 className="h-3.5 w-3.5 text-[var(--status-success)]" />,
  partial: <Clock className="h-3.5 w-3.5 text-[var(--status-warn)]" />,
  unknown: <AlertCircle className="h-3.5 w-3.5 text-[var(--text-muted)]" />,
};

function LocationRow({
  node,
  depth = 0,
  breadcrumb,
  onDrill,
}: {
  node: LocationNode;
  depth: number;
  breadcrumb: string[];
  onDrill: (node: LocationNode, breadcrumb: string[]) => void;
}) {
  const hasChildren = !!node.children?.length;
  const levelColor = LEVEL_COLORS[node.level];
  return (
    <div
      className={`group flex items-center gap-3 px-4 py-3 border-b border-[var(--border-subtle)] transition hover:bg-[var(--bg-hover)] cursor-pointer ${hasChildren ? "" : "opacity-85"}`}
      style={{ paddingLeft: `${16 + depth * 20}px` }}
      onClick={() => hasChildren && onDrill(node, [...breadcrumb, node.name])}
    >
      <span
        className="shrink-0 inline-block h-2 w-2 rounded-full"
        style={{ backgroundColor: levelColor }}
      />
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2">
          <span className="font-mono text-[11px] font-semibold text-[var(--text-muted)]">{node.code}</span>
          <span className="text-sm font-medium text-[var(--text-primary)] truncate">{node.name}</span>
          <span className="text-[10px] text-[var(--text-muted)] capitalize hidden sm:inline">{node.level}</span>
        </div>
        <p className="text-[11px] text-[var(--text-muted)] truncate">{node.full_path}</p>
      </div>

      <div className="shrink-0 flex items-center gap-4 text-xs">
        <div className="text-center hidden sm:block">
          <p className="font-semibold text-[var(--text-primary)]">{node.registered_cameras}</p>
          <p className="text-[10px] text-[var(--text-muted)]">Registered</p>
        </div>
        <div className="text-center hidden md:block">
          <p className="font-semibold" style={{ color: "var(--status-success)" }}>{node.online}</p>
          <p className="text-[10px] text-[var(--text-muted)]">Online</p>
        </div>
        <div className="text-center hidden md:block">
          <p className="font-semibold text-[var(--text-secondary)]">{node.offline}</p>
          <p className="text-[10px] text-[var(--text-muted)]">Offline</p>
        </div>
        {node.connection_error > 0 && (
          <div className="text-center hidden lg:block">
            <p className="font-semibold" style={{ color: "var(--status-danger)" }}>{node.connection_error}</p>
            <p className="text-[10px] text-[var(--text-muted)]">Error</p>
          </div>
        )}
        <div className="flex items-center gap-1 text-[11px] text-[var(--text-muted)]">
          {COVERAGE_ICON[node.coverage_status]}
          <span className="hidden lg:inline capitalize">{node.coverage_status.replace(/_/g, " ")}</span>
        </div>
        {hasChildren && (
          <ChevronRight className="h-4 w-4 text-[var(--text-muted)] group-hover:text-[var(--accent-primary)] transition-colors" />
        )}
      </div>
    </div>
  );
}

function flattenWithDepth(
  nodes: LocationNode[],
  depth = 0,
  currentPath: string[] = []
): Array<{ node: LocationNode; depth: number; breadcrumb: string[] }> {
  const result: Array<{ node: LocationNode; depth: number; breadcrumb: string[] }> = [];
  for (const node of nodes) {
    result.push({ node, depth, breadcrumb: currentPath });
    if (node.children) {
      result.push(...flattenWithDepth(node.children, depth + 1, [...currentPath, node.name]));
    }
  }
  return result;
}

export default function GeographicDirectoryPage() {
  const [drillPath, setDrillPath] = useState<string[]>([]);

  function findNodeByPath(nodes: LocationNode[], path: string[]): LocationNode[] {
    if (path.length === 0) return nodes;
    const target = nodes.find((n) => n.name === path[0]);
    if (!target) return nodes;
    return findNodeByPath(target.children ?? [], path.slice(1));
  }

  const displayNodes = findNodeByPath(DEMO_TREE, drillPath);
  const flatRows = flattenWithDepth(displayNodes, 0, drillPath);

  const totalRegistered = DEMO_TREE.reduce((sum, n) => sum + n.registered_cameras, 0);
  const totalOnline = DEMO_TREE.reduce((sum, n) => sum + n.online, 0);

  return (
    <>
      <PageHeader
        title="Geographic Camera Directory"
        description="Drill from Country → State → District → City → Zone → Ward → Locality. Camera counts represent ROADGUARD AI registered inventory only — not total physical cameras in a city unless coverage is marked Verified Complete."
        tone="command"
      />

      {/* Accuracy Notice */}
      <div className="mb-5 rounded-[12px] border border-[var(--status-warn-border)] bg-[var(--status-warn-bg)] px-4 py-3 text-xs text-[var(--status-warn)] flex gap-2 items-start">
        <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" />
        <span>
          <strong>REGISTERED CAMERAS ONLY.</strong> Directory figures represent authorized registrations and verified municipal inventory imports.
          Counts do not reflect total physical infrastructure unless inventory coverage is marked <em>Verified Complete</em>.
        </span>
      </div>

      {/* Stats Strip */}
      <div className="mb-5 grid grid-cols-2 gap-3 sm:grid-cols-4">
        {[
          { label: "Countries", value: "1", color: "var(--accent-primary)" },
          { label: "States / UTs", value: "2", color: "var(--accent-copper)" },
          { label: "Registered Cameras", value: String(totalRegistered), color: "var(--text-primary)" },
          { label: "Currently Online", value: String(totalOnline), color: "var(--status-success)" },
        ].map((s) => (
          <div key={s.label} className="glass-card rounded-[14px] p-4 text-center">
            <p className="text-2xl font-bold" style={{ color: s.color }}>{s.value}</p>
            <p className="text-[11px] text-[var(--text-muted)] mt-1">{s.label}</p>
          </div>
        ))}
      </div>

      {/* Breadcrumb Trail */}
      <div className="mb-3 flex items-center gap-1.5 flex-wrap text-sm">
        <button
          onClick={() => setDrillPath([])}
          className="flex items-center gap-1 text-[var(--accent-primary)] hover:underline font-medium"
        >
          <Home className="h-3.5 w-3.5" /> All
        </button>
        {drillPath.map((crumb, i) => (
          <span key={crumb} className="flex items-center gap-1.5">
            <ChevronRight className="h-3.5 w-3.5 text-[var(--text-muted)]" />
            <button
              onClick={() => setDrillPath(drillPath.slice(0, i + 1))}
              className="text-[var(--text-secondary)] hover:text-[var(--accent-primary)] hover:underline"
            >
              {crumb}
            </button>
          </span>
        ))}
      </div>

      {/* Directory Table */}
      <Card tone="command">
        <CardHeader
          title="Location Hierarchy"
          description="Click any row with children to drill into that location."
          tone="command"
        />

        {/* Column headers */}
        <div className="flex items-center gap-3 px-4 py-2 border-b border-[var(--border-subtle)] bg-[var(--bg-subtle)] text-[11px] font-semibold text-[var(--text-muted)] uppercase tracking-wide">
          <span className="flex-1">Location</span>
          <span className="hidden sm:block w-20 text-center">Total</span>
          <span className="hidden md:block w-16 text-center">Online</span>
          <span className="hidden md:block w-16 text-center">Offline</span>
          <span className="hidden lg:block w-16 text-center">Errors</span>
          <span className="hidden lg:block w-28 text-center">Coverage</span>
          <span className="w-4" />
        </div>

        {flatRows.length === 0 ? (
          <div className="px-6 py-10 text-center text-sm text-[var(--text-muted)]">
            No sub-locations registered under this area yet.
          </div>
        ) : (
          flatRows.map(({ node, depth, breadcrumb }) => (
            <LocationRow
              key={node.id}
              node={node}
              depth={depth}
              breadcrumb={breadcrumb}
              onDrill={(n, bc) => setDrillPath(bc)}
            />
          ))
        )}
      </Card>

      {/* Legend */}
      <div className="mt-4 flex flex-wrap gap-4 text-[11px] text-[var(--text-muted)]">
        {Object.entries(LEVEL_COLORS).map(([level, color]) => (
          <span key={level} className="flex items-center gap-1.5">
            <span className="h-2 w-2 rounded-full" style={{ backgroundColor: color }} />
            <span className="capitalize">{level}</span>
          </span>
        ))}
      </div>
    </>
  );
}
