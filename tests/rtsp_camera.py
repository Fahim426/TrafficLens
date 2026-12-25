"""A small pretend RTSP camera for tests. It runs on this computer only.

ffmpeg turns a clip into RTP packets and this server hands them to one viewer at a
time over TCP, after checking the user name and password like a real camera.
"""

import base64
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path

FFMPEG = shutil.which("ffmpeg")


def _free_port(kind=socket.SOCK_STREAM) -> int:
    with socket.socket(socket.AF_INET, kind) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class PretendCamera:
    def __init__(self, clip: Path, folder: Path, user="viewer", password="p@ss/w#rd 1", start=0, port=None, copy=False):
        self.port = port or _free_port()
        self.secret = base64.b64encode(f"{user}:{password}".encode()).decode()
        self.sending = True  # set to False to freeze the picture without disconnecting
        self.requests: list[str] = []
        self.refused = 0
        self.closed = False
        self.viewers: list[socket.socket] = []
        self.rtp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.rtp.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4_000_000)
        self.rtp.bind(("127.0.0.1", 0))
        self.rtp.settimeout(0.5)
        # copy=True sends an H.264 clip as it is, which leaves the computer free for counting.
        codec = ["copy"] if copy else ["libx264", "-preset", "ultrafast", "-tune", "zerolatency", "-g", "15", "-crf", "20"]
        sdp = folder / f"camera_{self.port}.sdp"
        self.ffmpeg = subprocess.Popen(
            [FFMPEG, "-v", "error", "-re", "-stream_loop", "-1", "-ss", str(start), "-i", str(clip), "-an",
             "-c:v", *codec, "-bsf:v", "h264_mp4toannexb" if copy else "dump_extra", "-f", "rtp", "-sdp_file", str(sdp),
             f"rtp://127.0.0.1:{self.rtp.getsockname()[1]}?pkt_size=1300"],
            stdin=subprocess.DEVNULL,
        )
        for _ in range(100):
            if sdp.exists() and "a=fmtp" in sdp.read_text():
                break
            time.sleep(0.1)
        lines = [x for x in sdp.read_text().splitlines() if not x.startswith("SDP:")]
        self.sdp = "\r\n".join([*lines, "a=control:track1", ""])
        self.server = socket.create_server(("127.0.0.1", self.port))
        threading.Thread(target=self._accept, daemon=True).start()
        threading.Thread(target=self._forward, daemon=True).start()

    def _accept(self):
        while not self.closed:
            try:
                viewer, _ = self.server.accept()
            except OSError:
                return
            threading.Thread(target=self._talk, args=(viewer,), daemon=True).start()

    def _talk(self, viewer):
        data = b""
        try:
            while True:
                while b"\r\n\r\n" not in data:
                    chunk = viewer.recv(4096)
                    if not chunk:
                        return
                    data += chunk
                head, data = data.split(b"\r\n\r\n", 1)
                text = head.decode("latin1")
                start = max(text.rfind(m) for m in ("OPTIONS ", "DESCRIBE ", "SETUP ", "PLAY ", "TEARDOWN ", "GET_PARAMETER "))
                text = text[max(start, 0):]
                method = text.split(" ", 1)[0]
                headers = dict(x.split(": ", 1) for x in text.split("\r\n")[1:] if ": " in x)
                self.requests.append(f"{method} {headers.get('Transport', '')}".strip())
                status, extra, body = "200 OK", "", ""
                if method != "OPTIONS" and headers.get("Authorization") != f"Basic {self.secret}":
                    status, extra = "401 Unauthorized", 'WWW-Authenticate: Basic realm="cam"\r\n'
                    self.refused += "Authorization" in headers
                elif method == "OPTIONS":
                    extra = "Public: OPTIONS, DESCRIBE, SETUP, PLAY, TEARDOWN\r\n"
                elif method == "DESCRIBE":
                    body = self.sdp
                    extra = f"Content-Type: application/sdp\r\nContent-Length: {len(body)}\r\n"
                elif method == "SETUP" and "interleaved" not in headers.get("Transport", ""):
                    status = "461 Unsupported Transport"
                elif method == "SETUP":
                    extra = "Transport: RTP/AVP/TCP;unicast;interleaved=0-1\r\nSession: 1\r\n"
                elif method == "PLAY":
                    extra = "Session: 1\r\n"
                viewer.sendall(f"RTSP/1.0 {status}\r\nCSeq: {headers.get('CSeq', '0')}\r\n{extra}\r\n{body}".encode())
                if method == "PLAY":
                    self.viewers.append(viewer)
        except OSError:
            pass

    def _forward(self):
        while not self.closed:
            try:
                packet = self.rtp.recv(65535)
            except OSError:
                continue
            for viewer in list(self.viewers):
                if not self.sending:
                    continue
                try:
                    viewer.sendall(b"$\x00" + len(packet).to_bytes(2, "big") + packet)
                except OSError:
                    self.viewers.remove(viewer)

    def drop_viewers(self):
        """Cut every connection, like unplugging the network for a moment."""
        for viewer in list(self.viewers):
            viewer.close()
        self.viewers.clear()

    def close(self):
        self.closed = True
        self.server.close()
        self.drop_viewers()
        self.ffmpeg.kill()
        self.ffmpeg.wait()
        self.rtp.close()
