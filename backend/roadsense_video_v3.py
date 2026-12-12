"""
RoadSense - video pipeline (v3)

What changed from v2:
  * Detection runs ONCE and is saved to detections.json. After that you can
    change --conf / --min_frames / --iou in seconds (add --no_video to skip
    the video re-render while tuning).
  * Uses its own simple IoU tracker instead of the YOLO/ByteTrack one.
  * Prints diagnostics so you can see why damage was kept or dropped.

Usage in Colab (GPU on, Drive mounted, ultralytics installed):
  !python roadsense_video_v3.py --video /content/bike_small.mp4 --out_dir /content/output_bike
Tuning without re-detecting:
  !python roadsense_video_v3.py --video /content/bike_small.mp4 --out_dir /content/output_bike --conf 0.25 --min_frames 3 --no_video
"""
import argparse
import csv
import json
import os
import shutil
import subprocess
from collections import Counter

CLASS_WEIGHT = {"pothole": 1.5, "alligator_crack": 1.2, "crack": 0.8}
COLORS = {"Low": (0, 200, 0), "Medium": (0, 165, 255), "High": (0, 0, 255)}  # BGR
LOW_MAX, MED_MAX = 0.8, 3.0   # severity thresholds (not tuned yet)


def severity_score(box, w, h, cls_name):
    """Bigger damage = worse. Damage higher in the frame is farther away
    (looks smaller), so it gets a boost."""
    x1, y1, x2, y2 = box
    area_ratio = ((x2 - x1) * (y2 - y1)) / (w * h)
    y_center = ((y1 + y2) / 2) / h
    perspective = 1.0 + (1.0 - y_center)
    return area_ratio * perspective * CLASS_WEIGHT.get(cls_name, 1.0) * 100


def severity_label(score):
    if score < LOW_MAX:
        return "Low"
    return "Medium" if score < MED_MAX else "High"


def iou(a, b):
    ix1, iy1 = max(a[0], b[0]), max(a[1], b[1])
    ix2, iy2 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


# ---------------------------------------------------------------- stage 1
def detect_all(args, cache_path):
    """Run the model on every frame (slow part) and cache the raw detections."""
    video = os.path.abspath(args.video)
    detect_conf = min(args.detect_conf, args.conf)
    if os.path.exists(cache_path) and not args.redo:
        with open(cache_path) as f:
            data = json.load(f)
        if (data.get("video") == video and data.get("weights") == args.weights
                and data.get("imgsz") == args.imgsz and data.get("detect_conf", 1) <= args.conf):
            print(f"Using cached detections: {cache_path}")
            return data
        print("Cache does not match these settings, detecting again...")

    import cv2
    from ultralytics import YOLO
    model = YOLO(args.weights)
    cap = cv2.VideoCapture(args.video)
    if not cap.isOpened():
        raise SystemExit(f"Cannot open video: {args.video}")
    W, H = int(cap.get(3)), int(cap.get(4))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    frames = []
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        r = model.predict(frame, conf=detect_conf, imgsz=args.imgsz, verbose=False,
                  agnostic_nms=True, iou=0.5)[0]
        dets = []
        for box, c, cf in zip(r.boxes.xyxy.tolist(), r.boxes.cls.tolist(), r.boxes.conf.tolist()):
            dets.append([model.names[int(c)], round(float(cf), 3)] + [round(v, 1) for v in box])
        frames.append(dets)
    cap.release()
    data = {"video": video, "weights": args.weights, "imgsz": args.imgsz,
            "detect_conf": detect_conf, "fps": fps, "W": W, "H": H, "frames": frames}
    with open(cache_path, "w") as f:
        json.dump(data, f)
    return data


# ---------------------------------------------------------------- stage 2
def track_all(data, args):
    """Link detections across frames with a simple IoU tracker."""
    W, H = data["W"], data["H"]
    active, tracks, frame_tracks = {}, {}, []
    next_id = 1
    for idx, all_dets in enumerate(data["frames"]):
        dets = [d for d in all_dets
                if d[1] >= args.conf and (d[3] + d[5]) / 2 <= H * (1 - args.ignore_bottom)]
        active = {t: a for t, a in active.items() if idx - a["last"] <= args.max_gap}

        pairs = []
        for tid, a in active.items():
            for di, d in enumerate(dets):
                v = iou(a["box"], d[2:])
                if v >= args.iou:
                    pairs.append((v, tid, di))
        pairs.sort(reverse=True)
        used_t, assign = set(), {}
        for v, tid, di in pairs:
            if tid in used_t or di in assign:
                continue
            used_t.add(tid)
            assign[di] = tid

        row = []
        for di, d in enumerate(dets):
            name, cf, box = d[0], d[1], d[2:]
            tid = assign.get(di)
            if tid is None:
                tid, next_id = next_id, next_id + 1
                tracks[tid] = {"types": Counter(), "frames": 0, "max_conf": 0.0,
                               "max_score": 0.0, "first": idx, "last": idx, "best_idx": idx}
            active[tid] = {"box": box, "last": idx}
            score = severity_score(box, W, H, name)
            t = tracks[tid]
            t["types"][name] += 1
            t["frames"] += 1
            t["last"] = idx
            t["max_conf"] = max(t["max_conf"], cf)
            if score > t["max_score"]:
                t["max_score"], t["best_idx"] = score, idx
            row.append((tid, name, box, cf))
        frame_tracks.append(row)
    return tracks, frame_tracks


def confirm(tracks, fps, min_frames):
    info = {}
    for tid, t in tracks.items():
        if t["frames"] >= min_frames:
            info[tid] = {
                "type": t["types"].most_common(1)[0][0],
                "severity": severity_label(t["max_score"]),
                "score": round(t["max_score"], 2),
                "conf": round(t["max_conf"], 2),
                "frames": t["frames"],
                "start": round(t["first"] / fps, 1),
                "end": round(t["last"] / fps, 1),
                "best_idx": t["best_idx"],
            }
    return info


# ---------------------------------------------------------------- stage 3
def render(args, data, frame_tracks, info, snap_dir):
    import cv2
    W, H, fps = data["W"], data["H"], data["fps"]
    snapshot_at = {}
    for tid, d in info.items():
        snapshot_at.setdefault(d["best_idx"], []).append(tid)

    cap = cv2.VideoCapture(args.video)
    raw = os.path.join(args.out_dir, "annotated_raw.mp4")
    writer = cv2.VideoWriter(raw, cv2.VideoWriter_fourcc(*"mp4v"), fps, (W, H))
    for i, row in enumerate(frame_tracks):
        ok, frame = cap.read()
        if not ok:
            break
        for tid, name, box, cf in row:
            if tid not in info:
                continue
            sev = info[tid]["severity"]
            x1, y1, x2, y2 = map(int, box)
            cv2.rectangle(frame, (x1, y1), (x2, y2), COLORS[sev], 2)
            cv2.putText(frame, f"{name} {sev} #{tid}", (x1, max(y1 - 6, 14)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, COLORS[sev], 2)
        writer.write(frame)
        for tid in snapshot_at.get(i, []):
            d = info[tid]
            cv2.imwrite(os.path.join(snap_dir, f"{tid}_{d['type']}_{d['severity']}.jpg"), frame)
    cap.release()
    writer.release()

    final = os.path.join(args.out_dir, "annotated.mp4")
    done = False
    if shutil.which("ffmpeg"):
        r = subprocess.run(["ffmpeg", "-y", "-nostdin", "-loglevel", "error", "-i", raw,
                            "-vcodec", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", final])
        done = r.returncode == 0
    if done:
        os.remove(raw)
    else:
        os.replace(raw, final)


def run(args):
    os.makedirs(args.out_dir, exist_ok=True)
    snap_dir = os.path.join(args.out_dir, "snapshots")
    os.makedirs(snap_dir, exist_ok=True)

    data = detect_all(args, os.path.join(args.out_dir, "detections.json"))
    fps, frames = data["fps"], data["frames"]

    # diagnostics on the raw detections
    allc = [d[1] for fr in frames for d in fr]
    print(f"Frames: {len(frames)} ({len(frames) / fps:.0f}s) | raw detections: {len(allc)}")
    for thr in (0.15, 0.3, 0.5):
        n = sum(1 for c in allc if c >= thr)
        nf = sum(1 for fr in frames if any(d[1] >= thr for d in fr))
        print(f"  conf >= {thr}: {n} detections in {nf} frames")

    tracks, frame_tracks = track_all(data, args)
    info = confirm(tracks, fps, args.min_frames)
    lengths = sorted((t["frames"] for t in tracks.values()), reverse=True)
    print(f"Tracks (conf >= {args.conf}): {len(tracks)} | longest (frames): {lengths[:10]}")
    print(f"Kept (seen in >= {args.min_frames} frames): {len(info)}")

    cols = ["track_id", "type", "severity", "score", "conf", "frames", "start", "end"]
    with open(os.path.join(args.out_dir, "report.csv"), "w", newline="") as f:
        wr = csv.writer(f)
        wr.writerow(cols)
        for tid, d in sorted(info.items(), key=lambda kv: kv[1]["start"]):
            wr.writerow([tid] + [d[c] for c in cols[1:]])

    if not args.no_video:
        render(args, data, frame_tracks, info, snap_dir)
    print("By type:    ", dict(Counter(d["type"] for d in info.values())))
    print("By severity:", dict(Counter(d["severity"] for d in info.values())))
    print("Saved to:", args.out_dir)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--weights", default="/content/drive/MyDrive/RoadSense/runs/exp2/weights/best.pt")
    ap.add_argument("--out_dir", default="/content/output")
    ap.add_argument("--conf", type=float, default=0.3, help="confidence cutoff for tracking")
    ap.add_argument("--detect_conf", type=float, default=0.15, help="lowest confidence saved in the cache")
    ap.add_argument("--min_frames", type=int, default=5, help="min frames a damage must be seen")
    ap.add_argument("--iou", type=float, default=0.25, help="box overlap needed to link frames")
    ap.add_argument("--max_gap", type=int, default=5, help="frames a damage may disappear and still be linked")
    ap.add_argument("--imgsz", type=int, default=800)
    ap.add_argument("--ignore_bottom", type=float, default=0.0,
                    help="ignore this fraction of the frame bottom (car hood / handlebar), e.g. 0.1")
    ap.add_argument("--redo", action="store_true", help="ignore the cache and detect again")
    ap.add_argument("--no_video", action="store_true", help="skip writing the annotated video")
    run(ap.parse_args())
