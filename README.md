# TrafficLens AI

Counts road traffic from video on your own Windows computer. Road footage never
leaves the machine.

**Current stage: Phase 7, ready for the field survey.** The app reads a local video or a live RTSP camera, tracks
people, bicycles, motorcycles, cars, buses and trucks, and counts them when they
cross a line you draw. Results appear on a dashboard in your web browser, and as CSV and
PDF files. You can also look at the dashboard from your phone, through a private connection.

Going to the road? Print [field-checklist.html](field-checklist.html). It is one page: open it in a
browser and press Ctrl+P.

## Set up

You need Windows and [Python 3.11](https://www.python.org/downloads/). For good
speed you also need an NVIDIA graphics card with a current driver.

In PowerShell, from this folder:

```powershell
.\setup.bat
```

This creates a private Python environment in `.venv` and installs everything
there. With an NVIDIA card the download is about 2.5 GB. You can run it again
safely if it is interrupted.

## Draw the counting line (once per camera position)

Put your clip at `inputs\road.mp4`, then:

```powershell
.\run.bat --video "inputs\road.mp4" --setup
```

Instructions appear at the top of the paused picture:

1. **Main road:** click one edge of the road, then the opposite edge. Choose a place close to
   the camera, where vehicles look big, away from junctions and the sides of the picture.
   Press **N** first if you want a later frame.
2. Type a name for the direction of arrow 1, press Enter, then do the same for arrow 2.
   Backspace on an empty name lets you draw the road line again.
3. **Side road:** if there is a junction, click both edges of the side road, near its opening,
   then name its two directions. Press Enter to skip it if there is no side road.
4. **Left side pedestrians:** click 2 points, one at the road edge and one at the outer
   edge of the path. People must walk *over* the line, so do not draw it along the path.
5. **Right side pedestrians:** click 2 points in the same way.
6. Press Enter to save.

Press Enter to skip a line, Backspace to go back, or R at the end to start again. Draw the lines a
little long, away from the road, because parked vehicles can hide feet.

The setup is saved in `scenes\road.json`, as fractions of the picture size. It has no
picture in it. Draw it again whenever the camera moves.

## Count

```powershell
.\run.bat --video "inputs\road.mp4"
```

`run.bat` is short for `.\.venv\Scripts\python.exe main.py`. Press **Space** to
pause and **Q** to stop. Totals up to that moment are still saved.

| Option | Use |
|---|---|
| `--detail normal` | Faster, but motorcycles riding close together can be counted as one |
| `--model yolo11n` | Faster and less accurate, for slower computers |
| `--device cpu` | Ignore the graphics card |
| `--no-window` | Process without showing the video |
| `--scene "scenes\other.json"` | Use a separate setup for another camera position |

The first run with each model downloads its weights (about 19 MB for `yolo11s`,
5 MB for `yolo11n`) from the official Ultralytics GitHub releases into `models`.
After that the app works offline.

## What you will see

- A box around each road user, with its class and a temporary ID such as `car #12`.
  The box turns thick and says `COUNTED` once it has crossed the line.
- Running totals at the top left. The line flashes white at each count.
- A red warning if the camera view has moved or cannot be confirmed.
- Processing speed at the top left. It covers detection and tracking only. A clip
  plays slower than real life if this is below the clip's own frame rate.
- At the start, whether the GPU or CPU is in use, and why.

## Results

Files are saved in `outputs`, and running the same clip again replaces them:

- `road_vehicles.csv`: one row per minute and direction
  (and road, if you drew a side road)
- `road_pedestrians.csv`: the same for people, with one row for each footpath you drew

With a side road, a vehicle that crosses both road lines appears in both rows. Do not add up
`total_vehicles` across the two roads. Add up `not_counted_before` instead, which has each
vehicle once and matches "All vehicles" on the screen.

Use `total_vehicles` as the main figure for one road. Columns ending in `_approx` are less
reliable. `seconds_covered` shows how much of that minute was really in the video.
Below 60, the count is only part of the minute. Be careful with minutes where
`frames_per_second` is under 15. The files contain no IDs or pictures.

## Check the counts by hand

1. Run the clip and count vehicles in **one direction** as they cross the line.
   Pause with Space whenever you need to.
2. Note vehicles that cross without `COUNTED` (missed) and any counted twice
   (duplicates). Track these separately, because they can cancel out.
3. Compare with the CSV: error = difference / your count. For example, if you
   counted 200 and the app counted 184, the error is 8%.
4. Repeat for the other direction and for pedestrians.

Aim for at least 200 vehicles per direction, using several clips, and keep
daylight, dusk and night results separate.

## Known limits

- A vehicle that is hidden, or loses its ID, exactly at the line can be missed.
- A side road far from the camera is counted less exactly, above all groups of motorcycles.
- If a vehicle loses its ID between the two road lines, it counts twice in the overall total.
- If a motorcycle is not detected but its rider is, it is not counted.
- Pedestrian counts are less reliable than vehicle counts. People hidden behind parked
  vehicles can be missed, or counted again under a new ID.
- People walking on the road itself, between the footpath lines, are not counted.

- IDs are temporary. One vehicle can get a new ID after being hidden, so the
  highest ID is not a count.
- The model has no autorickshaw class and usually sees autos as trucks, so the two
  share one group, `auto/truck`. Some autos may still appear as cars.
- A motorcycle rider is usually detected as a person as well as a motorcycle.

## The dashboard

```powershell
.\start.bat
```

This opens http://127.0.0.1:8000 in your browser. Other devices cannot open it unless you
set that up, see "Watch from another device". Keep the
PowerShell window open while you use it, and press **Ctrl+C** there to close TrafficLens.

- **Start counting:** type a name, choose *Field survey* or *Camera test*, and press the
  button. The camera must be set up first, see below. A window with the live picture opens
  too. Pressing **Q** in it stops the count, like **Stop counting** on the page.
- **Results:** choose a count, one day or the whole period, and which road or footpath the
  charts show. Clips counted with `run.bat` are listed under *Video file tests*, apart from
  the field surveys.
- **Continue:** carries on with an earlier count. The time between is shown as missing.
- **Missing time:** every period without video, and why. It is never counted as zero. Paler
  columns have some video missing, and grey ones have none.
- **Save results:** a PDF report, and CSV files with one row per minute.

If you close TrafficLens, or the computer restarts, while a survey is running, run
`.\start.bat` again and the survey carries on by itself. At most about 2 seconds of counts
are lost in a crash, and nothing is counted twice. All times are India time, on any computer.

### Back up your results

All results are in `data\trafficlens.db`: totals per minute, with no pictures, IDs, camera
address or password. Press **Back up everything** on the page, or run:

```powershell
.\run.bat --backup
```

The checked copy goes into `backups`. Copy it to a USB drive as well.

### Bring back a backup

1. Close TrafficLens with **Ctrl+C** in its window. In unattended mode, run
   `.\unattended.bat off` instead.
2. Run this with the name of your backup file:

   ```powershell
   .\run.bat --restore "backups\FILE.db"
   ```

3. Open `.\start.bat`, choose the survey and press **Continue**. Then pair your phones again.

The backup is checked first, and the results you had before are kept in `backups` too. This also
moves results to another laptop: copy the backup file there and restore it. The camera settings
(`.env`) and the counting lines (`scenes`) are not in the backup.

## The survey report

For the real survey, choose two typical weeks and count day and night. On the dashboard, choose the
survey and press **Survey report**. **Survey report PDF** at the bottom saves it.

- **Monitoring time** shows how much was really watched. A *valid hour* is a full clock hour with at
  least 95% of its video and 15 frames per second. All averages use only valid hours.
- **Weekdays and weekends** are compared over the same hours of the day, with each direction and
  pedestrians apart. **Busiest hours** shows the peaks.
- **Each day:** Kerala public holidays are marked already, until the end of 2027. Mark a hartal,
  temple festival, election or road works yourself. Marked days stay out of the averages. The dates
  come from the state government's 2027 list. Moon-based dates, such as Eid, can still change.

### Check the counts with a clip

This saves video, so it happens only when you ask:

1. While counting, press **Record a 10-minute check clip**. Counting carries on.
2. On the laptop, open the clip in `recordings`. Count what crosses each line, one direction at a time.
3. Press **Type hand counts**, choose daylight, dusk, night or rain, and type your numbers. The app
   shows its own count only after you save, so it cannot influence you.

Several clips add up. Below 200 counted by hand for a direction, the report says *Too few to judge*.
A vehicle type is *not verified* until you have counted 30 of them and the app is within 10%.
Lights and weather without a check are listed as unknown. Clips are deleted after 7 days, but the
numbers stay. Each report shows only the checks made during its own survey.

### The planned screen

Under **The planned screen**, fill in the direction that faces the screen and the hours it is on. The
report then shows how many vehicles pass in that direction in those hours. If you also give a
measured distance and a speed, and how you found each, it shows the time one vehicle is in range. For
example, 60 metres at 40 km/h is 5.4 seconds. Without them it says *Unavailable*.

This is passing traffic. It is never a number of people who saw an advertisement.

## Watch from another device

You can see the dashboard on a phone in another country. It uses
[Tailscale](https://tailscale.com/download), a private and encrypted network between your own
devices. Nothing is opened to the internet, and the router needs no changes.

### On the Windows laptop, once

1. Install Tailscale from https://tailscale.com/download and sign in.
2. Optional: give the laptop a plain name in Tailscale first, such as `laptop1`. The name goes
   into a public list of web certificates, so do not use a person or place.
3. In PowerShell, run this. If it shows a link, open it, allow HTTPS, and run it again:

   ```powershell
   tailscale serve --bg 8000
   ```

4. Run `.\start.bat`. Near the bottom of the page, **Watch from another device** now shows the
   private address, such as `https://laptop1.tail1234.ts.net`.

This stays on after a restart. The laptop must be awake, online and running TrafficLens. To
turn it off, run `tailscale serve reset`. **Never run `tailscale funnel`**, which is for public
websites. TrafficLens refuses such visitors anyway.

### On the iPhone

1. Install **Tailscale** from the App Store, sign in, allow the VPN setting and turn it on.
   The phone and the laptop must be in the same Tailscale network. Use the same account on
   both, or invite the second person under **Users** on the Tailscale website.
2. Ask the person at the laptop to type a device name and press **Make a code**.
3. Open the private address in Safari, type the code and press **Pair**. A code works once,
   for 10 minutes. The pairing lasts 60 days.
4. Save the page as a bookmark. (*Add to Home Screen* may ask for a new code, because iPhones
   keep it separate from Safari.)

The steps are the same on Android and other computers.

### Who can do what

| | Look at results | Live picture | Start and stop, back up | Add or remove devices |
|---|---|---|---|---|
| The laptop itself | yes | yes | yes | yes |
| Phone, "Only look at results" | yes | only if ticked | no | no |
| Phone, "Look, start and stop" | yes | only if ticked | yes | no |

- **Live picture** is off for new devices unless you tick it. It is small, about 5 pictures per
  second, and starts only when someone presses the button. It stops after 60 seconds, or when
  the page is closed. It is never recorded, and the dashboard shows who is watching.
- If a phone is lost, press **Remove** beside it on the laptop. It is locked out at once. Remove
  it from Tailscale too.
- If the connection drops, the phone says so, shows the time of the last update, and fades the
  old figures.

## Run it for days without anyone there

First make sure a normal count with the camera works. Then, on the laptop that stays at the
road:

```powershell
.\unattended.bat on
```

Press **Yes** when Windows asks for permission. From then on:

- TrafficLens starts about a minute after Windows does, before anyone signs in, and without a
  window. A survey that was running carries on. If none was running, open
  http://127.0.0.1:8000 and press **Start counting** once.
- The laptop does not go to sleep, and closing the lid does nothing. Leave the lid open
  anyway, because the laptop gets hot.
- If the counter or the dashboard crashes or freezes, it is started again. After 5 restarts
  within an hour it waits before the next try, so it never gives up completely.
- The **Laptop** section on the page shows the graphics card temperature, how long everything
  has been running, free disk space, and every restart. Running on battery, a hot graphics
  card and a nearly full disk appear as warnings at the top.
- Everything it prints goes into `logs\trafficlens.log`, which never grows beyond about 11 MB.
  It has no pictures, camera address or password.

| Command | What it does |
|---|---|
| `.\unattended.bat status` | Shows what is set. Changes nothing |
| `.\unattended.bat off` | Stops it, and brings back the exact sleep and lid settings from before |

Use `off` before you update TrafficLens or move its folder, then `on` again. A survey carries on
afterwards, and the time between is shown as missing.

### Get an email when counting stops

This is optional, and uses [Healthchecks.io](https://healthchecks.io), which has a free plan.
While pictures are being counted, the laptop sends it an empty signal once a minute. If the
signals stop, it emails you. So it also notices a power cut, lost internet, or a camera that is
off, which the laptop could not tell you itself. It never gets pictures, counts, the camera address
or passwords. Like any website, it can see the internet address of the laptop.

1. Sign up at https://healthchecks.io with the email address that should get the alerts.
2. Open the check that is there, or add one. Give it a plain name, such as `counter 1`, without a
   place. Set the schedule to **Period: 1 minute** and **Grace time: 10 minutes**.
3. Make sure your email address is switched on for this check, under its notification methods.
4. Copy its ping link. It looks like `https://hc-ping.com/` and then a long code. On the
   laptop, run `notepad .env` and add the link, then save. Keep the link private:

   ```
   ALERT_URL=https://hc-ping.com/your-long-code
   ```

5. Test it. An email should arrive within a few minutes. Look in the spam folder too:

   ```powershell
   .\run.bat --test-alert
   ```

6. Start counting. Within about 2 minutes an email says it is up again, and the **Laptop** section on
   the page shows when the last signal was sent.

After that, an email comes about 11 minutes after counting stops, and another when it is back.
Short interruptions send nothing. An email also comes if someone presses **Stop counting**. When
the survey is over, press **Pause** for the check on the website. It wakes up by itself at the next
count. For repeated reminders, look under Account Settings, Email Reports on the website.

### Before you leave the laptop alone

1. **Windows updates:** open Settings, Windows Update. Install everything and restart. Then use
   **Pause updates** and pick a date after the survey. Windows allows up to 35 days. If it
   restarts anyway, counting carries on by itself.
2. **Tailscale before sign-in:** Windows normally connects Tailscale only after someone signs in.
   Run `tailscale set --unattended=true` once. On the Tailscale website, under **Machines**, also
   choose **Disable key expiry** for this laptop, so it is not signed out during the survey.
3. **Power cuts:** put the router and the camera on a UPS. The laptop's battery does not keep
   them running. If the laptop's BIOS has an option to switch on when power returns, turn it on.
   Without it, someone must press the power button after a long power cut.
4. **Alerts:** switch the router off for 15 minutes. An email should come, and another after you
   switch it on again.
5. **Test it:** restart the laptop and do **not** sign in. Within about 3 minutes, the page on
   your phone should say *Counting* again. This checks Windows, the graphics card and Tailscale
   together.

## Use a live camera

The camera must support **RTSP** and be on the same home network as this computer.

1. Run `.\start.bat`. The first time, it creates a private settings file named `.env`.
2. Run `notepad .env` and fill in the camera address, user name and password. Keep the
   user name and password out of the address. Never share this file.
3. Draw the counting lines on the live picture: `.\start.bat --setup`
4. Run `.\start.bat` and press **Start counting** on the page.

To count without the dashboard, run `.\run.bat --live`. Press **Q** in the window, or
**Ctrl+C** in PowerShell, to stop. This is saved as a camera test.

### Find the camera address

Look in the camera's app or manual for "RTSP" or "ONVIF", and find its IP address in the
app or your router. Common patterns, which can differ by model:

| Brand | CAMERA_URL |
|---|---|
| Hikvision | `rtsp://IP-ADDRESS:554/Streaming/Channels/101` |
| Dahua, CP Plus, Imou | `rtsp://IP-ADDRESS:554/cam/realmonitor?channel=1&subtype=0` |
| Tapo | `rtsp://IP-ADDRESS:554/stream1` (create a "camera account" in the app first) |

On a recorder, the camera number is part of the address: `201` instead of `101` for
Hikvision camera 2, or `channel=2` for Dahua. Give the camera a fixed IP address in your
router, so the address does not change.

**Set the camera to 25 or 30 FPS.** On a real road clip, the app counted 11 vehicles at
30 FPS, 10 at 15 FPS and only 7 at 10 FPS. A red warning appears if counting is too slow.

### What it does

- It uses only the newest picture, so slow processing never builds up a delay.
- If the camera disappears, it reconnects by itself and records the gap.
- Results are saved every 2 seconds for the dashboard. `.\run.bat --live` also writes
  `outputs\live_DATE_TIME_vehicles.csv` every minute, and `..._gaps.csv` for lost video.
- Totals are blank, not zero, for a minute with no video at all.
- **No video is saved.**
- Counting stops while the computer sleeps, and that time is recorded as a gap. For long
  runs, see "Run it for days without anyone there".

### Record a short clip without the dashboard

During a survey, use the button on the page instead, see "Check the counts with a clip". The
command below is for a quick camera test:

```powershell
.\start.bat --record-minutes 10
```

Stop any count on the dashboard first, because only one program can count the camera.
Only this option and that button save video. It records up to 10 minutes into `recordings`, without
boxes and with the time in the corner, and saves the app's counts for exactly the same
period beside it. Count the clip by hand and compare. Clips are deleted after 7 days,
but only while TrafficLens is running or the next time it starts.

## Problems

| Message or symptom | What to do |
|---|---|
| `PyTorch is the CPU-only build` | Run `.\setup.bat` again |
| `PyTorch cannot use the NVIDIA GPU` | Update the NVIDIA driver and restart |
| `Video not found` | Check the path and that the file name is not `road.mp4.mp4` |
| `could not be read as a video` | Copy the clip again, or export it as H.264 MP4 |
| Playback is slow | Try `--model yolo11n` |
| `ROAD LINE IS TOO FAR AWAY` | Vehicles are tiny there and groups blur together. Run with `--setup` and draw the road line closer to the camera |
| `the camera view has moved` | Run with `--setup` and draw the line again |
| `the camera view cannot be confirmed` | Normal at night with a line drawn in daylight. Check the line by eye |
| `different shape` | The clip is not the shape the line was drawn on. Run with `--setup` |
| `cannot reach camera` | Is it on? Is this computer on the same network? Has its IP address changed? |
| `camera refused` | Check the user name, password and the end of `CAMERA_URL`. If they are right, wait 30 minutes, because the camera may have locked the account |
| `no picture` | The camera is connected but frozen. Restart it if this lasts |
| It works in VLC but not here | In VLC use Media, Open Network Stream with the same address. Check `.env` for typing mistakes |
| `TOO SLOW` | Compare the two rates on screen. If "incoming" is low, raise the camera's frame rate. If only "counting" is low, close other programs or try `--detail normal` |
| `Port 8000 is already in use` | TrafficLens is probably open already, perhaps without a window. Go to http://127.0.0.1:8000 |
| `A new part is missing` | Run `.\setup.bat` again. It keeps your results |
| `Close TrafficLens first` | It is open, perhaps without a window. Press Ctrl+C in its window, or run `.\unattended.bat off` |
| `already counting the camera` | Stop the other count first |
| Phone: `No connection to the laptop` | Turn Tailscale on, on the phone and the laptop. Is the laptop awake and online? |
| Phone: `TrafficLens is not running on it` | Run `.\start.bat` on the laptop |
| Phone: `code is wrong or too old` | Make a new code. Five wrong tries cancel a code |
| Phone: `only opens on this computer, or through your private Tailscale network` | Use the address shown on the laptop, starting with `https://`, and check that `tailscale funnel` is not used |
| `Trying again at ...` on the page | The counter failed and is started again by itself. The reason is in front of it, and more is in `logs\trafficlens.log` |
| `ALERT_URL in .env is not right`, or `does not know the link` | Copy the ping link from Healthchecks.io again |
| `The alert signal could not be sent` | The laptop has no internet, or something blocks `hc-ping.com` |
| `Permission was not given` | Run `.\unattended.bat on` again and press **Yes** |
| Phone cannot connect after a restart until someone signs in | Run `tailscale set --unattended=true` on the laptop. If it still happens, turn on automatic sign-in for Windows |
| `There is no live picture now` | It works only while a count started from the dashboard is running |
| Windows Firewall asks about Python | Allow private networks only. Never turn the firewall off, and never open the camera to the internet |
| A CSV has a time in its name | The usual file was open in Excel, so a new one was saved |

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest
```

## Change the dashboard page

Only needed by developers, with Node.js 22 or newer. The source is in `web`, and the
finished page goes into `trafficlens\static`, which must be kept with the app.

```powershell
cd web
npm ci
npm run build
```

## Licence note

Ultralytics YOLO is licensed under AGPL-3.0. Review its terms before offering
this system to clients.
