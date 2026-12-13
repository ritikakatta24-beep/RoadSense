# RoadSense

Detect potholes and cracks in road videos, track them across frames, estimate severity, and review the results in a web app.

**Demo video:** [Watch the screen recording](https://github.com/ritikakatta24-beep/RoadSense/raw/main/docs/demo.mp4) (5 MB)

![RoadSense logo](static/RoadSense_Pothole_Detection_Logo.png)

RoadSense is a student project. It is a working prototype, not a production inspection tool. The [Results](#results) and [Limitations](#limitations) sections say what it can and cannot do.

## Screenshots

| Video detection | Map & analytics |
|---|---|
| ![Video detection](docs/screenshots/01-video.png) | ![Map and analytics](docs/screenshots/02-map.png) |

| Review | Inspection report |
|---|---|
| ![Review](docs/screenshots/03-review.png) | ![Report table](docs/screenshots/04-report.png) |

![Evidence gallery](docs/screenshots/05-gallery.png)

## What it does

1. **Detects** potholes, alligator cracks and cracks with a YOLO11s model.
2. **Tracks** each damage across video frames (simple IoU tracker), so one pothole is counted once, not once per frame.
3. **Estimates severity** (Low / Medium / High) from box size, position and class.
4. **Shows the results** in four pages:
   - **Video Detection:** annotated video, detection log with filters, timeline markers. Clicking a detection jumps the video to that moment.
   - **Map & Analytics:** counts, severity and type charts, detections over time, and a map when GPS data exists.
   - **Inspection Report:** table with a snapshot and a "Watch in video" button for every detection, CSV export, and PDF through the browser print dialog.
   - **Review:** a person looks at each snapshot and confirms it, rejects it as a false alarm, or fixes the type. All pages and the report follow these choices.
5. **Live analysis (runs on your own computer):** upload a short road video and get a new analysis. Limits: 120 s and 500 MB, one job at a time.

## Results

### Model

| Item | Value |
|---|---|
| Model | Ultralytics YOLO11s |
| Data | RDD2022, India subset (not included here) |
| Classes | pothole, alligator_crack, crack (D40 → pothole, D20 → alligator_crack, D00/D01/D10/D11 → crack) |
| Dataset used | 3,318 damaged images + 1,500 clean images as background; 3,855 train / 963 validation (random 80/20 split) |
| Training | Google Colab T4. exp1: 640 px, 50 epochs. exp2: fine-tuned from exp1, 800 px, 40 epochs |
| **Validation (exp2)** | precision 0.556, recall 0.442, **mAP50 0.479**, mAP50-95 0.201 |
| Per-class mAP50 | pothole 0.435, alligator_crack 0.682, crack 0.320 |

The RDD2022 test set has no public labels, so the 963-image validation split is the only metric. A random split of sequential driving images can leak near-duplicate frames between train and validation, so treat these numbers as optimistic.

### On a real video (the demo)

The demo is one 83 s bike video (1280 px wide, 30 fps, 2,483 frames) that the model never saw in training. The pipeline kept **28 tracks**. I checked every snapshot by hand:

- 3 clear false alarms: a shadow line read as a crack, grass read as a pothole, water on the road read as a pothole.
- 1 wrong type: an object named alligator crack that is a pothole.
- Several potholes were missed, mostly close to the bike or right beside it.
- Some boxes are too small, and one pothole got two overlapping boxes.

A confidence threshold cannot remove the false alarms: they scored 45 to 58%, higher than many real detections. That is why the app has a human review step.

### A fine-tuning experiment that did not work

I labeled 85 frames (35 with potholes, 93 pothole boxes) from 8 online bike and car videos in Roboflow and fine-tuned the model on RDD plus these frames (repeated 4 times). The RDD score stayed about the same (mAP50 0.467 vs 0.479, measured on different random splits, so the two numbers are not directly comparable), but **on the bike video the new model was worse**: 11 tracks instead of 28, with 4 false alarms (a hut, mud with dried leaves, a tree shadow, a crack called a pothole). So the final model is exp2. My reading is that 85 frames from a few videos was too little and too one-sided. The next attempt needs several hundred frames from many different videos, and consistent crack labels.

### Speed

On a MacBook Air (CPU only), a 15.7 s clip (471 frames) took 27.75 s end to end. This is one measurement, so use it as a rough guide only.

## Limitations

- **Missed potholes.** Recall is low (0.44 on validation) and close-range potholes are often missed.
- **False alarms** on shadows, water, vegetation and some objects.
- **Domain gap.** RDD images differ from bike and car footage in height, angle and motion blur. Night footage and car footage are weak.
- **Severity is an estimate.** It comes from box area, position and class, and the thresholds (`LOW_MAX 0.8`, `MED_MAX 3.0`) are not tuned. It is not an official rating, and the app does not measure real sizes (no camera calibration).
- **GPS.** The demo video has no GPS data, so the map uses a **simulated route**, clearly labeled "Demo route". Uploaded videos show "No GPS data". Uploading a GPX track together with a video is **not built yet**. The converter `convert_gpx.py` turns a phone GPX track into the `gps.csv` the map reads, but it is a manual step.
- **Boxes in the snapshots and the video show the model's original label**, even after a reviewer corrects the type. The report shows the corrected type and notes the change.
- **Review choices are saved in the browser.** Other visitors see the saved `static/data/review.csv`, not your clicks. Use "Download review.csv" to export your choices.
- **Live analysis needs a real computer.** It is not enabled in a hosted demo.

## Run it

### Demo only (no model needed)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --port 8000
```

Open http://localhost:8000.

### With live analysis

```bash
brew install ffmpeg            # macOS; install ffmpeg any other way on Linux or Windows
pip install -r requirements-live.txt
uvicorn main:app --port 8000
```

`requirements-freeze.txt` lists the exact package versions that worked on my machine (Python 3.14). Run `uvicorn` without `--reload`, because a reload would stop a video that is being processed.

### Command line

```bash
python backend/roadsense_video_v3.py --video your_video.mp4 \
  --weights backend/roadsense_exp2.pt --out_dir out \
  --conf 0.2 --ignore_bottom 0 --iou 0.5
```

It writes `report.csv`, `annotated.mp4`, `detections.json` and a `snapshots/` folder.

## Project structure

```
main.py                 FastAPI app: serves the pages and runs live analysis jobs
backend/                detection and tracking script, model weights (exp2)
static/                 the four pages, shared review.js and upload.js
static/data/            demo results: report.csv, annotated.mp4, snapshots/, review.csv, gps.csv
convert_gpx.py          GPX track to gps.csv converter
docs/                   screenshots and the demo recording
requirements*.txt       demo, live analysis, and exact versions
```

## What I would do next

1. Collect several hundred frames from many bike and car videos (day, night, wet roads) and label them with consistent rules, including hard negatives such as shadows, puddles and grass.
2. Hold out whole videos for testing, and split by video, not by random frame.
3. Tune the severity thresholds against a reviewed set.
4. Let users upload a GPX track (and the time they pressed record) together with the video, so the map shows real positions. Record test videos together with a GPS log.
5. Add a database so that review choices are shared between reviewers.

## Credits

- Demo video: *Ravinder Yadav* on [Pexels](https://www.pexels.com/). Check the Pexels license before reusing it.
- Dataset: Road Damage Dataset 2022 (RDD2022). Not included in this repository; download it from its official source and check its license.
- Models and tools: [Ultralytics YOLO11](https://github.com/ultralytics/ultralytics), FastAPI, Leaflet, OpenStreetMap, Tailwind CSS.
- Page designs were drafted with Stitch.