#!/usr/bin/env python3
"""
G-force based video transform renderer.
入力動画にG値ベースのtranslate/rotate/scaleを適用し、音声付き動画を出力する。

Usage:
  source .venv/bin/activate
  python render_gforce.py [input.mov] [output.mp4]
"""

import json
import math
import os
import subprocess
import sys
import tempfile
from bisect import bisect_left
from datetime import datetime, timedelta, timezone

import cv2
import numpy as np

# ── Config ──
DATA_PATH = "gps_kasokudo.json"

# GPS offset: GPSデータ先頭から何秒目が動画の0:00に対応するか
GPS_OFFSET_SEC = 3 * 60 + 57  # 03:57

# Moving average window
MA_WINDOW = 40

# Transform parameters
SHIFT_PX = 180     # 1Gあたりの平行移動px
ROLL_DEG = 35      # 1Gあたりのロール角度
PITCH_DEG = 20     # 1Gあたりのピッチ角度
BASE_SCALE = 1.25  # 黒縁防止の拡大率
G_CONST = 9.81


def parse_timestamp(ts: str) -> float:
    dt = datetime.fromisoformat(ts)
    return dt.timestamp() * 1000


def apply_ma(data: list[dict], win: int) -> list[dict]:
    half = win // 2
    result = []
    n_data = len(data)
    for i, d in enumerate(data):
        lo = max(0, i - half)
        hi = min(n_data - 1, i + half)
        n = hi - lo + 1
        sx = sum(data[j]["x"] for j in range(lo, hi + 1))
        sy = sum(data[j]["y"] for j in range(lo, hi + 1))
        sz = sum(data[j]["z"] for j in range(lo, hi + 1))
        result.append({**d, "x": sx / n, "y": sy / n, "z": sz / n})
    return result


def remove_gravity_and_project(data: list[dict]) -> list[dict]:
    static_n = 40
    static_samples = data[:min(static_n, len(data))] + data[max(0, len(data) - static_n):]
    gx = sum(d["x"] for d in static_samples) / len(static_samples)
    gy = sum(d["y"] for d in static_samples) / len(static_samples)
    gz = sum(d["z"] for d in static_samples) / len(static_samples)

    pitch = math.atan2(-gy, math.sqrt(gx * gx + gz * gz))
    roll = math.atan2(gx, gz)
    cp, sp = math.cos(pitch), math.sin(pitch)
    cr, sr = math.cos(roll), math.sin(roll)

    result = []
    for d in data:
        ax, ay, az = d["x"] - gx, d["y"] - gy, d["z"] - gz
        lat_g = ax * cr - az * sr
        long_g = ax * sr * sp + ay * cp + az * cr * sp
        result.append({"t": d["t"], "latG": lat_g, "longG": long_g})
    return result


def find_nearest_idx(times: list[float], target: float) -> int:
    if not times:
        return -1
    idx = bisect_left(times, target)
    if idx == 0:
        return 0
    if idx >= len(times):
        return len(times) - 1
    if abs(times[idx - 1] - target) <= abs(times[idx] - target):
        return idx - 1
    return idx


def build_transform_matrix(w: int, h: int, lat_g: float, long_g: float) -> np.ndarray:
    tx = lat_g * SHIFT_PX
    ty = -(long_g * SHIFT_PX * 0.6)
    roll_rad = math.radians(-(lat_g * ROLL_DEG))
    scale = BASE_SCALE
    cx, cy = w / 2, h / 2
    cos_r = math.cos(roll_rad)
    sin_r = math.sin(roll_rad)
    M = np.array([
        [scale * cos_r, -scale * sin_r, cx * (1 - scale * cos_r) + cy * scale * sin_r + tx],
        [scale * sin_r,  scale * cos_r, cy * (1 - scale * cos_r) - cx * scale * sin_r + ty],
    ], dtype=np.float64)
    return M


def main():
    input_path = sys.argv[1] if len(sys.argv) > 1 else "mikawawan_skyline.mov"
    output_path = sys.argv[2] if len(sys.argv) > 2 else "output.mp4"

    # Load accelerometer data
    print("Loading telemetry data...")
    with open(DATA_PATH) as f:
        raw = json.load(f)

    accel_data = [
        {"x": p["x"], "y": p["y"], "z": p["z"], "t": parse_timestamp(p["timestamp"])}
        for p in raw["accelerometer"]
    ]
    data_start_time = accel_data[0]["t"]

    print("Processing accelerometer data...")
    smoothed = apply_ma(accel_data, MA_WINDOW)
    corrected = remove_gravity_and_project(smoothed)
    corrected_times = [d["t"] for d in corrected]

    # Open input video
    cap = cv2.VideoCapture(input_path)
    if not cap.isOpened():
        print(f"Error: cannot open {input_path}")
        sys.exit(1)

    fps = cap.get(cv2.CAP_PROP_FPS)
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    print(f"Input: {input_path} ({w}x{h} @ {fps:.2f}fps, {total_frames} frames)")

    # Write to temp file first, then mux audio
    tmp_video = tempfile.NamedTemporaryFile(suffix=".mp4", delete=False).name
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    out = cv2.VideoWriter(tmp_video, fourcc, fps, (w, h))

    # Render frames
    print("Rendering...")
    frame_idx = 0
    while True:
        ret, frame = cap.read()
        if not ret:
            break

        video_time = frame_idx / fps
        data_t = data_start_time + (GPS_OFFSET_SEC + video_time) * 1000

        tolerance = 2000
        if corrected_times[0] - tolerance <= data_t <= corrected_times[-1] + tolerance:
            idx = find_nearest_idx(corrected_times, data_t)
            lat_g = -corrected[idx]["latG"] / G_CONST
            long_g = -corrected[idx]["longG"] / G_CONST
            M = build_transform_matrix(w, h, lat_g, long_g)
            frame = cv2.warpAffine(frame, M, (w, h),
                                   flags=cv2.INTER_LINEAR,
                                   borderMode=cv2.BORDER_REFLECT_101)

        out.write(frame)
        frame_idx += 1

        if frame_idx % 300 == 0:
            pct = frame_idx / total_frames * 100
            print(f"  {frame_idx}/{total_frames} ({pct:.1f}%)")

    cap.release()
    out.release()
    print(f"  {frame_idx}/{total_frames} (100.0%)")

    # Mux audio from original video
    print("Muxing audio...")
    cmd = [
        "ffmpeg", "-y",
        "-i", tmp_video,
        "-i", input_path,
        "-c:v", "copy",
        "-c:a", "aac",
        "-map", "0:v:0",
        "-map", "1:a:0?",
        "-shortest",
        output_path,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    os.unlink(tmp_video)

    if result.returncode != 0:
        print(f"ffmpeg error: {result.stderr}")
        sys.exit(1)

    print(f"\nDone! -> {output_path}")


if __name__ == "__main__":
    main()
