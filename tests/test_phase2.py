"""Phase 2 checks: exact counting rules, results, setup steps and view warnings."""

import csv

import cv2
import numpy as np
import pytest

import main
from trafficlens.counting import TrafficCounter
from trafficlens.display import draw, draw_line
from trafficlens.editor import SceneEditor
from trafficlens.results import Totals
from trafficlens.scene import Line, Scene, WalkLine, load_scene, match_direction, runs_along_path, save_scene
from trafficlens.tracking import Track
from trafficlens.view_check import ViewChecker, describe_view

W, H = 1000, 1000  # dead zone is about 11 pixels, return distance about 34


def scene(**extra):
    # Vertical road line at x = 500 from y = 200 to y = 800.
    # Seen from its start, side 1 is to the left, so arrow 1 points left.
    return Scene(Line((0.5, 0.2), (0.5, 0.8), ("left", "right")), W / H, **extra)


def walk_scene():
    return scene(
        walk_lines=[WalkLine("Far", Line((0.5, 0.0), (0.5, 0.18), ("left", "right"))),
                    WalkLine("Near", Line((0.5, 0.86), (0.5, 0.99), ("left", "right")))],
    )


def car(x, y=500, track_id=1, name="car", size=40, confidence=0.9):
    return Track(track_id, name, confidence, (x - size, y - size, x + size, y))


def run(counter, frames, start=0.0, step=0.1):
    """Feed one list of tracks per frame and collect the crossings."""
    found = []
    for i, tracks in enumerate(frames):
        found += counter.update(tracks, start + i * step)
    return found


def test_both_directions():
    right = run(TrafficCounter(scene(), W, H), [[car(x)] for x in range(300, 701, 50)])
    left = run(TrafficCounter(scene(), W, H), [[car(x)] for x in range(700, 299, -50)])
    assert [c.direction for c in right] == [1]
    assert [c.direction for c in left] == [0]


def test_crossing_time_is_when_the_line_was_reached():
    found = run(TrafficCounter(scene(), W, H), [[car(400)], [car(450)], [car(550)], [car(600)]], step=1.0)
    assert found[0].time == pytest.approx(1.5)


def test_jitter_never_counts():
    frames = [[car(500 + dx)] for dx in (-60, -8, 7, -9, 9, -5, 8, -10, 10, -60)]
    assert run(TrafficCounter(scene(), W, H), frames) == []


def test_jitter_after_crossing_does_not_count_again():
    frames = [[car(500 + dx)] for dx in (-60, 15, -15, 15, -20, 15, 60, 200)]
    assert len(run(TrafficCounter(scene(), W, H), frames)) == 1


def test_repeated_frames_are_ignored():
    counter = TrafficCounter(scene(), W, H)
    found = []
    for x in (400, 450, 550, 600):
        for _ in range(3):
            found += counter.update([car(x)], x / 100)
    assert len(found) == 1


def test_crossing_outside_the_segment():
    for y in (100, 900):
        assert run(TrafficCounter(scene(), W, H), [[car(x, y)] for x in range(300, 701, 50)]) == []


def test_two_objects_at_the_same_time():
    frames = [[car(x, 400, 1), car(1000 - x, 600, 2, "bus")] for x in range(300, 701, 50)]
    found = run(TrafficCounter(scene(), W, H), frames)
    assert sorted((c.track_id, c.class_name, c.direction) for c in found) == [(1, "car", 1), (2, "bus", 0)]


def test_return_trip_counts_once_each_way():
    path = [*range(300, 701, 50), *range(650, 299, -50)]
    found = run(TrafficCounter(scene(), W, H), [[car(x)] for x in path])
    assert [c.direction for c in found] == [1, 0]


def test_label_uses_the_strongest_evidence():
    names = ["truck", "car", "car", "truck", "car", "car", "car", "car", "car"]
    frames = [[car(300 + 50 * i, name=n)] for i, n in enumerate(names)]
    assert [c.class_name for c in run(TrafficCounter(scene(), W, H), frames)] == ["car"]


def test_one_vehicle_tracked_twice_counts_once():
    frames = [[car(x, 500, 1, "car"), car(x + 3, 501, 2, "truck")] for x in range(300, 701, 40)]
    assert len(run(TrafficCounter(scene(), W, H), frames)) == 1


def test_a_double_count_found_later_is_taken_back():
    # Two boxes cross together while far enough apart to look like two vehicles, then merge.
    frames = [[car(x, 500, 1), car(x + max(0, 30 - i * 4), 500, 2)] for i, x in enumerate(range(440, 701, 20))]
    run_of = main.Counting(scene(), W, H)
    run_of.next_check = 99
    seen = 0
    for i, tracks in enumerate(frames):
        seen = max(seen, run_of.totals.total("vehicle"))
        run_of.update(None, tracks, i * 0.1)
    assert seen == 2 and run_of.totals.total("vehicle") == 1
    assert sum(row["total_vehicles"] for row in run_of.totals.rows("vehicle")) == 1


def test_vehicles_close_together_both_count():
    frames = [[car(x, 500, 1), car(x - 60, 500, 2)] for x in range(300, 801, 40)]
    assert len(run(TrafficCounter(scene(), W, H), frames)) == 2


def test_missing_video_cannot_create_a_crossing():
    counter = TrafficCounter(scene(), W, H)
    assert run(counter, [[car(300)], [car(350)]]) == []
    assert run(counter, [[car(650)], [car(700)]], start=20.0) == []


def test_pedestrians_and_riders():
    walk = [[car(x, 950, 1, "person")] for x in range(300, 701, 40)]
    found = run(TrafficCounter(walk_scene(), W, H), walk)
    assert [(c.kind, c.place, c.direction) for c in found] == [("pedestrian", 1, 1)]

    # Someone walking on the road itself is on neither footpath.
    walk = [[car(x, 500, 1, "person")] for x in range(300, 701, 40)]
    assert run(TrafficCounter(walk_scene(), W, H), walk) == []

    # On the road, a rider is a person above a motorcycle: one vehicle, no pedestrian.
    ride = [[car(x, 500, 1, "motorcycle"), car(x, 480, 2, "person")] for x in range(300, 701, 40)]
    assert [(c.kind, c.class_name) for c in run(TrafficCounter(walk_scene(), W, H), ride)] == [("vehicle", "motorcycle")]

    # Even on a footpath, a rider is not a pedestrian.
    ride = [[car(x, 960, 1, "motorcycle"), car(x, 945, 2, "person")] for x in range(300, 701, 40)]
    assert run(TrafficCounter(walk_scene(), W, H), ride) == []


def test_both_sides_of_the_road_are_kept_apart():
    counting = main.Counting(walk_scene(), W, H)
    counting.next_check = 99
    for i, x in enumerate(range(300, 701, 40)):  # far side goes right, near side goes left
        counting.update(None, [car(x, 100, 1, "person"), car(1000 - x, 950, 2, "person")], i * 0.1)
    rows = counting.totals.rows("pedestrian")
    assert [(r["footpath"], r["direction"], r["total_pedestrians"]) for r in rows] == [
        ("Far", "left", 0), ("Far", "right", 1), ("Near", "left", 1), ("Near", "right", 0)]
    assert counting.totals.total("vehicle") == 0
    assert "Pedestrians, Far: 1 (left 0, right 1)" in counting.summary()


def test_footpath_directions_match_the_road_whichever_end_is_clicked_first():
    road = scene().vehicle_line
    for start, end in (((0.4, 0.05), (0.45, 0.15)), ((0.45, 0.15), (0.4, 0.05))):
        line = match_direction(start, end, road, 1.0)
        assert (line.start, line.end) == ((0.4, 0.05), (0.45, 0.15)) and line.directions == road.directions


def test_setups_saved_before_this_change_still_work(tmp_path):
    import json

    old = {"version": 1, "vehicle_line": {"start": [0.5, 0.2], "end": [0.5, 0.8], "directions": ["a", "b"]},
           "aspect": 1.0, "walk_area": [], "walk_line": None, "view": None}
    (tmp_path / "s.json").write_text(json.dumps(old))
    assert load_scene(tmp_path / "s.json").walk_lines == []


def test_minutes_totals_and_missing_video(tmp_path):
    counter, totals = TrafficCounter(scene(), W, H), Totals(scene())

    def feed(frames, start):
        for i, tracks in enumerate(frames):
            totals.see_frame(start + i * 0.5)
            for crossing in counter.update(tracks, start + i * 0.5):
                totals.add(crossing)

    feed([[car(x, track_id=1)] for x in range(300, 701, 50)], 0)
    feed([[car(x, track_id=2, name="bus")] for x in range(700, 299, -50)], 125)
    [path] = totals.export(tmp_path, "clip")
    rows = list(csv.DictReader(path.open(encoding="utf-8-sig")))
    assert [(r["video_minute"], r["direction"], r["total_vehicles"], r["bus_approx"]) for r in rows] == [
        ("00:00", "left", "0", "0"), ("00:00", "right", "1", "0"),
        ("00:01", "left", "", ""), ("00:01", "right", "", ""),
        ("00:02", "left", "1", "1"), ("00:02", "right", "0", "0"),
    ]
    assert [r["seconds_covered"] for r in rows[::2]] == ["4.0", "0", "4.0"]
    assert totals.missing == [(4.0, 125)]
    assert not {"track_id", "id"} & set(rows[0])
    assert "auto_or_truck_approx" in rows[0] and "truck_approx" not in rows[0]


def test_csv_open_in_excel_is_not_lost(tmp_path):
    totals = Totals(scene())
    totals.see_frame(0.0)
    [usual] = totals.export(tmp_path, "clip")
    with usual.open():  # an open file cannot be replaced on Windows, just like in Excel
        assert totals.export(tmp_path, "clip", final=False) == []  # tried again a minute later
        [path] = totals.export(tmp_path, "clip")
    assert path != usual and path.exists()
    assert not list(tmp_path.glob("*.part"))


def test_ctrl_c_keeps_the_results(tmp_path, monkeypatch, capsys):
    clip = tmp_path / "clip.mp4"
    writer = cv2.VideoWriter(str(clip), cv2.VideoWriter_fourcc(*"mp4v"), 10, (640, 640))
    for _ in range(40):
        writer.write(np.zeros((640, 640, 3), np.uint8))
    writer.release()
    save_scene(scene(), tmp_path / "s.json")

    class Interrupted:
        def __init__(self, *_):
            self.x = 200

        def update(self, _):
            self.x += 12
            if self.x > 440:
                raise KeyboardInterrupt
            return [car(self.x, 320, size=20)]

    monkeypatch.setattr(main, "RoadTracker", Interrupted)
    assert main.main(["--video", str(clip), "--scene", str(tmp_path / "s.json"),
                      "--output", str(tmp_path), "--device", "cpu", "--no-window"]) == 0
    assert "right: 1 vehicles" in capsys.readouterr().out
    assert (tmp_path / "clip_vehicles.csv").exists()


def test_scene_is_saved_relative_to_frame_size(tmp_path):
    save_scene(walk_scene(), tmp_path / "s.json")
    loaded = load_scene(tmp_path / "s.json")
    assert loaded == walk_scene()
    for width, height in ((1000, 1000), (500, 500)):
        k = width / 1000
        frames = [[car(int(x * k), int(500 * k), size=20)] for x in range(300, 701, 50)]
        assert len(run(TrafficCounter(loaded, width, height), frames)) == 1
    (tmp_path / "s.json").write_text("{broken")
    with pytest.raises(ValueError, match="--setup"):
        load_scene(tmp_path / "s.json")


def type_text(editor, text):
    for letter in text:
        editor.key(ord(letter))
    editor.key(13)


def test_setup_steps():
    editor, frame = SceneEditor(), np.zeros((720, 1280, 3), np.uint8)
    editor.click(0.5, 0.2)
    editor.click(0.501, 0.2)
    assert editor.step == "road_line" and "too short" in editor.message
    editor.click(0.5, 0.2)
    editor.click(0.5, 0.8)
    type_text(editor, "To town")
    type_text(editor, "to town")
    assert editor.step == "road_name_2" and "different" in editor.message
    editor.text = ""
    type_text(editor, "From town")
    assert editor.step == "side_line"
    editor.key(13)  # no junction here
    # Two clicks on the left, then two on the right. No names to type.
    assert editor.step == "left_line"
    editor.click(0.5, 0.15)
    editor.click(0.5, 0.0)  # either end first
    assert editor.step == "right_line" and editor.draw(frame).shape == frame.shape
    editor.click(0.5, 0.85)
    editor.key(8)  # undo that click
    editor.click(0.55, 0.85)
    editor.click(0.6, 1.0)
    assert editor.step == "review" and editor.message == ""
    editor.key(13)
    assert editor.done
    made = editor.scene(frame)
    assert made.vehicle_line.directions == ("To town", "From town") and made.side_line is None
    assert [w.name for w in made.walk_lines] == ["Left side", "Right side"]
    for walk in made.walk_lines:
        assert walk.line.directions == ("To town", "From town") and walk.line.start[1] < walk.line.end[1]


def at_left_line():
    editor = SceneEditor()
    editor.click(0.5, 0.2)
    editor.click(0.5, 0.8)
    type_text(editor, "a")
    type_text(editor, "b")
    editor.key(13)
    return editor


def test_side_road_steps():
    editor, frame = SceneEditor(), np.zeros((720, 1280, 3), np.uint8)

    def main_road():
        editor.click(0.2, 0.2)
        editor.click(0.2, 0.8)
        type_text(editor, "a")
        type_text(editor, "b")

    main_road()
    editor.key(8)  # back to the main road
    assert editor.step == "road_line" and editor.road_line is None
    main_road()
    editor.click(0.8, 0.1)
    editor.click(0.8, 0.3)
    assert editor.step == "side_name_1"
    editor.key(8)
    assert editor.step == "side_line" and editor.side_line is None and editor.road_line
    editor.click(0.8, 0.1)
    editor.click(0.8, 0.3)
    type_text(editor, "In")
    type_text(editor, "in")
    assert editor.step == "side_name_2" and "different" in editor.message
    editor.text = ""
    type_text(editor, "Out")
    assert editor.step == "left_line" and editor.draw(frame).shape == frame.shape
    for _ in range(3):
        editor.key(13)
    made = editor.scene(frame)
    assert editor.done and made.road_lines == [
        Line((0.2, 0.2), (0.2, 0.8), ("a", "b")), Line((0.8, 0.1), (0.8, 0.3), ("In", "Out"))]


def junction(frames):
    """Main road at x = 500, side road at x = 800. Returns the finished run."""
    counting = main.Counting(scene(side_line=Line((0.8, 0.2), (0.8, 0.8), ("in", "out"))), W, H)
    counting.next_check = 99
    for i, tracks in enumerate(frames):
        counting.update(None, tracks, i * 0.1)
    return counting


def test_side_road_and_main_road_count_each_vehicle_once(tmp_path):
    # 1 crosses both lines, 2 only the main road, 3 only the side road.
    steps = range(0, 601, 40)
    counting = junction([[car(350 + s, 300, 1), car(650 - s // 2, 500, 2, "bus"), car(950 - s // 2, 700, 3)]
                         for s in steps])
    totals = counting.totals
    assert [totals.total("vehicle", place=p) for p in (0, 1)] == [2, 2]
    assert totals.total("vehicle") == 3
    text = counting.summary()
    assert "Main road: 2 vehicles (left 1, right 1)" in text and "Side road: 2 vehicles (in 1, out 1)" in text
    assert any(t.startswith("All vehicles, each counted once: 3 (approx: car 2,") for t in text)
    rows = totals.rows("vehicle")
    assert [(r["road"], r["direction"], r["total_vehicles"], r["not_counted_before"]) for r in rows] == [
        ("Main road", "left", 1, 1), ("Main road", "right", 1, 1),
        ("Side road", "in", 1, 1), ("Side road", "out", 1, 0)]
    save_scene(counting.scene, tmp_path / "s.json")
    assert load_scene(tmp_path / "s.json") == counting.scene
    blank = np.zeros((H, W, 3), np.uint8)
    counting.draw_lines(blank, 0)
    assert blank[500, 500].any() and blank[500, 800].any()


def test_there_and_back_through_both_lines_is_two_trips():
    path = [*range(350, 951, 40), *range(910, 349, -40)]
    totals = junction([[car(x)] for x in path]).totals
    assert [totals.total("vehicle", place=p) for p in (0, 1)] == [2, 2]
    assert totals.total("vehicle") == 2


def test_one_vehicle_tracked_twice_is_one_trip_on_both_roads():
    totals = junction([[car(x, 500, 1), car(x + 3, 501, 2, "truck")] for x in range(350, 951, 40)]).totals
    assert [totals.total("vehicle", place=p) for p in (0, 1)] == [1, 1]
    assert totals.total("vehicle") == 1


def test_either_side_can_be_skipped():
    for skip_left in (True, False):
        editor = at_left_line()
        if skip_left:
            editor.key(13)
        editor.click(0.4, 0.85)
        editor.click(0.4, 1.0)
        if not skip_left:
            editor.key(13)
        assert editor.step == "review"
        assert [w.name for w in editor.walk_lines] == ["Right side" if skip_left else "Left side"]


def test_a_line_along_the_path_gives_a_tip_and_can_be_redrawn():
    editor = at_left_line()
    editor.click(0.1, 0.15)
    editor.click(0.6, 0.1)
    assert editor.step == "right_line" and "along the path" in editor.message
    editor.key(8)
    assert editor.step == "left_line" and editor.walk_lines == []
    road = Line((0.5, 0.2), (0.5, 0.8), ("a", "b"))
    assert not runs_along_path(Line((0.4, 0.1), (0.45, 0.2), ("a", "b")), road, 16 / 9)


def test_a_far_away_road_line_gives_a_tip_and_can_be_redrawn():
    editor = SceneEditor()
    editor.click(0.59, 0.09)
    editor.click(0.81, 0.14)
    assert editor.step == "road_name_1" and "TOO FAR AWAY" in editor.message
    far = main.Counting(Scene(editor.road_line, 1.0), W, H)
    assert any("TOO FAR AWAY" in text for text in far.summary())
    assert not any("TOO FAR AWAY" in text for text in main.Counting(scene(), W, H).summary())
    editor.key(8)
    assert editor.step == "road_line" and editor.road_line is None


def test_arrow_1_points_the_way_direction_1_counts():
    blank = np.zeros((H, W, 3), np.uint8)
    line = scene().vehicle_line
    draw_line(blank, Line(line.start, line.end, ("1", "2")))
    # Direction index 0 is leftward here, and arrow 1 is drawn at 40% of the line.
    assert blank[430:450, 440:480].any() and not blank[430:450, 520:560].any()


def street():
    from ultralytics.utils import ASSETS

    photo = cv2.imread(str(ASSETS / "bus.jpg"))
    return np.hstack([photo, photo[:, ::-1], photo])


def test_view_warning():
    wide = street()
    crop = lambda x: wide[:1080, x:x + 1920].copy()
    saved = scene(view=describe_view(crop(100)))
    saved.aspect = 1920 / 1080
    checker = ViewChecker(saved)
    assert [checker.check(crop(x)) for x in (100, 105, 100)] == ["ok"] * 3
    assert [checker.check(crop(x)) for x in (180, 180)] == ["ok", "moved"]  # needs two in a row
    assert checker.check(crop(100)) == "ok"
    dark = np.zeros((1080, 1920, 3), np.uint8)
    assert [checker.check(dark) for _ in range(2)] == ["ok", "unclear"]


def test_whole_program_with_uneven_video(tmp_path, monkeypatch, capsys):
    """The real command, with a scripted tracker in place of the model."""
    clip = tmp_path / "clip.mp4"
    writer = cv2.VideoWriter(str(clip), cv2.VideoWriter_fourcc(*"mp4v"), 10, (640, 640))
    for _ in range(20):
        writer.write(np.zeros((640, 640, 3), np.uint8))
    writer.release()
    save_scene(scene(), tmp_path / "s.json")

    class Scripted:
        def __init__(self, *_):
            self.x = 200

        def update(self, _):
            self.x += 12
            return [car(self.x, 320, size=20)]

    monkeypatch.setattr(main, "RoadTracker", Scripted)
    code = main.main(["--video", str(clip), "--scene", str(tmp_path / "s.json"),
                      "--output", str(tmp_path), "--device", "cpu", "--no-window"])
    assert code == 0
    assert "right: 1 vehicles" in capsys.readouterr().out
    assert (tmp_path / "clip_vehicles.csv").exists()


def test_overlay_draws_everything():
    frame = np.zeros((1080, 1920, 3), np.uint8)
    draw(frame, [car(500)], 30, "cuda:0", {1}, ["a: 1 vehicles"], "WARNING")
    assert frame[1000:].any() and frame[:120].any()
