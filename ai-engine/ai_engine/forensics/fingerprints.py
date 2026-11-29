"""Perceptual frame hashing and resize/crop-resilient video fingerprinting."""

from __future__ import annotations

import cv2
import numpy as np


def dhash_bgr(frame: np.ndarray) -> str:
    """Compute a 64-bit grayscale horizontal gradient hash (16 hex chars)."""
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame
    resized = cv2.resize(gray, (9, 8), interpolation=cv2.INTER_AREA)
    bits = 0
    for row in range(8):
        for col in range(8):
            bits = (bits << 1) | (1 if int(resized[row, col]) > int(resized[row, col + 1]) else 0)
    return f"{bits:016x}"


def center_crop_dhash_bgr(frame: np.ndarray, *, crop_fraction: float = 0.65) -> str:
    """Center-crop dHash tolerant to border overlays, aspect bars, and outer cropping."""
    h, w = frame.shape[:2]
    margin_y = max(0, int((1.0 - crop_fraction) * 0.5 * h))
    margin_x = max(0, int((1.0 - crop_fraction) * 0.5 * w))
    roi = frame[margin_y : max(margin_y + 8, h - margin_y), margin_x : max(margin_x + 8, w - margin_x)]
    return dhash_bgr(roi)


def hamming_distance(hex_a: str, hex_b: str) -> int | None:
    if not hex_a or not hex_b or len(hex_a) != len(hex_b):
        return None
    try:
        return (int(hex_a, 16) ^ int(hex_b, 16)).bit_count()
    except ValueError:
        return None


def compute_video_fingerprint(sampled_frames: list[tuple[int, float, np.ndarray]]) -> tuple[str | None, list[dict]]:
    """Compute both a compact temporal-spatial video fingerprint and per-frame dHashes.

    Returns
    -------
    (video_fingerprint_hex_32, frame_hashes_list)
    where each entry in frame_hashes_list stores timestamp, full_dhash, center_dhash.
    """
    if not sampled_frames:
        return None, []

    frame_hashes: list[dict] = []
    # Pick up to 8 uniformly spaced keyframes for the temporal ordinal 128-bit signature
    total = len(sampled_frames)
    bin_indices = sorted({min(total - 1, int(round(i * (total - 1) / 7))) for i in range(min(8, total))})

    tile_means_seq: list[np.ndarray] = []
    for idx, (frame_no, ts, frame) in enumerate(sampled_frames):
        full_h = dhash_bgr(frame)
        center_h = center_crop_dhash_bgr(frame)
        frame_hashes.append(
            {
                "frame_number": int(frame_no),
                "timestamp": round(float(ts), 3),
                "dhash": full_h,
                "center_dhash": center_h,
            }
        )
        if idx in bin_indices:
            h, w = frame.shape[:2]
            my, mx = int(h * 0.15), int(w * 0.15)
            roi = frame[my : max(my + 8, h - my), mx : max(mx + 8, w - mx)]
            gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY) if roi.ndim == 3 else roi
            # 4x4 grid intensity signature (16 tiles per sampled time bin)
            grid = cv2.resize(gray, (4, 4), interpolation=cv2.INTER_AREA).astype(np.float32)
            tile_means_seq.append(grid.flatten())

    # Build 128-bit signature comparing each tile to frame median (16 tiles * 8 bins max)
    bits_int = 0
    bit_count = 0
    for grid_vec in tile_means_seq[:8]:
        med = float(np.median(grid_vec))
        for val in grid_vec:
            bits_int = (bits_int << 1) | (1 if float(val) >= med else 0)
            bit_count += 1

    if bit_count == 0:
        return None, frame_hashes

    # Left-pad or keep exact 32-hex width (128 bits = 32 hex chars)
    if bit_count < 128:
        bits_int <<= 128 - bit_count
    fingerprint_hex = f"{bits_int:032x}"
    return fingerprint_hex, frame_hashes


def compare_frame_hash_sets(
    query_hashes: list[dict],
    candidate_hashes: list[dict],
    *,
    max_hamming: int = 8,
) -> float:
    """Return fraction [0, 1] of query frames having a close perceptual match in candidate."""
    if not query_hashes or not candidate_hashes:
        return 0.0

    cand_full = [h.get("dhash") for h in candidate_hashes if h.get("dhash")]
    cand_center = [h.get("center_dhash") for h in candidate_hashes if h.get("center_dhash")]
    if not cand_full and not cand_center:
        return 0.0

    matched = 0
    for q in query_hashes:
        qf = q.get("dhash")
        qc = q.get("center_dhash")
        hit = False
        if qf:
            for cf in cand_full:
                d = hamming_distance(qf, cf)
                if d is not None and d <= max_hamming:
                    hit = True
                    break
        if not hit and qc:
            for cc in cand_center:
                d = hamming_distance(qc, cc)
                if d is not None and d <= max_hamming:
                    hit = True
                    break
        if hit:
            matched += 1

    return round(matched / len(query_hashes), 4)
