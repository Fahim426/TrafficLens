"""CSV and PDF downloads, made from the same figures as the dashboard."""

import csv
import io
import math
import time
from xml.sax.saxutils import escape

from .clock import stamp
from .summary import summarise

KIND_NAMES = {"survey": "Field survey", "test": "Camera test, not a field survey",
              "file": "Video file test, not a field survey"}


def to_csv(rows: list[dict]) -> str:
    if not rows:
        return ""
    text = io.StringIO()
    writer = csv.DictWriter(text, fieldnames=list(rows[0]), lineterminator="\r\n")
    writer.writeheader()
    writer.writerows({k: _plain(v) for k, v in row.items()} for row in rows)
    return "\ufeff" + text.getvalue()  # the mark makes Excel read names correctly


def _plain(value):
    """A name that starts like a formula must not run as one in Excel."""
    return "'" + value if isinstance(value, str) and value[:1] in "=+-@" else value


def number(value) -> str:
    return "no video" if value is None else f"{value:,}"


def duration(seconds: float) -> str:
    minutes = int(seconds // 60)
    if minutes < 1:
        return f"{seconds:.0f} s"
    return f"{minutes // 60} h {minutes % 60} min" if minutes >= 60 else f"{minutes} min"


class _Page:
    """The shared look of the PDF reports."""

    def __init__(self):
        from reportlab.lib import colors
        from reportlab.lib.styles import getSampleStyleSheet

        self.colors = colors
        self.styles = styles = getSampleStyleSheet()
        self.ink, self.soft, self.rule = (colors.HexColor(c) for c in ("#191919", "#666666", "#c2c2c2"))
        for style in ("Title", "Heading2", "BodyText"):
            styles[style].textColor = self.ink
        styles["Title"].alignment = 0

    def text(self, value, style="BodyText"):
        from reportlab.platypus import Paragraph

        # The built-in PDF fonts only have Western letters.
        safe = str(value).encode("cp1252", "replace").decode("cp1252")
        return Paragraph(escape(safe), self.styles[style])

    def table(self, head, rows, widths=None):
        from reportlab.platypus import Table, TableStyle

        cells = [[self.text(c) for c in row] for row in [head, *rows]]
        made = Table(cells, colWidths=widths, repeatRows=1, hAlign="LEFT")
        made.setStyle(TableStyle([
            ("LINEBELOW", (0, 0), (-1, 0), 1, self.ink), ("LINEBELOW", (0, 1), (-1, -1), 0.4, self.rule),
            ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 2),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
        return made

    def section(self, title, *parts):
        from reportlab.platypus import KeepTogether

        return KeepTogether([self.text(title, "Heading2"), *parts])

    def bars(self, data, names, fills):
        """Columns for each hour or minute. `data` is one list for each colour."""
        from reportlab.graphics.charts.barcharts import VerticalBarChart
        from reportlab.graphics.shapes import Drawing

        chart = VerticalBarChart()
        chart.x, chart.y, chart.width, chart.height = 30, 34, 440, 120
        chart.data = data
        chart.categoryAxis.categoryNames = names
        chart.categoryAxis.labels.angle = 90
        chart.categoryAxis.labels.boxAnchor = "e"
        chart.categoryAxis.labels.dy = -4
        chart.categoryAxis.labels.fontSize = chart.valueAxis.labels.fontSize = 7
        chart.categoryAxis.labels.fillColor = chart.valueAxis.labels.fillColor = self.soft
        chart.categoryAxis.strokeColor = self.rule
        chart.categoryAxis.visibleTicks = 0
        chart.valueAxis.valueMin = 0
        chart.valueAxis.strokeColor = None
        chart.valueAxis.visibleGrid = 1
        chart.valueAxis.gridStrokeColor = self.colors.HexColor("#e7e7e7")
        chart.valueAxis.labelTextFormat = lambda v: f"{int(v):,}" if v == int(v) else ""
        for i, fill in enumerate(fills):
            chart.bars[i].fillColor = self.colors.HexColor(fill)
            chart.bars[i].strokeColor = None
        drawing = Drawing(480, 160)
        drawing.add(chart)
        return drawing

    def build(self, story, name: str) -> bytes:
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.units import mm
        from reportlab.platypus import SimpleDocTemplate

        out = io.BytesIO()
        title = f"TrafficLens: {name}".encode("cp1252", "replace").decode("cp1252")
        SimpleDocTemplate(out, pagesize=A4, title=title, author="TrafficLens",
                          leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm).build(story)
        return out.getvalue()


def to_pdf(store, survey_id: int, day: str | None = None) -> bytes:
    from reportlab.lib.units import mm
    from reportlab.platypus import Spacer

    data = summarise(store, survey_id, day)
    survey, coverage = data["survey"], data["coverage"]
    page = _Page()
    text, table, section = page.text, page.table, page.section

    story = [text(survey["name"], "Title"), text(KIND_NAMES[survey["kind"]])]
    if day:
        story.append(text(f"Day: {day}, India time"))
    elif survey["from"]:
        story.append(text(f"From {survey['from']} to {survey['to']}, India time"))
    story.append(text(f"Report made {stamp(time.time())}, India time"))
    story.append(text("These are automatic counts of passing traffic. They are not advertisement views, and only a "
                      "hand count can show how accurate they are."))
    percent = coverage["percent"]
    story += [Spacer(1, 4 * mm), table(["Total vehicles", "Pedestrians", "Video covered"], [[
        number(data["vehicles"] if coverage["covered"] else None),
        "no footpath line" if all(line["kind"] == "vehicle" for line in data["lines"])
        else number(data["pedestrians"] if coverage["covered"] else None),
        "none" if percent is None else
        f"{percent}% ({duration(coverage['covered'])} of {duration(coverage['expected'])})"]])]
    if percent is not None and percent < 100:
        story.append(text("Traffic during missing video is unknown. It is not counted as zero, "
                          "so the real totals are likely to be higher."))
    if coverage["slow_minutes"]:
        story.append(text(f"In {coverage['slow_minutes']} minutes, fewer than 15 frames per second were counted, "
                          "so fast vehicles may have been missed."))
    if data["lines"]:
        story.append(section("Totals by line and direction", table(
            ["Line", "Direction", "Count"],
            [["Pedestrians, " + line["name"].lower() if line["kind"] == "pedestrian" else line["name"],
              way["name"], number(way["count"])] for line in data["lines"] for way in line["directions"]])))
        roads = [line for line in data["lines"] if line["kind"] == "vehicle"]
        if len(roads) > 1:
            story.append(text("A vehicle that crossed both roads is in both lines, but only once in total vehicles."))
        story.append(section("Vehicle types, approximate", table(
            ["Type", "Vehicles"], [[c["name"], number(c["overall"])] for c in data["classes"]]),
            text("Autorickshaws are usually in the auto/truck group. Total vehicles is the reliable figure.")))
    buckets = data["buckets"]
    if 1 < len(buckets) <= 48:
        drawing = page.bars([[b["vehicles"] or 0 for b in buckets]],
                            [b["label"] + ("*" if (b["percent"] or 0) < 99 else "") for b in buckets], ["#257de0"])
        unit = "minute of the video" if survey["kind"] == "file" else "hour, India time"
        story.append(section(f"Vehicles by {unit}", drawing,
                             text("* Part or all of this period has no video, so its count is too low.")
                             if any((b["percent"] or 0) < 99 for b in buckets) else Spacer(1, 1)))
    if data["by_day"] and not day:
        story.append(section("By day", table(
            ["Day", "Vehicles", "Pedestrians", "Video covered"],
            [[d["label"], number(d["vehicles"]), number(d["pedestrians"]), f"{d['percent']}%"] for d in data["by_day"]])))
    if data["gaps"]:
        shown = data["gaps"][:20]
        story.append(section(f"Periods without counting ({data['gap_count']})", table(
            ["From", "To", "Length", "Reason"],
            [[g["from"], g["to"], duration(g["seconds"]), g["reason"]] for g in shown])))
        if len(shown) < data["gap_count"]:
            story.append(text(f"Only the latest {len(shown)} are shown. The gaps CSV has all of them."))
    return page.build(story, survey["name"])


def _whole(value) -> str:
    return "–" if value is None else f"{math.floor(value + 0.5):,}"  # halves go up, as on the page


def _signed(change) -> str:
    return "–" if change is None else f"{change:+.1f}%"


def _hour(hour: int) -> str:
    return f"{hour:02}:00 to {(hour + 1) % 24:02}:00"


VERDICTS = {"good": "within 10%", "not good": "more than 10% off", "too few": "too few to judge"}
DAY_TYPES = {"weekday": "weekday", "weekend": "weekend", "special": "holiday or special"}


def to_field_pdf(data: dict) -> bytes:
    """The survey report, from fieldreport.field_report."""
    from reportlab.lib.units import mm
    from reportlab.platypus import Spacer

    page = _Page()
    text, table, section = page.text, page.table, page.section
    survey, time_, measures = data["survey"], data["monitoring"], data["measures"]
    story = [text(survey["name"], "Title"), text("Survey report" + ("" if survey["kind"] == "survey" else ". Camera test, not a field survey"))]
    if survey["from"]:
        story.append(text(f"From {survey['from']} to {survey['to']}, India time"))
    story.append(text(f"Report made {stamp(time.time())}, India time"))
    story.append(text("These are automatic counts of passing traffic. They are not advertisement views: nobody was "
                      "asked or observed, and passing a screen does not mean looking at it."))
    story += [text(note) for note in data["notes"]]

    story.append(section("Monitoring time", table(["", "Time"], [
        ["Survey period", duration(time_["expected"])], ["With video", duration(time_["covered"])],
        ["Downtime", duration(time_["missing"])],
        ["Valid full hours", f"{time_['valid_hours']} of {time_['full_hours']}"],
        *[[f"Missing: {r['reason'].lower().replace('trafficlens', 'TrafficLens')}", f"{duration(r['seconds'])} in {r['count']} {'gap' if r['count'] == 1 else 'gaps'}"] for r in time_["reasons"]]]),
        text("A valid hour has at least 95% of its video and 15 frames per second. Only valid hours are used in the "
             "averages below. Traffic during downtime is unknown, not zero.")))

    hours = data["matching_hours"]
    rows = [[m["name"], _whole(m["matching"]["weekday"]), _whole(m["matching"]["weekend"]), _signed(m["matching"]["change"])]
            for m in measures]
    counted = data["valid_days"]
    story.append(section("Weekdays and weekends, over matching hours",
        text(f"Average for one day, over the {len(hours)} hours of the day that have valid data for both. "
             f"Based on {counted['weekday']} weekdays and {counted['weekend']} weekend days. Holidays are left out."),
        table(["Count", "Weekday", "Weekend", "Weekend against weekday"], rows, [75 * mm, 28 * mm, 28 * mm, 43 * mm])))
    if len(hours) < 24:  # with all 24 it would be the same table again
        story.append(section("Average for a full day", table(
            ["Count", "Weekday", "Weekend"], [[m["name"], _whole(m["day"]["weekday"]), _whole(m["day"]["weekend"])] for m in measures],
            [75 * mm, 28 * mm, 28 * mm]), text("A dash means that some hour of the day has no valid data yet.")))

    def peak(found):
        return "–" if not found else f"{_hour(found[1])}, {_whole(found[0])}"

    story.append(section("Busiest hours", table(["Count", "Average weekday", "Average weekend", "Highest single hour"], [
        [m["name"], peak(m["peak"]["weekday"]), peak(m["peak"]["weekend"]),
         "–" if not m["highest"] else f"{m['highest'][1]}, {_hour(m['highest'][2])}, {_whole(m['highest'][0])}"] for m in measures])))

    vehicles = measures[0]["hours"]
    if any(v is not None for v in vehicles["weekday"] + vehicles["weekend"]):
        story.append(section("Vehicles by hour, average", page.bars(
            [[v or 0 for v in vehicles[t]] for t in ("weekday", "weekend")],
            [f"{h:02}:00" + ("*" if None in (vehicles["weekday"][h], vehicles["weekend"][h]) else "") for h in range(24)],
            ["#257de0", "#f47230"]), text("Blue: weekday. Orange: weekend. * No valid data for one or both.")))
        main = [m for m in measures if m["kind"] == "vehicle"][:1] + [m for m in measures if m["key"] == "pedestrians"]
        story.append(section("The same figures", table(
            ["Hour", *[f"{'Vehicles' if m['kind'] == 'vehicle' else 'Pedestrians'}, {t}" for m in main for t in ("weekday", "weekend")]],
            [[f"{h:02}:00", *[_whole(m["hours"][t][h]) for m in main for t in ("weekday", "weekend")]] for h in range(24)])))

    story.append(section("Each day", table(["Day", "Kind of day", "Valid hours", "Vehicles", "Pedestrians", "With video"], [
        [f"{d['weekday']} {d['day']}", DAY_TYPES[d["type"]] + (f": {d['note']}" if d["note"] else ""), d["valid_hours"],
         number(d["vehicles"]), number(d["pedestrians"]), duration(d["covered"])] for d in data["days"]],
        [32 * mm, 52 * mm, 18 * mm, 24 * mm, 26 * mm, 24 * mm]),
        text("Totals are too low on days with missing video.")))

    found = data["accuracy"]
    parts = []
    if found["results"]:
        parts.append(table(["Condition", "Line and direction", "By hand", "App", "Difference", "Result"], [
            [r["condition"], f"{'Pedestrians, ' if r['kind'] == 'pedestrian' else ''}{r['line']}: {r['direction']}", number(r["hand"]),
             number(r["app"]), _signed(r["change"]), VERDICTS[r["verdict"]]] for r in found["results"]],
            [20 * mm, 62 * mm, 18 * mm, 18 * mm, 22 * mm, 34 * mm]))
        parts.append(text("At least 200 counted by hand are needed for each direction and condition. Missed and twice "
                          "counted vehicles can cancel each other out in these totals."))
    if found["missing"]:
        parts.append(text(f"Not checked by hand: {', '.join(found['missing'])}. The accuracy then is unknown."))
    story.append(section("Accuracy, compared with hand counts", *parts))
    story.append(section("Vehicle types, main road", table(["Type", "By hand", "App", "Difference", "Status"], [
        [c["name"], _whole(c["hand"] or None), _whole(c["app"]) if c["hand"] else "–", _signed(c["change"]),
         "verified" if c["verified"] else "NOT VERIFIED"] for c in found["classes"]]),
        text("Verified means at least 30 counted by hand, and within 10%. Autorickshaws are usually in auto/truck.")))

    view = data["visibility"]
    site, passing = view["site"], view["passing"]
    parts = []
    if view["seconds"] is None:
        parts.append(text("Potential visibility time: unavailable. It needs a measured distance and a speed estimate, each with how it was found."))
    else:
        parts.append(text(f"Potential visibility time: {view['seconds']} seconds for one vehicle, from {site['distance']:g} metres "
                          f"at {site['speed']:g} km/h without stopping."))
        parts.append(text(f"Distance: {site['distance_how']}. Speed: {site['speed_how']}."))
    if passing:
        parts.append(text(f"Passing in the chosen direction ({passing['name']}) while the screen is on, {passing['hours']} hours a day: "
                          f"weekday {_whole(passing['weekday'])}, weekend {_whole(passing['weekend'])}. A dash means that some of these hours have no valid data."))
    parts.append(text("This is passing traffic and time in range. It is not a number of people who saw an advertisement."))
    story.append(section("The planned screen", *parts))
    story.append(Spacer(1, 2 * mm))
    return page.build(story, survey["name"])
