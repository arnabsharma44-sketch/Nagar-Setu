"""Video manipulation, temporal splicing, freeze-frame, and region anomaly detection."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import cv2
import numpy as np

from ai_engine.forensics.fingerprints import dhash_bgr, hamming_distance
from ai_engine.forensics.metadata import ExtendedVideoMetadata

TOOL_NAME = "roadguard-temporal-manipulation-analyzer"
TOOL_VERSION = "1.0.0"

_KNOWN_EDITORS = {
    "davinci resolve",
    "premiere",
    "premier",
    "final cut",
    "sony vegas",
    "capcut",
    "kdenlive",
    "openshot",
    "after effects",
    "shotcut",
    "imovie",
}

_BENIGN_TRANSCODERS = {
    "lavf",
    "handbrake",
    "x264",
    "x265",
    "libx264",
    "libx265",
    "ffmpeg",
    "whatsapp",
    "telegram",
}


@dataclass
class ManipulationFinding:
    code: str
    severity: str  # info | advisory | suspicious
    description: str
    timestamps: list[float] = field(default_factory=list)
    region_bbox_norm: tuple[float, float, float, float] | None = None


@dataclass
class ManipulationAnalysisResult:
    status: str  # CONSISTENT | MANIPULATION_INDICATORS_DETECTED | INCONCLUSIVE | INSUFFICIENT_EVIDENCE
    temporal_status: str  # CONSISTENT | INCONSISTENT | INSUFFICIENT_EVIDENCE
    explanation: str
    temporal_explanation: str
    confidence: float | None = None
    findings: list[ManipulationFinding] = field(default_factory=list)
    flagged_timestamps: list[float] = field(default_factory=list)
    cut_timestamps: list[float] = field(default_factory=list)
    freeze_timestamps: list[float] = field(default_factory=list)
    supporting_data: dict[str, Any] = field(default_factory=dict)
    limitations: list[str] = field(default_factory=list)


def _hsv_histogram(frame: np.ndarray) -> np.ndarray:
    small = cv2.resize(frame, (160, 90), interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
    hist = cv2.calcHist([hsv], [0, 1], None, [24, 16], [0, 180, 0, 256])
    cv2.normalize(hist, hist, alpha=1.0, beta=0.0, norm_type=cv2.NORM_L1)
    return hist


def _tile_noise_outlier(frame: np.ndarray) -> tuple[bool, float, tuple[float, float, float, float] | None]:
    """Check if one 4x4 grid tile has anomalous high-frequency residual compared to scene median."""
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame
    small = cv2.resize(gray, (256, 144), interpolation=cv2.INTER_AREA)
    lap = np.abs(cv2.Laplacian(small, cv2.CV_32F, ksize=3))
    h, w = lap.shape
    rows, cols = 4, 4
    th, tw = h // rows, w // cols
    stds: list[tuple[float, int, int]] = []
    for r in range(rows):
        for c in range(cols):
            patch = lap[r * th : (r + 1) * th, c * tw : (c + 1) * tw]
            stds.append((float(np.mean(patch)), r, c))
    vals = [s[0] for s in stds]
    med = float(np.median(vals))
    if med < 2.0:  # Very blurry / flat scene — skip to avoid division noise
        return False, 1.0, None
    # Detect unnaturally smooth (blurred patch ratio < 0.08) or unnaturally sharp pasted patch (> 6.0x median)
    min_val, mr, mc = min(stds, key=lambda x: x[0])
    max_val, xr, xc = max(stds, key=lambda x: x[0])
    if max_val / med > 6.5 and max_val > 18.0:
        bbox = (
            round(xc / cols, 3),
            round(xr / rows, 3),
            round((xc + 1) / cols, 3),
            round((xr + 1) / rows, 3),
        )
        return True, round(max_val / med, 2), bbox
    if min_val / med < 0.07 and med > 8.0:
        bbox = (
            round(mc / cols, 3),
            round(mr / rows, 3),
            round((mc + 1) / cols, 3),
            round((mr + 1) / rows, 3),
        )
        return True, round(med / max(min_val, 0.01), 2), bbox
    return False, round(max_val / med, 2), None


def analyze_video_manipulation(
    dense_frames: list[tuple[int, float, np.ndarray]],
    meta: ExtendedVideoMetadata,
) -> ManipulationAnalysisResult:
    """Analyze packet timing, scene cuts, freeze/looped segments, encoder tags, and spatial patches."""
    limitations = [
        "Ordinary compression (e.g., WhatsApp re-encoding, dashcam segmentation) or benign trimming can alter encoder tags and bitrates.",
        "Dashcam motion blur or fixed CCTV night noise can produce transient tile Laplacian variance differences.",
        "Scene cuts inside an incident compilation video may represent legitimate multi-angle editing rather than tampering.",
    ]

    if meta.errors and meta.duration_seconds is None:
        return ManipulationAnalysisResult(
            status="INSUFFICIENT_EVIDENCE",
            temporal_status="INSUFFICIENT_EVIDENCE",
            explanation="Container could not be parsed cleanly for manipulation analysis.",
            temporal_explanation="Video decoding failed before frame-sequence inspection.",
            supporting_data={"errors": meta.errors},
            limitations=limitations,
        )

    if len(dense_frames) < 4:
        return ManipulationAnalysisResult(
            status="INSUFFICIENT_EVIDENCE",
            temporal_status="INSUFFICIENT_EVIDENCE",
            explanation="Too few decodable frames (< 4) for temporal manipulation analysis.",
            temporal_explanation="Clip lacks enough decoded frames to measure inter-frame continuity.",
            supporting_data={"decoded_samples": len(dense_frames)},
            limitations=limitations,
        )

    findings: list[ManipulationFinding] = []
    cut_ts: list[float] = []
    freeze_ts: list[float] = []
    loop_ts: list[float] = []
    patch_ts: list[float] = []

    # 1. Encoder tag classification (explicitly separates benign muxers from NLE editors)
    enc_text = " ".join(filter(None, [meta.encoder_tag, meta.writing_app])).lower()
    editor_hit = next((ed for ed in _KNOWN_EDITORS if ed in enc_text), None)
    benign_mux = next((tr for tr in _BENIGN_TRANSCODERS if tr in enc_text), None)
    if editor_hit:
        findings.append(
            ManipulationFinding(
                code="nle_editor_signature",
                severity="advisory",
                description=(
                    f"Container tags reference video editing software ('{meta.encoder_tag or meta.writing_app}'). "
                    "May reflect benign trimming/export or post-capture editing."
                ),
            )
        )
    elif benign_mux:
        findings.append(
            ManipulationFinding(
                code="standard_transcoder_signature",
                severity="info",
                description=(
                    f"Standard transcode/messaging encoder signature ('{meta.encoder_tag or meta.writing_app}'); "
                    "not treated as manipulation evidence by itself."
                ),
            )
        )

    # 2. Packet timing & PTS discontinuities
    if meta.packet_stats.pts_backwards_jumps > 0:
        findings.append(
            ManipulationFinding(
                code="pts_backwards_jump",
                severity="suspicious",
                description=f"Detected {meta.packet_stats.pts_backwards_jumps} non-monotonic presentation timestamp jump(s).",
            )
        )
    if meta.packet_stats.pts_gap_timestamps:
        findings.append(
            ManipulationFinding(
                code="pts_frame_gap",
                severity="advisory",
                description=(
                    f"Detected {len(meta.packet_stats.pts_gap_timestamps)} irregular presentation timestamp gap(s) "
                    "indicating dropped frames or trimmed boundaries."
                ),
                timestamps=meta.packet_stats.pts_gap_timestamps[:10],
            )
        )

    # 3. Frame sequence checks: hard cuts, freezes, repeated segments, localized spatial patch variance
    prev_hist = _hsv_histogram(dense_frames[0][2])
    prev_bgr = cv2.resize(dense_frames[0][2], (160, 90), interpolation=cv2.INTER_AREA).astype(np.float32)
    prev_gray = cv2.cvtColor(prev_bgr.astype(np.uint8), cv2.COLOR_BGR2GRAY).astype(np.float32)

    mad_series: list[float] = []
    hist_diffs: list[float] = []
    consecutive_frozen = 0
    seen_hashes: list[tuple[float, str]] = [(dense_frames[0][1], dhash_bgr(dense_frames[0][2]))]
    patch_hits_consecutive = 0
    last_patch_bbox: tuple[float, float, float, float] | None = None

    for idx in range(1, len(dense_frames)):
        _, ts, frame = dense_frames[idx]
        hist = _hsv_histogram(frame)
        bgr = cv2.resize(frame, (160, 90), interpolation=cv2.INTER_AREA).astype(np.float32)
        gray = cv2.cvtColor(bgr.astype(np.uint8), cv2.COLOR_BGR2GRAY).astype(np.float32)

        color_mad = float(np.mean(np.abs(bgr - prev_bgr)))
        luma_mad = float(np.mean(np.abs(gray - prev_gray)))
        mad = max(luma_mad, color_mad)
        h_diff = float(cv2.compareHist(prev_hist, hist, cv2.HISTCMP_BHATTACHARYYA))
        mad_series.append(mad)
        hist_diffs.append(h_diff)

        # Hard scene cut / splice: large histogram jump AND significant BGR/luma pixel jump
        if h_diff > 0.36 and mad > 16.0:
            cut_ts.append(round(ts, 2))

        # Exact/near-exact repeated frame (freeze) when overall clip has motion
        if mad < 0.12:
            consecutive_frozen += 1
            if consecutive_frozen == 3:
                freeze_ts.append(round(ts, 2))
        else:
            consecutive_frozen = 0

        # Non-adjacent repeated frame loop detection (requires non-blank frame with edge structure)
        edge_energy = float(np.mean(np.abs(cv2.Laplacian(gray.astype(np.uint8), cv2.CV_32F))))
        fh = dhash_bgr(frame)
        if edge_energy > 4.0:
            for prev_t, prev_h in seen_hashes[:-3]:
                dist = hamming_distance(fh, prev_h)
                if dist is not None and dist <= 1 and (ts - prev_t) > 1.5 and mad > 0.5:
                    if not loop_ts or (ts - loop_ts[-1]) > 1.0:
                        loop_ts.append(round(ts, 2))
                    break
        seen_hashes.append((ts, fh))

        # Persistent spatial tile noise anomaly across >= 3 consecutive frames
        hit, _ratio, bbox = _tile_noise_outlier(frame)
        if hit:
            patch_hits_consecutive += 1
            last_patch_bbox = bbox
            if patch_hits_consecutive == 3:
                patch_ts.append(round(ts, 2))
        else:
            patch_hits_consecutive = 0

        prev_hist = hist
        prev_bgr = bgr
        prev_gray = gray

    # Suppress freeze warning if the ENTIRE clip is a static CCTV feed (never moved!)
    max_mad = max(mad_series) if mad_series else 0.0
    if max_mad < 0.8:
        freeze_ts.clear()

    if cut_ts:
        findings.append(
            ManipulationFinding(
                code="suspicious_scene_transitions",
                severity="suspicious",
                description=(
                    f"Detected {len(cut_ts)} abrupt scene transition(s) / potential splice cut(s) "
                    "where histogram and spatial structure change discontinuously."
                ),
                timestamps=cut_ts[:15],
            )
        )
    if freeze_ts:
        findings.append(
            ManipulationFinding(
                code="repeated_frozen_frames",
                severity="advisory",
                description=(
                    f"Detected {len(freeze_ts)} frozen/repeated frame sequence(s) inside moving footage "
                    "(possible frame hold, loop, or stream stall)."
                ),
                timestamps=freeze_ts[:15],
            )
        )
    if loop_ts:
        findings.append(
            ManipulationFinding(
                code="non_adjacent_frame_repetition",
                severity="suspicious",
                description=(
                    f"Detected {len(loop_ts)} non-adjacent identical frame cluster(s) suggesting looped or inserted segments."
                ),
                timestamps=loop_ts[:15],
            )
        )
    if patch_ts:
        findings.append(
            ManipulationFinding(
                code="localized_region_noise_anomaly",
                severity="advisory",
                description=(
                    "Detected persistent spatial noise-floor disparity in a localized image region "
                    "across consecutive frames (possible blurred/masked/pasted region)."
                ),
                timestamps=patch_ts[:10],
                region_bbox_norm=last_patch_bbox,
            )
        )

    suspicious_findings = [f for f in findings if f.severity == "suspicious"]
    advisory_findings = [f for f in findings if f.severity == "advisory"]
    flagged_timestamps = sorted({*cut_ts, *freeze_ts, *loop_ts, *patch_ts, *meta.packet_stats.pts_gap_timestamps[:5]})

    # Temporal consistency check result
    if meta.packet_stats.pts_backwards_jumps > 0 or cut_ts or loop_ts:
        temporal_status = "INCONSISTENT"
        temporal_explanation = (
            "Temporal discontinuities identified: "
            + "; ".join(f.description for f in findings if f.code in {"pts_backwards_jump", "pts_frame_gap", "suspicious_scene_transitions", "non_adjacent_frame_repetition"})
        )
    elif freeze_ts or meta.packet_stats.pts_gap_timestamps:
        temporal_status = "INCONSISTENT"
        temporal_explanation = (
            "Minor temporal irregularities observed (frame hold/gap). May reflect camera stream drops or editing."
        )
    else:
        temporal_status = "CONSISTENT"
        temporal_explanation = (
            f"Sampled frame sequence ({len(dense_frames)} frames, {meta.frame_rate_mode}) shows continuous temporal progression with no hard cuts or duplicate loops."
        )

    # Distinguish benign transcode from deceptive manipulation
    if suspicious_findings or (len(advisory_findings) >= 2):
        status = "MANIPULATION_INDICATORS_DETECTED"
        conf = min(0.88, 0.55 + 0.12 * len(suspicious_findings) + 0.06 * len(advisory_findings))
        explanation = " ".join(f.description for f in suspicious_findings + advisory_findings)
    elif advisory_findings:
        status = "INCONCLUSIVE"
        conf = 0.45
        explanation = (
            "Weak editing indicator(s) present without hard splicing or regional tampering evidence: "
            + " ".join(f.description for f in advisory_findings)
        )
    else:
        status = "CONSISTENT"
        conf = 0.78
        if benign_mux:
            explanation = (
                f"Standard re-encoding/transcode signature present ({meta.encoder_tag or meta.writing_app}), "
                "with continuous frame sequence and no splicing, frame insertion, or region-level anomalies detected."
            )
        else:
            explanation = "No suspicious scene cuts, frozen frame holds, duplicate loops, or spatial tampering anomalies detected."

    return ManipulationAnalysisResult(
        status=status,
        temporal_status=temporal_status,
        explanation=explanation,
        temporal_explanation=temporal_explanation,
        confidence=round(conf, 3),
        findings=findings,
        flagged_timestamps=flagged_timestamps,
        cut_timestamps=cut_ts,
        freeze_timestamps=freeze_ts,
        supporting_data={
            "samples_analyzed": len(dense_frames),
            "frame_rate_mode": meta.frame_rate_mode,
            "encoder_tag": meta.encoder_tag,
            "writing_app": meta.writing_app,
            "cut_count": len(cut_ts),
            "freeze_count": len(freeze_ts),
            "loop_count": len(loop_ts),
            "patch_anomaly_count": len(patch_ts),
            "max_frame_mad": round(max_mad, 3),
            "findings": [
                {
                    "code": f.code,
                    "severity": f.severity,
                    "description": f.description,
                    "timestamps": f.timestamps,
                    "region_bbox_norm": list(f.region_bbox_norm) if f.region_bbox_norm else None,
                }
                for f in findings
            ],
        },
        limitations=limitations,
    )
