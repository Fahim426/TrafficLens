# TrafficLens AI

Local traffic counting for a roadside survey in Kerala, monitored from the UAE.
Read PROGRESS.md for the current phase before changing anything.

## Rules

- Build one phase at a time. Do not start the next phase unless asked.
- Never send road footage, frames or camera addresses to any cloud service.
- Never save video by default. Never commit footage, results, weights or secrets.
- The user is a beginner on Windows PowerShell with Python 3.11. Explain in plain English.
- Say what was actually run. Mark hardware or real-road checks as pending until done.
- Install the CUDA build of PyTorch through setup.bat. Plain `pip install torch` is CPU-only.
- Do not use half precision (FP16): GTX 16-series cards can return no detections with it.
- Process every frame of a video file. Count from video timestamps, never inference speed.
- Read `CAP_PROP_POS_MSEC` after `read()`. Before it, the time is one frame late.
- Missing video is unknown traffic, never zero.
- Detect at 960 pixels on a GPU. At 640, motorcycles side by side merge into one.
- Counting needs about 25 FPS. Below 15, fast vehicles are missed, so keep the live loop light.
- A vehicle crossing both road lines is one trip. `Crossing.repeat` keeps it out of the overall total.
- Every `/api` route needs a paired device by default. Routes that change something also need
  `Depends(operator)` or `Depends(owner)`. Permissions are checked on the server.
- Keep listening on 127.0.0.1 only. Never use Tailscale Funnel or another public tunnel.
- The live preview is off by default, ends after 60 seconds and is never written to disk.
- The counter is a separate program from the dashboard. It stops when its input closes.
- A crash or freeze is repaired by the level above: Task Scheduler, `watchdog.py`, the dashboard
  (`care.py`), the counter. Each child closes when its input closes. Keep the restart limit.
- Never restart the counter because the camera is off or refuses the password.
- Everything printed goes into `logs`, so never print an error text that could name the camera.
- The only outside service is Healthchecks.io, approved by the user on 2026-12-25. It gets an empty
  signal and nothing else. Its link is a secret. Ask the user before adding any other service.
- Never call passing traffic views, viewers or impressions. Visibility time needs a measured
  distance and a speed, each with how it was found. Otherwise show "unavailable".
- Averages use only valid hours (`fieldreport.py`), and compare matching hours of the day.
- A check clip is recorded only when a person asks, and must never stop the survey. Hide the
  app's own count until the hand count is saved.
- Add holidays for a new year only from the Kerala Gazette. Do not guess dates.
- Never change an old entry in `MIGRATIONS`. Add a new one. Never delete the user's `data`.
- Each run saves absolute totals for its own rows, so saving twice cannot double count.
- Never print or log the camera password or full camera address.
- Retry a refused camera login slowly. Many cameras lock the account.
- Do not view frames of the user's footage. Check results with numbers instead.
- The model has no autorickshaw class and usually says "truck". Show that group as
  `auto/truck`. Total vehicles is the main figure.

## Layout

- `main.py`: command line, video file loop and live camera loop
- `trafficlens/session.py`: one counting run, joining counter, totals and view check
- `trafficlens/store.py`: SQLite results, migrations, backup and restore, one-counter lock
- `trafficlens/summary.py`: dashboard figures, CSV rows and gaps from stored minutes
- `trafficlens/fieldreport.py`: survey report: valid hours, averages, hand counts, visibility time
- `trafficlens/holidays.py`: Kerala public holidays, Dec 2026 to Dec 2027
- `trafficlens/reports.py`: CSV and PDF downloads
- `trafficlens/server.py`: dashboard server on 127.0.0.1, starts and stops the counter
- `trafficlens/access.py`: owner, operator and viewer roles, pairing codes, Tailscale checks
- `trafficlens/preview.py`: 60-second live picture, passed in memory between the two programs
- `trafficlens/tailscale.py`: reads whether Tailscale Serve is ready
- `trafficlens/watchdog.py`: unattended mode. Runs the dashboard, keeps the log, restarts it
- `trafficlens/care.py`: inside the dashboard, restarts a counter that crashed or stands still
- `trafficlens/alerts.py`: a signal to Healthchecks.io each minute while pictures are counted
- `trafficlens/restarts.py`: at most 5 restarts an hour, waiting longer each time
- `trafficlens/health.py`: graphics card temperature, disk, battery and uptime
- `trafficlens/unattended.ps1`: startup task and sleep settings, used by `unattended.bat`
- `trafficlens/clock.py`: India time. Store UTC, show India time
- `web/`: React source. `npm run build` writes `trafficlens/static`, which is kept
- `trafficlens/live.py`: `.env` settings, RTSP reading thread, reconnecting
- `field-checklist.html`: for the person at the road. Must print on one A4 page
- `trafficlens/recording.py`: opt-in check clips, deleted after 7 days
- `trafficlens/tracking.py`: device choice, YOLO and ByteTrack
- `trafficlens/counting.py`: crossing rules, stable labels, duplicate and rider handling
- `trafficlens/scene.py`: saved main road, side road and footpath lines, as fractions of the frame
- `trafficlens/editor.py`: click-to-draw setup window
- `trafficlens/results.py`: minute totals and CSV export
- `trafficlens/view_check.py`: camera movement warning
- `trafficlens/display.py`: drawing on frames
- `tests/`: automated checks, with their own database. `rtsp_camera.py` is a pretend camera and needs ffmpeg

## Commands

```powershell
.\setup.bat
.\run.bat --video "inputs\road.mp4" --setup
.\run.bat --video "inputs\road.mp4"
.\start.bat --setup
.\start.bat
.\run.bat --backup
.\run.bat --restore "backups\FILE.db"
.\unattended.bat status
.\.venv\Scripts\python.exe -m pytest
```
