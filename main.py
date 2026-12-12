import json, shutil, subprocess, sys, threading, time, uuid
from pathlib import Path
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

BASE = Path(__file__).parent
JOBS = BASE / "jobs"
STATIC = BASE / "static"
JOBS.mkdir(exist_ok=True)

MAX_SECONDS = 120
MAX_MB = 500
SEC_PER_FRAME = 0.07          # measured on this Mac: 471 frames in about 28 s
ONE_AT_A_TIME = threading.Semaphore(1)
_venv_py = BASE / ".venv" / "bin" / "python"
PY = str(_venv_py) if _venv_py.exists() else sys.executable
app = FastAPI()


def write_status(job_id, **kw):
    p = JOBS / job_id / "status.json"
    cur = json.loads(p.read_text()) if p.exists() else {}
    cur.update(kw)
    p.write_text(json.dumps(cur))


def video_seconds(path):
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", str(path)],
        capture_output=True, text=True)
    return float(r.stdout.strip())


def run_job(job_id):
    d = JOBS / job_id
    with ONE_AT_A_TIME:
        try:
            write_status(job_id, stage="preparing", started=time.time())
            small = d / "small.mp4"
            r = subprocess.run(
                ["ffmpeg", "-y", "-i", str(d / "input"),
                 "-vf", "scale='min(1280,iw)':-2,fps=30", "-an", str(small)],
                capture_output=True, text=True)
            if r.returncode:
                raise RuntimeError("ffmpeg could not read this video")
            write_status(job_id, stage="detecting")
            r = subprocess.run(
                [PY, str(BASE / "backend" / "roadsense_video_v3.py"),
                 "--video", str(small),
                 "--weights", str(BASE / "backend" / "roadsense_exp2.pt"),
                 "--out_dir", str(d / "out"),
                 "--conf", "0.2", "--ignore_bottom", "0", "--iou", "0.5"],
                capture_output=True, text=True)
            if r.returncode:
                raise RuntimeError(r.stderr[-500:])
            write_status(job_id, stage="done", finished=time.time(), log=r.stdout[-800:])
        except Exception as e:
            write_status(job_id, stage="error", error=str(e))


@app.post("/api/upload")
async def upload(file: UploadFile = File(...)):
    job_id = uuid.uuid4().hex[:10]
    d = JOBS / job_id
    d.mkdir()
    size, too_big = 0, False
    with open(d / "input", "wb") as f:
        while chunk := await file.read(1024 * 1024):
            size += len(chunk)
            if size > MAX_MB * 1024 * 1024:
                too_big = True
                break
            f.write(chunk)
    if too_big:
        shutil.rmtree(d)
        raise HTTPException(413, f"File is larger than {MAX_MB} MB.")
    try:
        secs = video_seconds(d / "input")
    except Exception:
        shutil.rmtree(d)
        raise HTTPException(400, "This file does not look like a video.")
    if secs > MAX_SECONDS:
        shutil.rmtree(d)
        raise HTTPException(413, f"Video is {round(secs)} s long. The limit is {MAX_SECONDS} s.")
    write_status(job_id, stage="queued", name=file.filename, seconds=round(secs, 1),
                 eta=round(secs * 30 * SEC_PER_FRAME + 10))
    threading.Thread(target=run_job, args=(job_id,), daemon=True).start()
    return {"job": job_id}


@app.get("/api/status/{job_id}")
def status(job_id: str):
    p = JOBS / job_id / "status.json"
    if not job_id.isalnum() or not p.exists():
        raise HTTPException(404, "Unknown job")
    s = json.loads(p.read_text())
    if s.get("stage") in ("preparing", "detecting") and "started" in s:
        s["elapsed"] = round(time.time() - s["started"])
    return s


@app.get("/api/current")
def current(request: Request):
    job = request.cookies.get("rs_job", "")
    p = JOBS / job / "status.json"
    if job.isalnum() and p.exists():
        s = json.loads(p.read_text())
        return {"job": job, "name": s.get("name"), "seconds": s.get("seconds"), "stage": s.get("stage")}
    return {"job": None}


@app.get("/data/{path:path}")
def data(path: str, request: Request):
    job = request.cookies.get("rs_job", "")
    if job.isalnum() and (JOBS / job / "status.json").exists():
        base = (JOBS / job / "out").resolve()
    else:
        base = (STATIC / "data").resolve()
    f = (base / path).resolve()
    if not str(f).startswith(str(base)) or not f.is_file():
        raise HTTPException(404)
    return FileResponse(f, headers={"Cache-Control": "no-store"})


app.mount("/", StaticFiles(directory=STATIC, html=True), name="static")