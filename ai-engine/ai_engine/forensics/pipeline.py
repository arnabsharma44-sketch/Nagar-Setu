"""End-to-end forensic video analysis pipeline over an immutable local file copy."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import cv2
import numpy as np

from ai_engine.forensics.ai_generation import AIGenerationAnalysisResult, analyze_ai_generation
from ai_engine.forensics.audio import AudioAnalysisResult, analyze_audio_stream
from ai_engine.forensics.c2pa import check_c2pa_provenance_video
from ai_engine.forensics.fingerprints import compute_video_fingerprint
from ai_engine.forensics.manipulation import ManipulationAnalysisResult, analyze_video_manipulation
from ai_engine.forensics.metadata import ExtendedVideoMetadata, probe_video_forensics


@dataclass
class ForensicFrameArtifact:
    frame_number: int
    timestamp_seconds: float
    is_flagged: bool
    flag_reasons: list[str]
    png_bytes: bytes


@dataclass
class ForensicCheckOutput:
    check_type: str
    result: str
    explanation: str
    confidence: float | None
    tool_name: str
    tool_version: str
    relevant_timestamps: list[float] = field(default_factory=list)
    supporting_data: dict[str, Any] = field(default_factory=dict)
    limitations: list[str] = field(default_factory=list)


@dataclass
class VideoForensicsPipelineOutput:
    metadata: ExtendedVideoMetadata
    manipulation: ManipulationAnalysisResult
    ai_generation: AIGenerationAnalysisResult
    audio: AudioAnalysisResult
    c2pa_state: str
    c2pa_details: dict[str, Any]
    c2pa_limitations: list[str]
    video_fingerprint: str | None
    frame_phashes: list[dict]
    extracted_frames: list[ForensicFrameArtifact]


def _encode_thumbnail_png(frame: np.ndarray, *, max_width: int = 560) -> bytes:
    h, w = frame.shape[:2]
    if w > max_width and w > 0:
        scale = max_width / float(w)
        frame = cv2.resize(frame, (max_width, max(1, int(round(h * scale)))), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".png", frame)
    if not ok:
        return b""
    return buf.tobytes()


def _sample_video_sequences(
    file_path: str,
    *,
    max_uniform_frames: int = 24,
) -> tuple[list[tuple[int, float, np.ndarray]], list[tuple[int, float, np.ndarray]]]:
    """Read evenly spaced frames AND consecutive frame pairs for sequence analysis."""
    cap = cv2.VideoCapture(file_path)
    if not cap.isOpened():
        return [], []

    fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0) or 25.0
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)

    uniform_frames: list[tuple[int, float, np.ndarray]] = []
    consecutive_frames: list[tuple[int, float, np.ndarray]] = []

    if total_frames > 0:
        target_count = min(max_uniform_frames, total_frames)
        indices = sorted({int(round(i * (total_frames - 1) / max(1, target_count - 1))) for i in range(target_count)})
        # Also sample 3 windows of 5 consecutive frames (start, middle, end) for true optical flow sequence analysis
        pair_starts = sorted({0, max(0, total_frames // 2 - 2), max(0, total_frames - 5)})
        pair_indices = set()
        for st in pair_starts:
            for offset in range(5):
                if st + offset < total_frames:
                    pair_indices.add(st + offset)
        wanted = set(indices) | pair_indices

        frame_no = 0
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            ts = round(frame_no / fps, 3)
            if frame_no in indices:
                uniform_frames.append((frame_no, ts, frame.copy()))
            if frame_no in pair_indices:
                consecutive_frames.append((frame_no, ts, frame.copy()))
            frame_no += 1
            if frame_no > max(wanted):
                break
    else:
        # Unknown container frame count: decode first up to 180 frames and pick evenly + consecutively
        decoded: list[tuple[int, float, np.ndarray]] = []
        frame_no = 0
        while frame_no < 240:
            ok, frame = cap.read()
            if not ok:
                break
            if frame_no < 16 or frame_no % 4 == 0:
                decoded.append((frame_no, round(frame_no / fps, 3), frame.copy()))
            frame_no += 1
        consecutive_frames = [d for d in decoded if d[0] < 16][:15]
        if decoded:
            step = max(1, len(decoded) // max_uniform_frames)
            uniform_frames = decoded[::step][:max_uniform_frames]

    cap.release()
    return uniform_frames, consecutive_frames


def run_forensic_pipeline(
    file_path: str,
    *,
    file_sha256: str,
    sample_frames: int = 24,
    onnx_model_path: str = "",
    progress_cb: Callable[[int, str], None] | None = None,
) -> VideoForensicsPipelineOutput:
    """Execute complete offline audio-visual & container forensics on a local temp copy."""

    def report(pct: int, msg: str) -> None:
        if progress_cb:
            progress_cb(pct, msg)

    report(10, "metadata_ffprobe")
    meta = probe_video_forensics(file_path)

    report(25, "decoding_sequences")
    uniform_frames, consecutive_frames = _sample_video_sequences(file_path, max_uniform_frames=sample_frames)
    # Merge dense/consecutive frames cleanly for manipulation & AI checks
    analysis_sequence = sorted(
        {item[0]: item for item in (uniform_frames + consecutive_frames)}.values(),
        key=lambda x: x[0],
    )

    report(40, "fingerprinting")
    video_fp, frame_phashes = compute_video_fingerprint(uniform_frames or analysis_sequence)

    report(55, "manipulation_analysis")
    manipulation = analyze_video_manipulation(analysis_sequence, meta)

    report(70, "ai_generation_screening")
    ai_gen = analyze_ai_generation(
        consecutive_frames if len(consecutive_frames) >= 6 else analysis_sequence,
        meta,
        onnx_model_path=onnx_model_path,
    )

    report(82, "audio_verification")
    audio = analyze_audio_stream(file_path, meta)

    report(90, "c2pa_provenance")
    c2pa_state, c2pa_details, c2pa_limitations = check_c2pa_provenance_video(file_path, file_sha256)

    report(95, "extracting_keyframe_previews")
    flag_map: dict[float, list[str]] = {}
    for t in manipulation.cut_timestamps:
        flag_map.setdefault(t, []).append("scene_transition")
    for t in manipulation.freeze_timestamps:
        flag_map.setdefault(t, []).append("frozen_frames")
    for t in ai_gen.flagged_timestamps:
        flag_map.setdefault(t, []).append("ai_indicator")
    for t in audio.silence_dropout_timestamps + audio.background_shift_timestamps:
        flag_map.setdefault(t, []).append("audio_shift")

    # Select up to 12 frames: prioritize flagged timestamps + evenly distributed timeline frames
    by_ts = {round(item[1], 2): item for item in analysis_sequence}
    selected_keys: list[tuple[int, float, np.ndarray]] = []
    seen_fno: set[int] = set()

    for f_ts in sorted(flag_map):
        if len(selected_keys) >= 8 or not analysis_sequence:
            break
        nearest = min(analysis_sequence, key=lambda x: abs(x[1] - f_ts))
        if nearest[0] not in seen_fno:
            seen_fno.add(nearest[0])
            selected_keys.append(nearest)

    timeline_pool = uniform_frames or analysis_sequence
    if timeline_pool:
        step = max(1, len(timeline_pool) // max(1, (12 - len(selected_keys))))
        for cand in timeline_pool[::step]:
            if len(selected_keys) >= 12:
                break
            if cand[0] not in seen_fno:
                seen_fno.add(cand[0])
                selected_keys.append(cand)

    selected_keys.sort(key=lambda x: x[0])
    artifacts: list[ForensicFrameArtifact] = []
    for fno, ts, bgr in selected_keys:
        reasons: list[str] = []
        for f_ts, f_list in flag_map.items():
            if abs(f_ts - ts) <= 0.35:
                reasons.extend(f_list)
        dedup_reasons = sorted(set(reasons))
        png = _encode_thumbnail_png(bgr)
        if png:
            artifacts.append(
                ForensicFrameArtifact(
                    frame_number=fno,
                    timestamp_seconds=round(ts, 2),
                    is_flagged=bool(dedup_reasons),
                    flag_reasons=dedup_reasons,
                    png_bytes=png,
                )
            )

    return VideoForensicsPipelineOutput(
        metadata=meta,
        manipulation=manipulation,
        ai_generation=ai_gen,
        audio=audio,
        c2pa_state=c2pa_state,
        c2pa_details=c2pa_details,
        c2pa_limitations=c2pa_limitations,
        video_fingerprint=video_fp,
        frame_phashes=frame_phashes,
        extracted_frames=artifacts,
    )
