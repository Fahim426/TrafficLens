# Progress

## Phase 7: field survey report. Built 2026-12-25, real survey pending

- The dashboard has a **Survey report** for each survey, also as a PDF: valid hours, missing time,
  each direction, busiest hours, weekdays against weekends over matching hours, and pedestrians
  apart. Kerala public holidays to the end of 2027 are marked, and other days can be marked.
- A 10-minute check clip is recorded from the page while counting carries on. Hand counts are typed
  in for daylight, dusk, night and rain. The app's own count stays hidden until they are saved.
- Visibility time says "unavailable" until a measured distance and a speed are filled in.
- `run.bat --restore` brings back a backup, and keeps the results from before.
- `field-checklist.html` is a one-page list for the person at the road. It prints on one A4 page.
- 150 automated tests passed across all phases, 16 of them new.
- Rehearsed in Edge with the real program, model and graphics card, and a pretend camera playing
  the road clip: 29.9 frames per second before and 27.3 to 29.7 while a clip was recorded, and
  the recording left no gap. The clip was shortened to 15 s for this test. The 14-day report
  and its PDF were checked with made-up numbers only, on a wide page and at phone width.

### Still to check

- [ ] Two-hour trial, then a full day, with the real camera
- [ ] A full 10-minute check clip with the real camera, without slowing the count
- [ ] Hand counts of at least 200 vehicles per direction in daylight, dusk, night and rain
- [ ] The 14 days themselves
- [ ] Measured distance and speed for the planned screen
- [ ] Bring back a backup on the Kerala laptop

## Phase 6: running unattended. Built 2026-12-25, real laptop and alert email pending

- `unattended.bat on` starts TrafficLens with Windows, before anyone signs in, and keeps the
  laptop awake. `off` brings back the exact old settings. `status` only looks.
- A crashed or frozen counter or dashboard is started again, at most 5 times an hour. Every
  restart is listed on the page, and the time without counting is listed as missing.
- The page shows graphics card temperature, uptime and disk space, and warns about battery
  power, heat and a full disk. The log is limited to about 11 MB.
- Email alerts through Healthchecks.io, chosen by the user. While pictures are counted, the
  dashboard sends an empty signal each minute. The service emails when they stop for about
  10 minutes, and when they return. Off until `ALERT_URL` is filled in. The real app was
  tried against the real service with a made-up link: it noticed that the link is unknown,
  and showed that on the page. No email has been sent yet, because there is no account.
- 134 automated tests passed across all phases, 26 of them new.
- Rehearsed with the real programs, model and graphics card, and a pretend camera playing the
  road clip. Counting started by itself in 17 s, came back 16 s after the counter was killed,
  and 58 s after the dashboard was frozen. That freeze test used shorter waits than normal.
  With the normal waits it should take about 3 minutes. After the watchdog was killed,
  everything saved and closed in 1.3 s, and the next start carried on. All 4 runs together
  had 12 vehicles, no two runs overlapped, and all gaps were listed.
- The power settings were changed and restored exactly on a temporary copy of the Windows
  power plan. The startup task was built and checked, but not added to Windows.

### Still to check

- [ ] The user makes the Healthchecks.io account, and `run.bat --test-alert` gives an email
- [ ] Router off for 15 minutes: one email that it stopped, and one that it is back
- [ ] `unattended.bat on` and `off` on the real laptop, with the Windows permission question
- [ ] Restart without signing in: counting, graphics card and Tailscale come back
- [ ] End the app in Task Manager, and see it return
- [ ] Several days without a break: memory, heat and log


## Phase 5: watching from another device. Built 2026-12-25, real Tailscale pending

- The dashboard can be opened through Tailscale Serve by devices paired with a one-time
  code. Default is look only. Starting and stopping, and the live picture, are separate
  permissions. Only the laptop's own page can add or remove devices.
- 108 automated tests passed across all phases. The 14 new ones cover every address of the
  API without pairing and as a viewer, public visitors, faked headers, wrong and old codes,
  a stolen cookie, removed devices and the end of the live picture.
- Rehearsed in Edge with the real program, a pretend camera showing a test pattern, and a
  stand-in that adds the same headers as Tailscale Serve (taken from its source code), at
  iPhone size: pairing, look-only page, live picture (4.8 pictures per second, stopped by
  the server after 60.1 s), lost connection, recovery and removing the phone.
- Counting stayed at about 30 frames per second while the picture was open.
- The database gains a table for paired devices. Older files are upgraded after a backup.

### Still to check

- [ ] Tailscale on the real laptop and iPhone (it is not installed on the development laptop)
- [ ] From the UAE over mobile data: counts update, the picture stops, and access fails with
  Tailscale switched off
- [ ] Speed of the live picture between India and the UAE

## Phase 4: stored results and dashboard. Built 2026-12-25, real camera pending

- `start.bat` now opens a dashboard at http://127.0.0.1:8000. It starts and stops the
  counter, which is a separate program. Results are in `data/trafficlens.db`.
- 94 automated tests passed across all phases. The Phase 4 ones cover saving, restarts,
  days changing at midnight in India, missing time, exports, backup and page security.
- Full program on the whole second clip with `scenes/suggested.json`: 61 vehicles on the
  dashboard and in the CSV, and the two CSV tables were identical.
- Whole app with the real model and a pretend camera playing that clip: the dashboard
  program was killed while counting. The counter saved and closed in 1.6 s, the survey
  continued by itself at the next start, and the total was exactly 6 + 6 = 12. The closed
  time and a lost connection were listed as missing. The password was not in the output
  or the database.
- Speed in that test: about 27 to 31 frames per second counted, without the live window.
- The page was checked in Edge: dark, light, wide and phone width.
- Live CSV files now use India time, not the computer's own clock.

### Still to check

- [ ] The user opens `start.bat` and starts a count with the Hikvision camera
- [ ] Compare the dashboard and CSV for the same 10 minutes of the real camera
- [ ] Setup on the Kerala laptop (needs `setup.bat` run again for the new packages)
- [ ] Counting for many hours or days without stopping
- Recording a check clip needed the survey stopped. Solved in Phase 7.

## Side road line. Added 2026-12-25

- Setup has an optional side road line after the main road, with its own two direction
  names. Each road has its own totals, and the overall total has each vehicle once.
- Second road clip, `scenes/suggested.json` with a side road line added: main road 52,
  side road 16, overall 61. Seven vehicles crossed both lines. This replayed saved
  tracks of the whole clip. The full program was run on a 22 s piece of it.
- 74 automated tests passed.
- Test files were deleted afterwards, so repeating these checks needs a new full run.
- [x] Full program on the whole clip: also 52, 16 and 61
- [ ] The user draws the side road line in the real window
- [ ] Hand count on both roads

## Motorcycles side by side. Changed 2026-12-25

- The user saw motorcycle groups counted as one. On an NVIDIA GPU, detection now runs at
  960 pixels, not 640. `--detail normal` goes back to 640.
- Second road clip, `scenes/suggested.json`: 52 vehicles, was 53. At 960 the pair at 2:20
  counts as two. The two counts that disappeared (2:58 and 3:43) were riders who took
  over the track of a motorcycle parked on the left, so they were false extras.
- The user's own line, far away at the top right, gives 44 at both sizes. Setup and the
  running totals now warn when the road line is that far away.
- 70 automated tests passed.
- The user drew it there to catch the junction. That line catches none of the 9
  vehicles that only use the side road (rough test line at 77% across). The side road line below solves this.

## Phase 3: live camera. Built 2026-12-25, real camera pending

### Done and run on the development laptop

- 69 automated tests passed across all phases. Three of them run the whole live program
  against a pretend RTSP camera on this computer: lost connection, wrong password,
  and a recorded clip that agrees with its own counts.
- The second road clip, streamed as a live camera for 284 s with the real model and the
  visible window: 48 vehicles live, 49 from the file, using the user's own line. This
  was before the double-count fix below, which removes one from both.
- 27.9 frames per second counted on the GTX 1650, from a 30 FPS stream.
- Frame rate matters. In one 42 s stretch: 11 vehicles at 30 FPS, 10 at 15, 7 at 10.
  The app warns below 14 and saves `frames_per_second` for every minute.
- Counting has its own thread, because a slow or dragged window made it miss vehicles.
- The laptop seemed to sleep for about 17 hours during one run. The app carried on
  afterwards and saw the time as missing video.

### Still to check

- [ ] A real RTSP camera (the user has CCTV at home; brand and RTSP support not known)
- [ ] 15 minutes live, unplug the camera's network for a minute, confirm it recovers
- [ ] A 10-minute check clip compared with a hand count
- [ ] Setup and live counting on the Kerala laptop

## Pedestrians on both sides. Added 2026-12-25

- Setup takes two clicks for a line on the left footpath and two for the right. Each side
  has its own totals. The user asked for lines, not boxes or shapes.
- `scenes/suggested.json` is a ready setup made from the user's own sketch. On the second
  road clip it gives 53 vehicles, 4 people on the left side and none on the right. The
  tracker saw nobody walking on the right in that clip. Not checked by hand.
- The road line in the user's sketch was far from the camera and found only 33 vehicles.
- [ ] The user draws both footpath lines and counts pedestrians by hand

## Phase 2: count crossings. Built 2026-12-24, hand count pending

### Done and run on the development laptop

- 36 automated tests passed, 21 of them for Phase 2: both directions, jitter,
  crossing outside the line, two objects at once, return trips, repeated frames,
  missing video, duplicates, riders, CSV totals, setup steps and view warnings.
- Second road clip (1920x1080, 30 FPS, 293.7 s, no gaps, steady camera): the full
  program counted 54 vehicles, 35 rightward and 19 leftward, using a temporary test
  line at 31% of the picture width. One was a double count, so the figure is now 53.
- After the fix, upright lines at 400, 500 and 600 pixels across give 52, 53 and 53, and
  900 gives 48. Best place: about 26% to 31% across.
- One vehicle was tracked as two at the line and counted twice. Fixed on 2026-12-25: the
  second count is taken back once the two boxes prove to be the same vehicle.
- Speed: 34.9 FPS average on the full clip.

The user looked at the results on 2026-12-24 and called them almost correct. No hand
count figures were given, so the exact error is still unknown.

### Still to check

- [x] Drawing a line by hand with `--setup` works (user, 2026-12-24)
- [ ] Redraw that line. It counts 48, not 53, because its far end stops short of the
  far lane. Use an upright line from about (0.26, 0.19) to (0.26, 0.70) of the picture
- [ ] Hand count of vehicles in each direction, noting missed and duplicate vehicles
- [ ] Hand count of pedestrians, once a walking area is drawn
- [ ] At least 200 vehicles per direction over several clips
- [ ] Dusk, night and rain clips from the same camera position

## Phase 1: detect traffic in a video. Built 2026-12-24

### Done and run on the development laptop (GTX 1650, 4 GB)

- `setup.bat` installed PyTorch 2.14.1 with CUDA 12.6, and the GPU was detected.
- 15 automated tests passed: missing and invalid files, every frame processed
  once, Q to quit (simulated key press), GPU and CPU selection, drawing, and the
  real YOLO11s model keeping one ID on a moving bus.
- Speed on a synthetic 1080p clip: about 57 FPS with either model on the GPU, and
  25 FPS with YOLO11n on the CPU. A busy road may be slower.

The test clips pan across a still photo. They prove that the software works, not
that it is accurate on a real road.

### First road clip, 2026-12-24 (YOLO11s, all 8,616 frames, measured without viewing footage)

- 55 moving vehicle tracks. 2 appeared to change ID while moving, and 40 kept
  one ID across most of the view. These are tracks, not verified counts.
- 26 moving person tracks, 4 with a likely ID change. Some are riders.
- The class label was unstable on 23 of the 55 vehicle tracks. Phase 2 needs a
  stable label per track, and total vehicles stays the main figure.
- About 39 FPS on the GTX 1650 with other programs open.
- Clip problems: portrait 480x860, no video between 0.0 and 14.7 s, and the camera
  view shifts during the first 2 minutes and again at about 287 s.
- Steadiest section for a counting line: about 130 to 285 s.
- Phase 2 must use real frame timestamps and report jumps as missing coverage.

### Still to check

- [ ] Watch the road clip and confirm that boxes match real vehicles and none are missed
- [x] A second daylight clip: fixed camera, landscape, 1080p
- [ ] Dusk, night and rain clips
- [x] How autorickshaws are labelled: as "truck", confirmed by the user on 2026-12-24.
  That group is now shown as `auto/truck`.
- [ ] Pressing Q by hand in the real window
- [ ] Setup on the Kerala laptop (RTX 3050)

## Decisions

- Survey camera: fixed RTSP camera, not the phone.
- Storage in Phase 4: SQLite, without Docker.
- Main figure: total vehicles, because the model has no autorickshaw class.
- Accuracy target: within 10% of a hand count of at least 200 vehicles per direction.

## Next

1. Redraw the line and finish the hand counts.
2. Try the home CCTV with `start.bat`.
3. Dusk and night clips, before buying a camera.
4. Install Tailscale on the laptop and iPhone, then do the Phase 5 checks above.
5. Set up the Healthchecks.io account, then do the Phase 6 checks above on the Kerala laptop.
6. Print `field-checklist.html` and follow it at the road.

All seven phases of the guide are built. The phone camera is optional and not started.

The code goes to GitHub since 2026-12-25, at the user's request. Footage, results, counting lines and `.env` never do.
