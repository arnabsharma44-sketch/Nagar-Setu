"""Audio stream continuity, synchronization, and acoustic fingerprinting."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from ai_engine.forensics.metadata import ExtendedVideoMetadata

TOOL_NAME = "ffmpeg-pcm-audio-analyzer"
TOOL_VERSION = "1.0.0"


@dataclass
class AudioAnalysisResult:
    status: str  # CONSISTENT | INCONSISTENT | NOT_AVAILABLE | INSUFFICIENT_EVIDENCE
    explanation: str
    confidence: float | None = None
    sync_delta_seconds: float | None = None
    silence_dropout_timestamps: list[float] = field(default_factory=list)
    background_shift_timestamps: list[float] = field(default_factory=list)
    audio_fingerprint: str | None = None
    supporting_data: dict[str, Any] = field(default_factory=dict)
    limitations: list[str] = field(default_factory=list)


def analyze_audio_stream(file_path: str, meta: ExtendedVideoMetadata) -> AudioAnalysisResult:
    """Analyze audio continuity, AV sync, dropouts, and acoustic fingerprint.

    Silent CCTV footage MUST NOT be flagged as suspicious.
    """
    limitations = [
        "Silent CCTV videos are expected and never penalized for lacking audio.",
        "Automatic gain control (AGC) in mobile mics can produce energy jumps without tampering.",
        "Acoustic fingerprint comparison detects matching audio tracks, not speaker identity.",
    ]

    if not meta.has_audio:
        return AudioAnalysisResult(
            status="NOT_AVAILABLE",
            explanation=(
                "No audio stream present in container. Common for fixed CCTV cameras; "
                "absence of audio does not indicate manipulation."
            ),
            confidence=None,
            supporting_data={"has_audio": False},
            limitations=limitations,
        )

    sync_delta: float | None = None
    if meta.duration_seconds is not None and meta.audio_duration_seconds is not None:
        sync_delta = round(abs(meta.duration_seconds - meta.audio_duration_seconds), 3)

    # Extract 16kHz mono PCM via ffmpeg
    try:
        proc = subprocess.run(
            [
                "ffmpeg",
                "-v",
                "quiet",
                "-i",
                file_path,
                "-vn",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-f",
                "s16le",
                "pipe:1",
            ],
            capture_output=True,
            timeout=45,
        )
        if proc.returncode != 0 or not proc.stdout:
            return AudioAnalysisResult(
                status="INSUFFICIENT_EVIDENCE",
                explanation="Audio stream metadata present, but PCM audio could not be decoded cleanly.",
                sync_delta_seconds=sync_delta,
                supporting_data={"has_audio": True, "decode_exit": proc.returncode},
                limitations=limitations,
            )
        samples = np.frombuffer(proc.stdout, dtype=np.int16).astype(np.float32) / 32768.0
    except FileNotFoundError:
        return AudioAnalysisResult(
            status="NOT_AVAILABLE",
            explanation="Audio decoding requires ffmpeg binary in runtime environment.",
            sync_delta_seconds=sync_delta,
            supporting_data={"has_audio": True, "ffmpeg_available": False},
            limitations=limitations,
        )
    except Exception as exc:
        return AudioAnalysisResult(
            status="INSUFFICIENT_EVIDENCE",
            explanation=f"Audio decoding failed cleanly: {type(exc).__name__}.",
            sync_delta_seconds=sync_delta,
            supporting_data={"has_audio": True, "error": type(exc).__name__},
            limitations=limitations,
        )

    sr = 16000
    if len(samples) < sr // 4:  # < 250ms
        return AudioAnalysisResult(
            status="INSUFFICIENT_EVIDENCE",
            explanation="Decoded audio stream is shorter than 0.25s; insufficient samples for continuity check.",
            sync_delta_seconds=sync_delta,
            supporting_data={"sample_count": int(len(samples)), "sync_delta_seconds": sync_delta},
            limitations=limitations,
        )

    # Windowed energy in 100ms chunks (1600 samples)
    win = 1600
    n_wins = len(samples) // win
    chunks = samples[: n_wins * win].reshape(n_wins, win)
    rms = np.sqrt(np.mean(chunks**2, axis=1) + 1e-12)
    rms_db = 20.0 * np.log10(rms)

    # Identify sudden absolute digital silence dropouts inside otherwise active background noise
    median_db = float(np.median(rms_db))
    dropout_timestamps: list[float] = []
    if median_db > -55.0:  # track has genuine background noise
        for i in range(1, len(rms_db) - 1):
            # Abrupt drop below -78 dB surrounded by ambient noise > -50 dB
            if rms_db[i] < -78.0 and rms_db[i - 1] > -52.0 and rms_db[i + 1] > -52.0:
                dropout_timestamps.append(round(i * 0.1, 2))

    # Spectral centroid / subband shift between consecutive 0.5s segments
    seg_len = sr // 2
    n_segs = len(samples) // seg_len
    bg_shifts: list[float] = []
    fp_bits = 0
    fp_bit_count = 0

    if n_segs >= 2:
        prev_band_energies: np.ndarray | None = None
        for s_idx in range(n_segs):
            seg = samples[s_idx * seg_len : (s_idx + 1) * seg_len]
            spectrum = np.abs(np.fft.rfft(seg * np.hanning(len(seg))))
            # 8 log-spaced frequency bands across [0..8kHz]
            edges = np.geomspace(1, len(spectrum), num=9, dtype=int)
            bands = np.array(
                [float(np.mean(spectrum[edges[b] : max(edges[b] + 1, edges[b + 1])] + 1e-9)) for b in range(8)]
            )
            norm_bands = bands / (np.sum(bands) + 1e-9)

            if prev_band_energies is not None:
                # L1 spectral profile change + RMS noise floor shift
                l1_diff = float(np.sum(np.abs(norm_bands - prev_band_energies)))
                seg_rms_curr = float(np.sqrt(np.mean(seg**2) + 1e-12))
                seg_prev = samples[(s_idx - 1) * seg_len : s_idx * seg_len]
                seg_rms_prev = float(np.sqrt(np.mean(seg_prev**2) + 1e-12))
                db_jump = abs(20.0 * np.log10((seg_rms_curr + 1e-9) / (seg_rms_prev + 1e-9)))
                if l1_diff > 0.85 and db_jump > 14.0:
                    bg_shifts.append(round(s_idx * 0.5, 2))

                # Compact spectral-delta audio fingerprint (64 bits across up to 8 transitions)
                if fp_bit_count < 64:
                    for b in range(8):
                        fp_bits = (fp_bits << 1) | (1 if bands[b] >= prev_band_energies[b] * float(np.sum(spectrum) + 1e-9) else 0)
                        fp_bit_count += 1

            prev_band_energies = norm_bands

    audio_fp: str | None = None
    if fp_bit_count > 0:
        if fp_bit_count < 64:
            fp_bits <<= 64 - fp_bit_count
        audio_fp = f"{fp_bits & ((1 << 64) - 1):016x}"

    issues: list[str] = []
    if sync_delta is not None and sync_delta > 1.5:
        issues.append(f"Audio/video stream durations differ by {sync_delta:.2f}s.")
    if dropout_timestamps:
        issues.append(
            f"Detected {len(dropout_timestamps)} abrupt digital silence cutout(s) amid active ambient audio."
        )
    if bg_shifts:
        issues.append(
            f"Detected {len(bg_shifts)} sharp acoustic background shift(s) that may align with edits or audio splicing."
        )

    if issues:
        return AudioAnalysisResult(
            status="INCONSISTENT",
            explanation=" ".join(issues) + " Advisory only — automatic gain control or mic mute can also cause shifts.",
            confidence=0.62 if (dropout_timestamps or (sync_delta and sync_delta > 1.5)) else 0.52,
            sync_delta_seconds=sync_delta,
            silence_dropout_timestamps=dropout_timestamps,
            background_shift_timestamps=bg_shifts,
            audio_fingerprint=audio_fp,
            supporting_data={
                "has_audio": True,
                "audio_codec": meta.audio_codec,
                "sample_rate": meta.audio_sample_rate,
                "channels": meta.audio_channels,
                "median_rms_db": round(median_db, 2),
                "sync_delta_seconds": sync_delta,
                "dropout_timestamps": dropout_timestamps,
                "background_shift_timestamps": bg_shifts,
            },
            limitations=limitations,
        )

    return AudioAnalysisResult(
        status="CONSISTENT",
        explanation="Audio track decoded cleanly; no abrupt digital cutouts, major AV sync drift, or severe background splicing detected.",
        confidence=0.72,
        sync_delta_seconds=sync_delta,
        audio_fingerprint=audio_fp,
        supporting_data={
            "has_audio": True,
            "audio_codec": meta.audio_codec,
            "sample_rate": meta.audio_sample_rate,
            "channels": meta.audio_channels,
            "median_rms_db": round(median_db, 2),
            "sync_delta_seconds": sync_delta,
        },
        limitations=limitations,
    )
