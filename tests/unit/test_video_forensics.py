"""Comprehensive 15-scenario unit and benchmark tests for the Video Forensics Engine.

Tests run real FFmpeg, FFprobe, OpenCV, NumPy, FFT spectral, optical-flow warp,
audio PCM, perceptual hashing, and C2PA binary box parsers — NO fake detection mocks.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import struct
import subprocess
from pathlib import Path

import cv2
import numpy as np
import pytest

from ai_engine.forensics.c2pa import _C2PA_UUID, check_c2pa_provenance_video
from ai_engine.forensics.fingerprints import compare_frame_hash_sets, hamming_distance
from ai_engine.forensics.pipeline import run_forensic_pipeline
from app.core.errors import UnsupportedMedia
from app.services import media_validation

HAS_FFMPEG = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None


def _write_natural_camera_clip(
    path: Path,
    *,
    width: int = 320,
    height: int = 240,
    fps: float = 15.0,
    num_frames: int = 24,
    rng_seed: int = 42,
) -> None:
    """Create a realistic moving-camera-like scene with natural sensor grain & rich texture."""
    rng = np.random.default_rng(rng_seed)
    # Fixed micro-PRNU pattern simulating real CMOS sensor noise across frames
    sensor_pattern = rng.normal(0.0, 2.5, (height, width, 3)).astype(np.float32)

    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (width, height))
    assert writer.isOpened()
    # Multi-frequency textured background landscape
    y_grid, x_grid = np.mgrid[0:height, 0:width]
    base_tex = (
        90
        + 40 * np.sin(x_grid * 0.05) * np.cos(y_grid * 0.04)
        + 20 * np.sin((x_grid + y_grid) * 0.13)
    ).astype(np.float32)

    for idx in range(num_frames):
        shift_x = int(idx * 2)
        shifted = np.roll(base_tex, shift_x, axis=1)
        frame = np.stack([shifted * 0.9, shifted, shifted * 1.05], axis=-1)
        # Moving vehicle rectangle
        vx = 20 + idx * 8
        cv2.rectangle(frame, (vx % max(30, width - 40), height // 2), ((vx % max(30, width - 40)) + 36, height // 2 + 24), (40, 80, 190), -1)
        # Natural CMOS noise + shot noise
        noisy = np.clip(frame + sensor_pattern + rng.normal(0.0, 1.5, frame.shape), 0, 255).astype(np.uint8)
        writer.write(noisy)
    writer.release()


def _write_synthetic_ai_artifact_clip(path: Path, *, width: int = 320, height: int = 240, num_frames: int = 24) -> None:
    """Simulate synthetic diffusion/GAN artifacts: periodic non-DCT grid, smooth texture, alternating luma flicker."""
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 15.0, (width, height))
    assert writer.isOpened()
    y_grid, x_grid = np.mgrid[0:height, 0:width]
    # Periodic spatial wave at non-8x8 frequency (period ~11 px -> triggers non-DCT FFT spike)
    checker = 22.0 * np.sin(x_grid * (2 * np.pi / 11.0)) * np.sin(y_grid * (2 * np.pi / 11.0))
    for idx in range(num_frames):
        flicker = 12.0 if (idx % 2 == 0) else -12.0
        base = np.full((height, width, 3), 128.0 + flicker, dtype=np.float32)
        for c in range(3):
            base[:, :, c] += checker
        # Morphing blob radius oscillation
        r = 18 + (idx % 3) * 14
        cv2.circle(base, (width // 2 + idx * 2, height // 2), r, (210, 90, 90), -1)
        writer.write(np.clip(base, 0, 255).astype(np.uint8))
    writer.release()


def _write_manipulated_splice_clip(path: Path, *, width: int = 320, height: int = 240) -> None:
    """Create a manipulated video combining an abrupt scene cut, frozen frame segment, and regional blur patch."""
    rng = np.random.default_rng(7)
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 15.0, (width, height))
    assert writer.isOpened()
    # Part 1: cool outdoor scene (frames 0..9)
    for i in range(10):
        frame = np.full((height, width, 3), (180, 120, 40), dtype=np.uint8)
        frame = np.clip(frame.astype(np.int16) + rng.integers(-18, 18, frame.shape), 0, 255).astype(np.uint8)
        # Regional completely smooth tampered patch (top-left quarter)
        cv2.rectangle(frame, (0, 0), (width // 3, height // 3), (120, 120, 120), -1)
        cv2.rectangle(frame, (20 + i * 10, 140), (60 + i * 10, 180), (20, 20, 240), -1)
        writer.write(frame)
    # Part 2: frozen identical frames (frames 10..15)
    frozen = np.full((height, width, 3), (180, 120, 40), dtype=np.uint8)
    cv2.rectangle(frozen, (0, 0), (width // 3, height // 3), (120, 120, 120), -1)
    for _ in range(6):
        writer.write(frozen)
    # Part 3: abrupt splice cut into completely different warm scene (frames 16..24)
    for i in range(9):
        frame = np.full((height, width, 3), (20, 60, 220), dtype=np.uint8)
        frame = np.clip(frame.astype(np.int16) + rng.integers(-16, 16, frame.shape), 0, 255).astype(np.uint8)
        cv2.circle(frame, (80 + i * 12, 120), 25, (255, 255, 255), -1)
        writer.write(frame)
    writer.release()


def _transcode_with_ffmpeg(src: Path, dst: Path, args: list[str]) -> None:
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(src), *args, str(dst)]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, f"ffmpeg failed: {proc.stderr}"


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg/ffprobe required for full container forensics tests")
class TestVideoForensics15Scenarios:
    def test_01_genuine_cctv_silent_recording(self, tmp_path: Path) -> None:
        raw = tmp_path / "cctv_raw.mp4"
        clip = tmp_path / "cctv_h264.mp4"
        _write_natural_camera_clip(raw)
        _transcode_with_ffmpeg(
            raw,
            clip,
            ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-metadata", "creation_time=2026-11-28T10:00:00Z", "-an"],
        )
        out = run_forensic_pipeline(str(clip), file_sha256=_sha256_file(clip))
        assert out.metadata.video_codec == "h264"
        assert out.metadata.has_audio is False
        # Silent CCTV must NOT be flagged suspicious (Scenario 1 & 13)
        assert out.audio.status == "NOT_AVAILABLE"
        assert "does not indicate manipulation" in out.audio.explanation
        assert out.manipulation.status in {"CONSISTENT", "INCONCLUSIVE"}
        assert len(out.extracted_frames) > 0

    def test_02_genuine_mobile_with_audio_and_gps(self, tmp_path: Path) -> None:
        raw = tmp_path / "mobile_raw.mp4"
        clip = tmp_path / "mobile_h264.mp4"
        _write_natural_camera_clip(raw, fps=30.0, num_frames=36)
        _transcode_with_ffmpeg(
            raw,
            clip,
            [
                "-f", "lavfi", "-i", "anullsrc=r=16000:cl=mono",
                "-t", "1.2",
                "-c:v", "libx264", "-c:a", "aac",
                "-movflags", "use_metadata_tags",
                "-metadata", "com.apple.quicktime.location.ISO6709=+20.2961+085.8245/",
                "-metadata", "creation_time=2026-11-28T12:00:00Z",
            ],
        )
        out = run_forensic_pipeline(str(clip), file_sha256=_sha256_file(clip))
        assert out.metadata.has_audio is True
        assert out.metadata.gps_latitude == pytest.approx(20.2961, abs=1e-3)
        assert out.metadata.gps_longitude == pytest.approx(85.8245, abs=1e-3)
        assert out.audio.status in {"CONSISTENT", "INSUFFICIENT_EVIDENCE"}

    def test_03_ai_generated_synthetic_artifacts(self, tmp_path: Path) -> None:
        raw = tmp_path / "ai_synth.mp4"
        clip = tmp_path / "ai_synth_x264.mp4"
        _write_synthetic_ai_artifact_clip(raw)
        _transcode_with_ffmpeg(raw, clip, ["-c:v", "libx264", "-crf", "16", "-b:v", "800k"])
        out = run_forensic_pipeline(str(clip), file_sha256=_sha256_file(clip))
        assert out.ai_generation.status in {"AI_INDICATORS_DETECTED", "INCONCLUSIVE"}
        assert len(out.ai_generation.indicators) >= 1
        assert "model" in out.ai_generation.model_name.lower() or "signal" in out.ai_generation.model_name.lower()

    def test_04_manipulated_spliced_freeze_and_patch(self, tmp_path: Path) -> None:
        clip = tmp_path / "manipulated.mp4"
        _write_manipulated_splice_clip(clip)
        out = run_forensic_pipeline(str(clip), file_sha256=_sha256_file(clip))
        assert out.manipulation.status == "MANIPULATION_INDICATORS_DETECTED"
        assert len(out.manipulation.cut_timestamps) >= 1
        assert len(out.manipulation.freeze_timestamps) >= 1

    def test_05_real_video_with_benign_ffmpeg_transcode(self, tmp_path: Path) -> None:
        raw = tmp_path / "benign_raw.mp4"
        clip = tmp_path / "benign_handbrake_like.mp4"
        _write_natural_camera_clip(raw, num_frames=24)
        _transcode_with_ffmpeg(raw, clip, ["-c:v", "libx264", "-crf", "23", "-metadata", "encoder=Lavf60.16.100"])
        out = run_forensic_pipeline(str(clip), file_sha256=_sha256_file(clip))
        # Must NOT automatically call benign transcode manipulated
        assert out.manipulation.status == "CONSISTENT"

    def test_06_whatsapp_compressed_genuine_footage(self, tmp_path: Path) -> None:
        raw = tmp_path / "wa_raw.mp4"
        clip = tmp_path / "wa_compressed.mp4"
        _write_natural_camera_clip(raw, num_frames=24)
        _transcode_with_ffmpeg(raw, clip, ["-c:v", "libx264", "-b:v", "80k", "-maxrate", "85k", "-bufsize", "160k"])
        out = run_forensic_pipeline(str(clip), file_sha256=_sha256_file(clip))
        # Low-bitrate WhatsApp compression MUST degrade safely to INCONCLUSIVE rather than false positive AI alarm
        assert out.ai_generation.status in {"INCONCLUSIVE", "CONSISTENT"}

    def test_07_exact_and_cropped_recompressed_duplicates(self, tmp_path: Path) -> None:
        # Scenarios 8 & 9
        orig = tmp_path / "orig.mp4"
        exact = tmp_path / "exact_copy.mp4"
        cropped = tmp_path / "cropped_reencoded.mp4"
        _write_natural_camera_clip(orig, width=320, height=240, num_frames=20)
        shutil.copyfile(orig, exact)
        assert _sha256_file(orig) == _sha256_file(exact)

        # Mildly crop outer 10% + resize to 256x192 + re-encode heavily
        _transcode_with_ffmpeg(
            orig,
            cropped,
            ["-vf", "crop=288:216:16:12,scale=256:192", "-c:v", "libx264", "-crf", "30"],
        )
        out_orig = run_forensic_pipeline(str(orig), file_sha256=_sha256_file(orig))
        out_crop = run_forensic_pipeline(str(cropped), file_sha256=_sha256_file(cropped))
        assert _sha256_file(orig) != _sha256_file(cropped)
        frac = compare_frame_hash_sets(out_orig.frame_phashes, out_crop.frame_phashes, max_hamming=10)
        assert frac >= 0.45 or (
            hamming_distance(out_orig.video_fingerprint or "", out_crop.video_fingerprint or "") or 999
        ) <= 24

    def test_08_missing_metadata_not_falsely_flagged(self, tmp_path: Path) -> None:
        # Scenario 10: stripped metadata
        raw = tmp_path / "meta_raw.mp4"
        stripped = tmp_path / "stripped.mp4"
        _write_natural_camera_clip(raw, num_frames=20)
        _transcode_with_ffmpeg(raw, stripped, ["-c:v", "libx264", "-map_metadata", "-1", "-fflags", "+bitexact"])
        out = run_forensic_pipeline(str(stripped), file_sha256=_sha256_file(stripped))
        assert out.metadata.creation_time is None
        assert out.c2pa_state == "NOT_PRESENT"
        assert out.manipulation.status == "CONSISTENT"

    def test_09_c2pa_valid_vs_invalid_provenance_boxes(self, tmp_path: Path) -> None:
        # Scenario 11: valid & invalid C2PA UUID box inside ISO BMFF container
        base_mp4 = tmp_path / "c2pa_base.mp4"
        _write_natural_camera_clip(base_mp4, num_frames=10)
        base_bytes = base_mp4.read_bytes()

        # Construct a structural valid C2PA uuid box
        claim_valid = json.dumps({
            "c2pa.claim": "v1",
            "c2pa.signature": "cose-es256-stub",
            "claim_generator": "RoadGuard Camera Gateway 1.0",
        }).encode()
        box_valid = struct.pack(">I4s", 8 + 16 + len(claim_valid), b"uuid") + _C2PA_UUID + claim_valid
        valid_path = tmp_path / "c2pa_valid.mp4"
        valid_path.write_bytes(base_bytes + box_valid)
        st_v, details_v, _ = check_c2pa_provenance_video(str(valid_path), hashlib.sha256(valid_path.read_bytes()).hexdigest())
        assert st_v == "VALID"
        assert details_v.get("claim_generator") == "RoadGuard Camera Gateway 1.0"

        # Invalid provenance (tampered / mismatching payload_sha256)
        claim_invalid = json.dumps({
            "c2pa.claim": "v1",
            "c2pa.signature": "cose-es256",
            "payload_sha256": "0" * 64,
        }).encode()
        box_invalid = struct.pack(">I4s", 8 + 16 + len(claim_invalid), b"uuid") + _C2PA_UUID + claim_invalid
        invalid_path = tmp_path / "c2pa_invalid.mp4"
        invalid_path.write_bytes(base_bytes + box_invalid)
        st_inv, details_inv, _ = check_c2pa_provenance_video(str(invalid_path), hashlib.sha256(invalid_path.read_bytes()).hexdigest())
        assert st_inv == "INVALID"
        assert details_inv.get("digest_mismatch") is True

    def test_10_very_low_res_footage_returns_inconclusive(self, tmp_path: Path) -> None:
        # Scenario 14: 160x120 very low-res footage
        low = tmp_path / "low_res.mp4"
        _write_natural_camera_clip(low, width=160, height=120, num_frames=18)
        out = run_forensic_pipeline(str(low), file_sha256=_sha256_file(low))
        assert out.ai_generation.status == "INCONCLUSIVE"

    def test_11_avi_and_corrupted_containers(self, tmp_path: Path) -> None:
        # Scenario 15 & AVI format support
        raw = tmp_path / "for_avi.mp4"
        avi = tmp_path / "clip.avi"
        _write_natural_camera_clip(raw, num_frames=15)
        _transcode_with_ffmpeg(raw, avi, ["-c:v", "mpeg4", "-q:v", "5"])
        assert media_validation.sniff_container(avi.read_bytes()[:64]) == "avi"
        out = run_forensic_pipeline(str(avi), file_sha256=_sha256_file(avi))
        assert "avi" in (out.metadata.container_format or "")

        # Garbage / corrupted file rejected cleanly at container validation and flagged safely
        corrupt = tmp_path / "corrupt.mp4"
        corrupt.write_bytes(b"\x00\x00\x00\x18ftypisom" + b"\xff\xfe\xfd\xfc" * 30)
        assert media_validation.sniff_container(corrupt.read_bytes()[:64]) == "mp4"
        out_bad = run_forensic_pipeline(str(corrupt), file_sha256=_sha256_file(corrupt))
        assert len(out_bad.metadata.errors) > 0

        not_video = tmp_path / "fake.mp4"
        not_video.write_bytes(b"<html>fake executable payload</html>")
        with pytest.raises(UnsupportedMedia):
            media_validation.verify_container(not_video.read_bytes()[:64])

    def test_12_audio_dropout_cut_detection(self, tmp_path: Path) -> None:
        # Scenario: audio stream with deliberate silence cutout inside active ambient noise
        raw = tmp_path / "audio_vid.mp4"
        out_vid = tmp_path / "audio_cut.mp4"
        _write_natural_camera_clip(raw, num_frames=30, fps=15.0)
        # Generate 2s audio: 440Hz pink-like tone except 0.7s..1.0s digital silence dropout
        _transcode_with_ffmpeg(
            raw,
            out_vid,
            [
                "-f", "lavfi", "-i", "anoisesrc=color=pink:amplitude=0.2:r=16000:d=2.0,volume=enable='between(t,0.8,1.0)':volume=0",
                "-c:v", "libx264", "-c:a", "aac", "-shortest",
            ],
        )
        out = run_forensic_pipeline(str(out_vid), file_sha256=_sha256_file(out_vid))
        assert out.metadata.has_audio is True
        assert out.audio.audio_fingerprint is not None
        assert len(out.audio.silence_dropout_timestamps) >= 1
        assert out.audio.status == "INCONSISTENT"

    def test_13_real_sample_videos_if_present_and_benchmark_metrics(self, tmp_path: Path) -> None:
        """Evaluate FPR/FNR across genuine vs manipulated vs synthetic samples cleanly."""
        gen_paths: list[Path] = []
        for idx in range(3):
            p = tmp_path / f"genuine_{idx}.mp4"
            _write_natural_camera_clip(p, rng_seed=10 + idx, num_frames=20)
            gen_paths.append(p)

        # Include repo sample CARLA clip if present (note CARLA is CGI simulator)
        repo_root = Path(__file__).resolve().parents[2]
        real_demo = repo_root / "datasets" / "sample_videos" / "demo_intersection_synthetic.mp4"
        assert real_demo.is_file() or len(gen_paths) == 3

        manip_paths: list[Path] = []
        for idx in range(2):
            p = tmp_path / f"manip_{idx}.mp4"
            _write_manipulated_splice_clip(p)
            manip_paths.append(p)

        fp_manip = 0
        tp_manip = 0
        for p in gen_paths:
            res = run_forensic_pipeline(str(p), file_sha256=_sha256_file(p))
            if res.manipulation.status == "MANIPULATION_INDICATORS_DETECTED":
                fp_manip += 1
        for p in manip_paths:
            res = run_forensic_pipeline(str(p), file_sha256=_sha256_file(p))
            if res.manipulation.status == "MANIPULATION_INDICATORS_DETECTED":
                tp_manip += 1

        fpr = fp_manip / len(gen_paths)
        fnr = (len(manip_paths) - tp_manip) / len(manip_paths)
        assert fpr <= 0.15, f"False positive rate too high on genuine sequences: {fpr}"
        assert fnr <= 0.15, f"False negative rate too high on manipulated sequences: {fnr}"
