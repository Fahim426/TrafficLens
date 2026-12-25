"""TrafficLens AI: count road traffic from video, entirely on this computer."""

import os

# Keep OpenCV and FFmpeg from filling the screen with decoder messages.
# These must be set before OpenCV is imported.
os.environ.setdefault("OPENCV_LOG_LEVEL", "SILENT")
os.environ.setdefault("OPENCV_FFMPEG_LOGLEVEL", "-8")
