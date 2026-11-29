"""FFprobe/FFmpeg video metadata, packet timing, and container analysis."""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

TOOL_NAME = "ffprobe"

_ISO6709_RE = re.compile(
    r"^(?P<lat>[+-]\d+(?:\.\d+)?)(?P<lon>[+-]\d+(?:\.\d+)?)(?P<alt>[+-]\d+(?:\.\d+)?)?/?$"
)


def _parse_iso6709(value: str | None) -> tuple[float | None, float | None]:
    if not value or not isinstance(value, str):
        return None, None
    match = _ISO6709_RE.match(value.strip())
    if not match:
        return None, None
    try:
        lat = float(match.group("lat"))
        lon = float(match.group("lon"))
        if -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0 and not (lat == 0.0 and lon == 0.0):
            return lat, lon
    except ValueError:
        pass
    return None, None


def _parse_fraction(raw: str | None) -> float | None:
    if not raw or not isinstance(raw, str):
        return None
    try:
        if "/" in raw:
            num_s, den_s = raw.split("/", 1)
            den = float(den_s)
            return round(float(num_s) / den, 4) if den > 0 else None
        return round(float(raw), 4)
    except (ValueError, ZeroDivisionError):
        return None


def parse_timestamp_utc(raw: str | None) -> datetime | None:
    if not raw or not isinstance(raw, str):
        return None
    cleaned = raw.strip()
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    for candidate in (cleaned,):
        try:
            dt = datetime.fromisoformat(candidate)
            return dt.astimezone(UTC) if dt.tzinfo else dt.replace(tzinfo=UTC)
        except ValueError:
            pass
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y:%m:%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(cleaned, fmt).replace(tzinfo=UTC)
        except ValueError:
            continue
    return None


@dataclass
class PacketTimingStats:
    packet_count: int = 0
    vfr_mode: str = "unknown"  # CFR | VFR | unknown
    median_delta_s: float | None = None
    pts_backwards_jumps: int = 0
    pts_gap_timestamps: list[float] = field(default_factory=list)
    pts_jitter_ratio: float | None = None


@dataclass
class ExtendedVideoMetadata:
    container_format: str | None = None
    video_codec: str | None = None
    video_profile: str | None = None
    pixel_format: str | None = None
    audio_codec: str | None = None
    audio_sample_rate: int | None = None
    audio_channels: int | None = None
    has_audio: bool = False
    duration_seconds: float | None = None
    audio_duration_seconds: float | None = None
    width: int | None = None
    height: int | None = None
    fps: float | None = None
    avg_fps: float | None = None
    frame_count: int | None = None
    bit_rate: int | None = None
    frame_rate_mode: str = "unknown"
    creation_time: str | None = None
    creation_time_parsed: datetime | None = None
    encoded_time: str | None = None
    encoder_tag: str | None = None
    writing_app: str | None = None
    gps_latitude: float | None = None
    gps_longitude: float | None = None
    gps_raw: str | None = None
    tags: dict[str, str] = field(default_factory=dict)
    packet_stats: PacketTimingStats = field(default_factory=PacketTimingStats)
    ffprobe_version: str | None = None
    errors: list[str] = field(default_factory=list)

    def to_summary_dict(self) -> dict[str, Any]:
        return {
            "container_format": self.container_format,
            "video_codec": self.video_codec,
            "video_profile": self.video_profile,
            "pixel_format": self.pixel_format,
            "audio_codec": self.audio_codec,
            "audio_sample_rate": self.audio_sample_rate,
            "audio_channels": self.audio_channels,
            "has_audio": self.has_audio,
            "duration_seconds": self.duration_seconds,
            "audio_duration_seconds": self.audio_duration_seconds,
            "width": self.width,
            "height": self.height,
            "resolution": f"{self.width}x{self.height}" if self.width and self.height else None,
            "fps": self.fps,
            "avg_fps": self.avg_fps,
            "frame_count": self.frame_count,
            "bit_rate": self.bit_rate,
            "frame_rate_mode": self.frame_rate_mode,
            "creation_time": self.creation_time,
            "encoded_time": self.encoded_time,
            "encoder_tag": self.encoder_tag,
            "writing_app": self.writing_app,
            "gps_latitude": self.gps_latitude,
            "gps_longitude": self.gps_longitude,
            "gps_raw": self.gps_raw,
            "ffprobe_version": self.ffprobe_version,
            "pts_backwards_jumps": self.packet_stats.pts_backwards_jumps,
            "pts_gap_timestamps": self.packet_stats.pts_gap_timestamps[:25],
            "pts_jitter_ratio": self.packet_stats.pts_jitter_ratio,
            "errors": self.errors,
        }


def _detect_ffprobe_version() -> str:
    try:
        proc = subprocess.run(["ffprobe", "-version"], capture_output=True, text=True, timeout=5)
        if proc.returncode == 0 and proc.stdout:
            first_line = proc.stdout.splitlines()[0].strip()
            return first_line[:60]
    except Exception:
        pass
    return "unavailable"


def _analyze_packets(file_path: str, r_fps: float | None, avg_fps: float | None) -> PacketTimingStats:
    stats = PacketTimingStats()
    if r_fps and avg_fps and abs(r_fps - avg_fps) / max(r_fps, 0.1) > 0.03:
        stats.vfr_mode = "VFR"
    elif r_fps and avg_fps:
        stats.vfr_mode = "CFR"

    try:
        cmd = [
            "ffprobe",
            "-v",
            "quiet",
            "-select_streams",
            "v:0",
            "-show_entries",
            "packet=pts_time,dts_time",
            "-read_intervals",
            "%+#2000",
            "-of",
            "json",
            file_path,
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        if proc.returncode != 0 or not proc.stdout:
            return stats
        raw = json.loads(proc.stdout)
        packets = raw.get("packets") or []
        stats.packet_count = len(packets)
        pts_list: list[float] = []
        dts_list: list[float] = []
        for pkt in packets:
            pval = pkt.get("pts_time")
            dval = pkt.get("dts_time")
            if pval is not None:
                try:
                    pts_list.append(float(pval))
                except (TypeError, ValueError):
                    pass
            if dval is not None:
                try:
                    dts_list.append(float(dval))
                except (TypeError, ValueError):
                    pass

        # Decode order timestamps (DTS) must be monotonic; B-frames naturally reorder PTS in packet streams.
        for idx in range(1, len(dts_list)):
            if dts_list[idx] - dts_list[idx - 1] < -0.002:
                stats.pts_backwards_jumps += 1

        display_ts = sorted(pts_list) if pts_list else sorted(dts_list)
        if len(display_ts) < 3:
            return stats

        deltas: list[float] = []
        for idx in range(1, len(display_ts)):
            delta = display_ts[idx] - display_ts[idx - 1]
            if delta > 0:
                deltas.append(delta)

        if not deltas:
            return stats

        sorted_d = sorted(deltas)
        median_d = sorted_d[len(sorted_d) // 2]
        stats.median_delta_s = round(median_d, 6)
        if median_d > 0:
            mean_d = sum(deltas) / len(deltas)
            variance = sum((d - mean_d) ** 2 for d in deltas) / len(deltas)
            std_d = variance**0.5
            jitter_ratio = std_d / median_d
            stats.pts_jitter_ratio = round(jitter_ratio, 4)
            if jitter_ratio > 0.15:
                stats.vfr_mode = "VFR"
            elif stats.vfr_mode == "unknown":
                stats.vfr_mode = "CFR"

            # Record explicit presentation time-gap anomalies (> 3.5x nominal step and > 0.25s)
            gap_threshold = max(0.25, median_d * 3.5)
            for idx in range(1, len(display_ts)):
                delta = display_ts[idx] - display_ts[idx - 1]
                if delta > gap_threshold:
                    stats.pts_gap_timestamps.append(round(display_ts[idx - 1], 3))
    except Exception:
        pass
    return stats


def probe_video_forensics(file_path: str) -> ExtendedVideoMetadata:
    """Inspect a local video copy via ffprobe without modifying the file."""
    meta = ExtendedVideoMetadata(ffprobe_version=_detect_ffprobe_version())
    try:
        cmd = [
            "ffprobe",
            "-v",
            "quiet",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            file_path,
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        if proc.returncode != 0:
            meta.errors.append(f"ffprobe_exit_{proc.returncode}: {proc.stderr[:240]}")
            return meta
        raw = json.loads(proc.stdout)
    except FileNotFoundError:
        meta.errors.append("ffprobe_not_installed")
        return meta
    except subprocess.TimeoutExpired:
        meta.errors.append("ffprobe_timeout")
        return meta
    except Exception as exc:
        meta.errors.append(f"ffprobe_error: {type(exc).__name__}: {exc}")
        return meta

    fmt = raw.get("format") or {}
    meta.container_format = fmt.get("format_name")
    if fmt.get("duration"):
        try:
            meta.duration_seconds = round(float(fmt["duration"]), 3)
        except (TypeError, ValueError):
            pass
    if fmt.get("bit_rate"):
        try:
            meta.bit_rate = int(fmt["bit_rate"])
        except (TypeError, ValueError):
            pass

    fmt_tags = {str(k): str(v) for k, v in (fmt.get("tags") or {}).items()}
    all_tags = dict(fmt_tags)

    for stream in raw.get("streams") or []:
        stype = stream.get("codec_type")
        stags = {str(k): str(v) for k, v in (stream.get("tags") or {}).items()}
        for k, v in stags.items():
            all_tags.setdefault(k, v)

        if stype == "video" and meta.video_codec is None:
            meta.video_codec = stream.get("codec_name")
            meta.video_profile = stream.get("profile")
            meta.pixel_format = stream.get("pix_fmt")
            meta.width = int(stream["width"]) if stream.get("width") else None
            meta.height = int(stream["height"]) if stream.get("height") else None
            meta.fps = _parse_fraction(stream.get("r_frame_rate"))
            meta.avg_fps = _parse_fraction(stream.get("avg_frame_rate"))
            if meta.duration_seconds is None and stream.get("duration"):
                try:
                    meta.duration_seconds = round(float(stream["duration"]), 3)
                except (TypeError, ValueError):
                    pass
            if stream.get("nb_frames"):
                try:
                    meta.frame_count = int(stream["nb_frames"])
                except (TypeError, ValueError):
                    pass
            if meta.bit_rate is None and stream.get("bit_rate"):
                try:
                    meta.bit_rate = int(stream["bit_rate"])
                except (TypeError, ValueError):
                    pass

        elif stype == "audio" and not meta.has_audio:
            meta.has_audio = True
            meta.audio_codec = stream.get("codec_name")
            if stream.get("sample_rate"):
                try:
                    meta.audio_sample_rate = int(stream["sample_rate"])
                except (TypeError, ValueError):
                    pass
            if stream.get("channels"):
                try:
                    meta.audio_channels = int(stream["channels"])
                except (TypeError, ValueError):
                    pass
            if stream.get("duration"):
                try:
                    meta.audio_duration_seconds = round(float(stream["duration"]), 3)
                except (TypeError, ValueError):
                    pass

    lower_tags = {k.lower(): v for k, v in all_tags.items()}
    meta.tags = all_tags
    meta.creation_time = (
        lower_tags.get("creation_time")
        or lower_tags.get("date")
        or lower_tags.get("com.apple.quicktime.creationdate")
    )
    meta.creation_time_parsed = parse_timestamp_utc(meta.creation_time)
    meta.encoded_time = lower_tags.get("encoded_date") or lower_tags.get("tagged_date")
    meta.encoder_tag = lower_tags.get("encoder")
    meta.writing_app = (
        lower_tags.get("writing_application")
        or lower_tags.get("handler_name")
        or lower_tags.get("com.apple.quicktime.software")
    )

    for gps_key in ("com.apple.quicktime.location.iso6709", "location", "location-eng"):
        if gps_key in lower_tags:
            lat, lon = _parse_iso6709(lower_tags[gps_key])
            if lat is not None and lon is not None:
                meta.gps_latitude = lat
                meta.gps_longitude = lon
                meta.gps_raw = lower_tags[gps_key]
                break

    if meta.video_codec:
        meta.packet_stats = _analyze_packets(file_path, meta.fps, meta.avg_fps)
        meta.frame_rate_mode = meta.packet_stats.vfr_mode
        if meta.frame_count is None and meta.packet_stats.packet_count:
            meta.frame_count = meta.packet_stats.packet_count

    return meta
