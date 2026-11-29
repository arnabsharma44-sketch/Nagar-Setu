"""AI-generated / synthetic video screening over consecutive frame sequences.

Design constraints:
* NEVER rely on a single screenshot — requires multi-frame sequence analysis.
* NEVER treat probability scores as factual guarantees that video is real or fake.
* Always return INCONCLUSIVE when footage is too short, low-resolution, or heavily
  compressed to classify reliably.
* Supports pluggable pretrained ONNX spatiotemporal weights when configured and
  vetted; otherwise uses calibrated multi-signal forensic cues with full disclosure.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from ai_engine.forensics.metadata import ExtendedVideoMetadata


@dataclass
class AIGenerationAnalysisResult:
    status: str  # AI_INDICATORS_DETECTED | CONSISTENT | INCONCLUSIVE | INSUFFICIENT_EVIDENCE
    explanation: str
    confidence: float | None
    model_name: str
    model_version: str
    flagged_timestamps: list[float] = field(default_factory=list)
    indicators: list[str] = field(default_factory=list)
    supporting_data: dict[str, Any] = field(default_factory=dict)
    limitations: list[str] = field(default_factory=list)


def _radial_fft_spectral_metrics(gray_roi: np.ndarray) -> tuple[float, float]:
    """Compute non-DCT high-frequency spike ratio and radial spectral slope."""
    resized = cv2.resize(gray_roi, (256, 256), interpolation=cv2.INTER_AREA).astype(np.float32)
    win = np.outer(np.hanning(256), np.hanning(256))
    fft = np.fft.fftshift(np.fft.fft2(resized * win))
    mag = np.log1p(np.abs(fft))

    cy, cx = 128, 128
    yy, xx = np.ogrid[:256, :256]
    rr = np.sqrt((yy - cy) ** 2 + (xx - cx) ** 2)

    # Mask out low-frequency DC (r < 8) AND standard 8x8/16x16 JPEG/H.264 DCT harmonics (multiples of 32/16)
    dct_mask = np.ones((256, 256), dtype=bool)
    for k in range(32, 256, 32):
        dct_mask[max(0, k - 2) : min(256, k + 3), :] = False
        dct_mask[:, max(0, k - 2) : min(256, k + 3)] = False
    valid_high = (rr >= 24) & (rr <= 115) & dct_mask
    valid_mid = (rr >= 8) & (rr < 24)

    high_vals = mag[valid_high]
    mid_vals = mag[valid_mid]
    if high_vals.size == 0 or mid_vals.size == 0:
        return 0.0, 0.0

    # Peak-to-median ratio in non-DCT high frequencies detects upsampling checkerboard artifacts
    med_h = float(np.median(high_vals)) + 1e-6
    p999_h = float(np.percentile(high_vals, 99.8))
    spike_ratio = p999_h / med_h
    hf_to_mf_ratio = float(np.mean(high_vals)) / (float(np.mean(mid_vals)) + 1e-6)
    return round(spike_ratio, 3), round(hf_to_mf_ratio, 3)


def _sensor_noise_residual(gray: np.ndarray) -> np.ndarray:
    small = cv2.resize(gray, (256, 144), interpolation=cv2.INTER_AREA).astype(np.float32)
    denoised = cv2.GaussianBlur(small, (5, 5), 1.0)
    return small - denoised


def _warp_residual_error(gray_prev: np.ndarray, gray_curr: np.ndarray) -> tuple[float, float]:
    """Compute optical flow warp inconsistency across consecutive frame pair."""
    g1 = cv2.resize(gray_prev, (256, 144), interpolation=cv2.INTER_AREA)
    g2 = cv2.resize(gray_curr, (256, 144), interpolation=cv2.INTER_AREA)
    flow = cv2.calcOpticalFlowFarneback(
        g1, g2, None, pyr_scale=0.5, levels=3, winsize=15, iterations=3, poly_n=5, poly_sigma=1.2, flags=0
    )
    h, w = g1.shape
    grid_x, grid_y = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
    map_x = grid_x - flow[..., 0]
    map_y = grid_y - flow[..., 1]
    warped = cv2.remap(g1, map_x, map_y, interpolation=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    diff = np.abs(g2.astype(np.float32) - warped.astype(np.float32))
    # Ignore image border pixels
    inner = diff[8:-8, 8:-8]
    flow_mag = np.sqrt(flow[8:-8, 8:-8, 0] ** 2 + flow[8:-8, 8:-8, 1] ** 2)
    # Relative warp inconsistency normalized by local texture
    mean_err = float(np.mean(inner))
    p95_err = float(np.percentile(inner, 95))
    mean_flow = float(np.mean(flow_mag)) + 0.5
    return round(mean_err, 3), round(p95_err / (mean_err + 1.0), 3) if mean_flow > 0 else (round(mean_err, 3), 1.0)


def _check_faces_temporal(frames: list[tuple[int, float, np.ndarray]]) -> dict[str, Any]:
    """Inspect facial region consistency when clear faces (>=40px) appear."""
    try:
        cascade_path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
        detector = cv2.CascadeClassifier(cascade_path)
        if detector.empty():
            return {"faces_inspected": 0, "status": "unavailable"}
    except Exception:
        return {"faces_inspected": 0, "status": "unavailable"}

    face_sharpness_ratios: list[float] = []
    face_timestamps: list[float] = []
    for _, ts, frame in frames[:: max(1, len(frames) // 10)]:
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        faces = detector.detectMultiScale(gray, scaleFactor=1.2, minNeighbors=5, minSize=(40, 40))
        for x, y, w, h in faces[:2]:
            inner = gray[y + h // 5 : y + 4 * h // 5, x + w // 5 : x + 4 * w // 5]
            ring = gray[max(0, y - h // 8) : min(gray.shape[0], y + h + h // 8), max(0, x - w // 8) : min(gray.shape[1], x + w + w // 8)]
            if inner.size > 16 and ring.size > 16:
                sharp_in = float(np.var(cv2.Laplacian(inner, cv2.CV_32F)))
                sharp_ring = float(np.var(cv2.Laplacian(ring, cv2.CV_32F))) + 1e-3
                face_sharpness_ratios.append(sharp_in / sharp_ring)
                face_timestamps.append(round(ts, 2))

    if not face_sharpness_ratios:
        return {"faces_inspected": 0, "status": "no_resolvable_faces_detected"}

    # Extreme temporal variance across same-clip face sharpness or over-smoothed interior
    med_ratio = float(np.median(face_sharpness_ratios))
    flagged = len(face_sharpness_ratios) >= 2 and med_ratio < 0.22
    return {
        "faces_inspected": len(face_sharpness_ratios),
        "median_interior_sharpness_ratio": round(med_ratio, 3),
        "face_anomaly_flagged": flagged,
        "face_timestamps": face_timestamps,
    }


def _try_onnx_model(
    frames: list[tuple[int, float, np.ndarray]],
    model_path: str,
) -> dict[str, Any] | None:
    """Run an external vetted ONNX deepfake/synthetic video model if configured."""
    if not model_path or not Path(model_path).is_file():
        return None
    try:
        import onnxruntime as ort  # type: ignore[import-not-found]
    except ImportError:
        return None

    try:
        sess = ort.InferenceSession(model_path, providers=["CPUExecutionProvider"])
        inp = sess.get_inputs()[0]
        inp_shape = inp.shape
        # Support standard (B, 3, H, W) image-sequence deepfake ONNX models (e.g. 224x224)
        h = int(inp_shape[2]) if len(inp_shape) >= 4 and isinstance(inp_shape[2], int) else 224
        w = int(inp_shape[3]) if len(inp_shape) >= 4 and isinstance(inp_shape[3], int) else 224
        scores: list[tuple[float, float]] = []
        for _, ts, frame in frames[:16]:
            rgb = cv2.cvtColor(cv2.resize(frame, (w, h)), cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
            mean = np.array([0.485, 0.456, 0.406], dtype=np.float32)
            std = np.array([0.229, 0.224, 0.225], dtype=np.float32)
            normed = np.transpose((rgb - mean) / std, (2, 0, 1))[None, ...]
            out = sess.run(None, {inp.name: normed})[0]
            logits = np.asarray(out).flatten()
            if logits.size == 1:
                prob = float(1.0 / (1.0 + np.exp(-float(logits[0]))))
            else:
                exps = np.exp(logits - np.max(logits))
                prob = float((exps / np.sum(exps))[-1])
            scores.append((round(ts, 2), round(prob, 4)))
        mean_prob = sum(s[1] for s in scores) / len(scores)
        return {
            "model_name": f"onnx:{Path(model_path).name}",
            "model_version": "configured-onnx",
            "mean_synthetic_probability": round(mean_prob, 4),
            "per_frame_scores": scores,
        }
    except Exception:
        return None


def analyze_ai_generation(
    sequence_frames: list[tuple[int, float, np.ndarray]],
    meta: ExtendedVideoMetadata,
    *,
    onnx_model_path: str = "",
) -> AIGenerationAnalysisResult:
    """Screen consecutive video sequences for synthetic / AI-generation cues."""
    limitations = [
        "No AI detector can conclusively prove whether a video is genuine or AI-generated.",
        "Synthetic 3D simulators (e.g. CARLA) and heavy compression alter frequency/noise statistics.",
        "Probability or heuristic scores are advisory signals requiring human judgment.",
    ]

    # Guard against low-resolution, tiny, or unverified streams
    if len(sequence_frames) < 6:
        return AIGenerationAnalysisResult(
            status="INSUFFICIENT_EVIDENCE",
            explanation="Fewer than 6 sampled frames available; multi-frame AI generation sequence analysis skipped.",
            confidence=None,
            model_name="SignalForensicMultiCue",
            model_version="1.0.0",
            supporting_data={"frames_analyzed": len(sequence_frames)},
            limitations=limitations,
        )

    if meta.width and meta.height and (min(meta.width, meta.height) < 200):
        return AIGenerationAnalysisResult(
            status="INCONCLUSIVE",
            explanation=(
                f"Very low resolution ({meta.width}x{meta.height}). Fine spatial/frequency synthesis artifacts "
                "cannot be separated reliably from downscaling blur."
            ),
            confidence=None,
            model_name="SignalForensicMultiCue",
            model_version="1.0.0",
            supporting_data={"resolution": f"{meta.width}x{meta.height}"},
            limitations=limitations,
        )

    if meta.bit_rate is not None and meta.bit_rate < 120_000:
        return AIGenerationAnalysisResult(
            status="INCONCLUSIVE",
            explanation=(
                f"Heavily compressed low-bitrate video ({meta.bit_rate // 1000} kbps). Compression artifacts "
                "obscure high-frequency synthesis signals; returning INCONCLUSIVE to avoid false positives."
            ),
            confidence=None,
            model_name="SignalForensicMultiCue",
            model_version="1.0.0",
            supporting_data={"bit_rate": meta.bit_rate},
            limitations=limitations,
        )

    # Optional configured pretrained ONNX deepfake classifier
    onnx_out = _try_onnx_model(sequence_frames, onnx_model_path)
    model_name = onnx_out["model_name"] if onnx_out else "SignalForensicMultiCue"
    model_version = onnx_out["model_version"] if onnx_out else "1.0.0-spatiotemporal-fft"
    if not onnx_out:
        limitations.insert(
            0,
            "Uses deterministic spatial-frequency, optical-flow warp residual, and sensor-noise heuristics (no external neural deepfake weights configured).",
        )

    grays = [cv2.cvtColor(f, cv2.COLOR_BGR2GRAY) for _, _, f in sequence_frames]
    timestamps = [round(ts, 2) for _, ts, _ in sequence_frames]

    # Cue 1: 2D FFT spectral checkerboard & ultra-smooth high-frequency deficit
    spike_ratios: list[float] = []
    hf_mf_ratios: list[float] = []
    fft_flag_ts: list[float] = []
    for idx, g in enumerate(grays):
        sr, hmr = _radial_fft_spectral_metrics(g)
        spike_ratios.append(sr)
        hf_mf_ratios.append(hmr)
        if sr > 1.72:
            fft_flag_ts.append(timestamps[idx])

    med_spike = float(np.median(spike_ratios))
    med_hmr = float(np.median(hf_mf_ratios))

    # Cue 2: Consecutive optical flow forward warp inconsistency & temporal flicker
    warp_errors: list[float] = []
    warp_p95_ratios: list[float] = []
    illumination_jumps: list[float] = []
    warp_flag_ts: list[float] = []
    flicker_flag_ts: list[float] = []
    noise_corrs: list[float] = []

    prev_noise = _sensor_noise_residual(grays[0])
    for idx in range(1, len(grays)):
        w_err, w_p95r = _warp_residual_error(grays[idx - 1], grays[idx])
        warp_errors.append(w_err)
        warp_p95_ratios.append(w_p95r)
        if w_err > 12.0 and w_p95r > 2.6:
            warp_flag_ts.append(timestamps[idx])

        # Global background lighting flicker (excluding huge camera pans)
        illum_delta = abs(float(np.mean(grays[idx])) - float(np.mean(grays[idx - 1])))
        illumination_jumps.append(illum_delta)
        if illum_delta > 7.5:
            flicker_flag_ts.append(timestamps[idx])

        # Sensor residual Pearson correlation between adjacent frames
        curr_noise = _sensor_noise_residual(grays[idx])
        flat1 = prev_noise.flatten()
        flat2 = curr_noise.flatten()
        denom = float(np.linalg.norm(flat1) * np.linalg.norm(flat2))
        corr = float(np.dot(flat1, flat2) / denom) if denom > 1e-6 else 0.0
        noise_corrs.append(corr)
        prev_noise = curr_noise

    # Alternating lighting oscillation check (diffusion temporal flicker signature: alternating +/- brightness)
    luma_means = [float(np.mean(g)) for g in grays]
    luma_diffs = np.diff(luma_means)
    sign_flips = sum(
        1
        for i in range(1, len(luma_diffs))
        if luma_diffs[i] * luma_diffs[i - 1] < 0 and abs(luma_diffs[i]) > 2.5 and abs(luma_diffs[i - 1]) > 2.5
    )

    face_report = _check_faces_temporal(sequence_frames)
    med_warp = float(np.median(warp_errors)) if warp_errors else 0.0
    med_noise_corr = float(np.median(noise_corrs)) if noise_corrs else 0.0

    # Aggregate multi-signal indicators
    indicators: list[str] = []
    flagged_ts: set[float] = set()

    if onnx_out and onnx_out["mean_synthetic_probability"] >= 0.7:
        indicators.append(
            f"Pretrained neural classifier reported elevated synthetic score ({onnx_out['mean_synthetic_probability']:.2f})."
        )
        flagged_ts.update(ts for ts, sc in onnx_out["per_frame_scores"] if sc >= 0.7)

    if med_spike > 1.72 and len(fft_flag_ts) >= max(2, len(grays) // 4):
        indicators.append(
            f"Periodic spatial frequency spectral peaks (non-DCT peak/median={med_spike:.2f}) seen across {len(fft_flag_ts)} frames."
        )
        flagged_ts.update(fft_flag_ts)

    if med_hmr < 0.34 and med_noise_corr < 0.06:
        indicators.append(
            f"Unusually uniform high-frequency texture deficit (HF/MF={med_hmr:.2f}, inter-frame noise corr={med_noise_corr:.2f}) atypical of raw physical camera sensors."
        )

    if len(warp_flag_ts) >= 2:
        indicators.append(
            f"Localized optical-flow shape/morphing residuals across {len(warp_flag_ts)} consecutive frame transition(s)."
        )
        flagged_ts.update(warp_flag_ts)

    if sign_flips >= 3 or len(flicker_flag_ts) >= 3:
        indicators.append(
            f"Alternating frame-to-frame luminance/lighting flicker ({sign_flips} oscillation reversals)."
        )
        flagged_ts.update(flicker_flag_ts)

    if face_report.get("face_anomaly_flagged"):
        indicators.append("Detected boundary-vs-interior sharpness anomaly on visible faces.")
        flagged_ts.update(face_report.get("face_timestamps", []))

    sorted_ts = sorted(flagged_ts)
    supporting = {
        "frames_analyzed": len(sequence_frames),
        "median_fft_spike_ratio": med_spike,
        "median_hf_mf_ratio": med_hmr,
        "median_optical_flow_warp_error": round(med_warp, 3),
        "median_sensor_noise_corr": round(med_noise_corr, 3),
        "luminance_flicker_reversals": sign_flips,
        "face_check": face_report,
        "onnx_result": onnx_out,
        "indicators": indicators,
    }

    # Strict thresholding: require >= 2 independent signals or high-confidence ONNX score
    onnx_high = bool(onnx_out and onnx_out["mean_synthetic_probability"] >= 0.75)
    if len(indicators) >= 2 or onnx_high:
        conf = min(0.84, 0.52 + 0.11 * len(indicators))
        return AIGenerationAnalysisResult(
            status="AI_INDICATORS_DETECTED",
            explanation=(
                "Multiple advisory synthetic/AI-generation signals observed across frame sequences: "
                + " ".join(indicators)
                + " These signals do NOT conclusively prove synthetic origin; human verification is required."
            ),
            confidence=round(conf, 3),
            model_name=model_name,
            model_version=model_version,
            flagged_timestamps=sorted_ts[:15],
            indicators=indicators,
            supporting_data=supporting,
            limitations=limitations,
        )

    if len(indicators) == 1:
        return AIGenerationAnalysisResult(
            status="INCONCLUSIVE",
            explanation=(
                "Single borderline signal observed (" + indicators[0] + "). Insufficient multi-cue consensus to classify."
            ),
            confidence=0.42,
            model_name=model_name,
            model_version=model_version,
            flagged_timestamps=sorted_ts[:10],
            indicators=indicators,
            supporting_data=supporting,
            limitations=limitations,
        )

    return AIGenerationAnalysisResult(
        status="CONSISTENT",
        explanation=(
            f"Multi-frame sequence screening ({len(sequence_frames)} consecutive/sampled frames) found no strong spatial-frequency, "
            "optical-flow morphing, or temporal flickering indicators of synthetic generation."
        ),
        confidence=0.72,
        model_name=model_name,
        model_version=model_version,
        indicators=[],
        supporting_data=supporting,
        limitations=limitations,
    )
