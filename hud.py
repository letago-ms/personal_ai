"""Jarvis HUD 2. Keep in the same folder as greeting.py."""
import datetime as dt, json, logging, math, os, subprocess, sys, threading, time, urllib.request
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QRectF, QPointF, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QApplication, QWidget, QLineEdit

import greeting

MEMORY = Path(os.environ.get("LOCALAPPDATA", str(Path(__file__).parent))) / "Jarvis" / "hud.json"
HELP = "note <text> · done · focus <minutes> · stop · brief · code · bye"
IDLE_CLOSE = 25  # seconds

def load():
    try:
        return json.loads(MEMORY.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}

def save(data):
    try:
        MEMORY.parent.mkdir(parents=True, exist_ok=True)
        MEMORY.write_text(json.dumps(data), encoding="utf-8")
    except OSError:
        logging.exception("Could not save HUD memory")

class Hud(QWidget):
    said = Signal(str)
    forecast = Signal(list)

    def __init__(self):
        super().__init__()
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.resize(460, 650)
        self.move(self.screen().availableGeometry().center() - self.rect().center())
        self.memory = load()
        self.text, self.hours, self.tick = "Initialising…", [], 0
        self.speaking, self.focus_end, self.focus_total = 0, None, 1
        self.active = time.time()
        self.lock = threading.Lock()
        self.said.connect(lambda t: setattr(self, "text", t))
        self.forecast.connect(lambda h: setattr(self, "hours", h))

        self.box = QLineEdit(self)
        self.box.setGeometry(32, 592, 396, 34)
        self.box.setPlaceholderText("Type a command, or help")
        self.box.setStyleSheet("background:#0d1b2e; color:white; border:1px solid #2b6f8f;"
                               "border-radius:10px; padding:0 10px;")
        self.box.textEdited.connect(lambda _: setattr(self, "active", time.time()))
        self.box.returnPressed.connect(self.command)

        timer = QTimer(self)
        timer.timeout.connect(self.step)
        timer.start(16)
        threading.Thread(target=self.fetch_hours, daemon=True).start()
        self.say(self.welcome, chime=True)

    def welcome(self):
        parts = [greeting.briefing()]
        last = self.memory.get("last_seen")
        if last:
            mins = int((time.time() - last) / 60)
            if mins >= 10:
                h, m = divmod(mins, 60)
                away = f"{h} hours and {m} minutes" if h else f"{m} minutes"
                parts.append(f"It has been {away} since we last spoke.")
        if self.memory.get("note"):
            parts.append(f"You left yourself a note: {self.memory['note']}.")
        return " ".join(parts)

    def say(self, message, chime=False):
        def work():
            self.speaking += 1
            try:
                with self.lock:
                    text = message() if callable(message) else message
                    self.said.emit(text)
                    if chime:
                        greeting.play_startup_chime()
                    greeting.speak(text)
            except Exception:
                logging.exception("HUD speech failed")
                self.said.emit("Something went wrong. Please check jarvis.log.")
            self.speaking -= 1
            self.active = time.time()
        threading.Thread(target=work, daemon=True).start()

    def fetch_hours(self):
        url = (f"https://api.open-meteo.com/v1/forecast?latitude={greeting.LAT}"
               f"&longitude={greeting.LON}&hourly=temperature_2m,precipitation_probability"
               "&forecast_hours=12&timezone=auto")
        for _ in range(4):
            try:
                with urllib.request.urlopen(url, timeout=8) as r:
                    h = json.load(r)["hourly"]
                self.forecast.emit([[int(t[11:13]), temp, rain or 0] for t, temp, rain in
                    zip(h["time"], h["temperature_2m"], h["precipitation_probability"])])
                return
            except Exception as e:
                logging.warning("Forecast ring unavailable: %s", e)
                time.sleep(5)

    def command(self):
        word, _, rest = self.box.text().strip().partition(" ")
        word, rest = word.lower(), rest.strip()
        self.box.clear()
        self.active = time.time()
        if word == "note" and rest:
            self.memory["note"] = rest
            save(self.memory)
            self.say("Noted. I will remind you next time.")
        elif word == "done":
            self.memory.pop("note", None)
            save(self.memory)
            self.say("Well done. Note cleared.")
        elif word == "focus" and rest.isdigit() and 0 < int(rest) <= 180:
            self.focus_total = int(rest) * 60
            self.focus_end = time.time() + self.focus_total
            self.say(f"Focus mode for {rest} minutes. I will keep time.")
        elif word == "stop":
            self.focus_end = None
            self.say("Focus mode ended.")
        elif word == "brief":
            self.say(lambda: greeting.briefing(full=True))
        elif word == "code":
            subprocess.Popen("code", shell=True,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self.say("Opening Visual Studio Code.")
        elif word == "bye":
            self.close()
        else:
            self.text = HELP

    def step(self):
        self.tick += 1
        now = time.time()
        if self.focus_end and now >= self.focus_end:
            self.focus_end = None
            self.showNormal()
            self.raise_()
            self.say("Time is up. Stand up, stretch, and have some water.", chime=True)
        if (not self.focus_end and not self.speaking and not self.box.text()
                and now - self.active > IDLE_CLOSE):
            self.close()
        self.update()

    def colour(self):
        temp = self.hours[0][1] if self.hours else 22
        return QColor("#5b8cff" if temp < 15 else "#46d2ff" if temp < 28
                      else "#ffb347" if temp < 35 else "#ff6b4a")

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        main = self.colour()

        def tint(alpha, base=None):
            c = QColor(base or main)
            c.setAlpha(alpha)
            return c

        def write(x, y, w, h, size, colour, text):
            p.setFont(QFont("Segoe UI", size))
            p.setPen(colour)
            p.drawText(QRectF(x, y, w, h), Qt.AlignHCenter | Qt.TextWordWrap, text)

        p.setPen(QPen(tint(90), 1.5))
        p.setBrush(QColor(6, 12, 22, 242))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 24, 24)

        c, t = QPointF(230, 162), self.tick
        r = 62 + (math.sin(t / 8) * 8 if self.speaking else math.sin(t / 40) * 3)
        glow = QRadialGradient(c, r)
        glow.setColorAt(0, QColor(240, 250, 255))
        glow.setColorAt(0.35, tint(220))
        glow.setColorAt(1, tint(0))
        p.setPen(Qt.NoPen)
        p.setBrush(glow)
        p.drawEllipse(c, r, r)

        def arc(radius, width, start, span, colour):
            p.setPen(QPen(colour, width, Qt.SolidLine, Qt.RoundCap))
            p.drawArc(QRectF(c.x() - radius, c.y() - radius, radius * 2, radius * 2),
                      int(start * 16), int(span * 16))

        for i in range(3):
            arc(78, 3, t * 1.2 + i * 120, 70, tint(200))
        if self.focus_end:   # countdown ring drains clockwise
            left = (self.focus_end - time.time()) / self.focus_total
            arc(94, 6, 90, 360 * left, QColor("#7dffb0"))
        else:
            for i in range(2):
                arc(94, 1.5, -t * 0.7 + i * 180, 140, tint(150))

        # 12-hour halo: bar length = temperature, brighter blue-violet = likelier rain
        for i, (hour, temp, rain) in enumerate(self.hours[:12]):
            a = math.radians(i * 30 - 90)
            d = QPointF(math.cos(a), math.sin(a))
            length = max(4, min(30, temp - 8))
            colour = QColor("#9b7bff") if rain >= 40 else tint(230 if i == 0 else 130)
            p.setPen(QPen(colour, 7, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(c + d * 106, c + d * (106 + length))
            at = c + d * 150
            write(at.x() - 20, at.y() - 8, 40, 16, 7, tint(160), f"{hour:02d}h")

        now = dt.datetime.now()
        write(32, 320, 396, 50, 28, QColor("white"), f"{now:%H:%M:%S}")
        write(32, 372, 396, 22, 10, main, f"{now:%A}, {now.day} {now:%B %Y}")
        write(32, 400, 396, 165, 10, QColor(200, 225, 240), self.text)
        if self.focus_end:
            m, s = divmod(int(self.focus_end - time.time()), 60)
            status = f"FOCUS {m:02d}:{s:02d}"
        elif self.hours:
            wet = next((h for h, _, rain in self.hours if rain >= 40), None)
            status = f"NOW {self.hours[0][1]:.0f}°C · " + (
                "NO RAIN LIKELY FOR 12 HOURS" if wet is None else f"RAIN LIKELY FROM {wet:02d}:00")
        else:
            status = "FORECAST LOADING"
        write(32, 568, 396, 18, 9, QColor("#7dffb0"), status)
        write(32, 630, 396, 16, 7, tint(130), "ESC TO CLOSE")

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.close()

    def closeEvent(self, e):
        self.memory["last_seen"] = time.time()
        save(self.memory)
        e.accept()
        QApplication.quit()

if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    hud = Hud()
    hud.show()
    hud.activateWindow()
    hud.box.setFocus()
    sys.exit(app.exec())