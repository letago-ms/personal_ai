"""Jarvis-style briefing and Windows voice assistant."""

import asyncio
import ctypes
import datetime as dt
import json
import logging
import os
import queue
import random
import subprocess
import sys
import tempfile
import threading
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path


NAME = "sir"
LAT, LON = -23.943, 31.141
VOICE = "en-GB-RyanNeural"
RAIN_ALERT_THRESHOLD = 50
EXTREME_HEAT_C = 35
DISK_ALERT_THRESHOLD = 90
NEWS_URL = "https://feeds.bbci.co.uk/news/rss.xml"

HERE = Path(__file__).parent
STATE_FILE = Path(os.environ.get("LOCALAPPDATA", str(HERE))) / "Jarvis" / "last-briefing-date"
logging.basicConfig(filename=HERE / "jarvis.log", format="%(asctime)s %(levelname)s %(message)s")

SHORT_GREETINGS = (
    "Good to see you,",
    "Welcome back,",
    "At your service,",
    "A pleasure to see you,",
)
FULL_GREETINGS = (
    "Good {part},",
    "A fine {part} to you,",
    "At your service this {part},",
    "Welcome back this {part},",
)
SIGN_OFFS = (
    "I shall keep watch.",
    "Ready when you are.",
    "Have a splendid day.",
    "I am standing by.",
)


class BriefingState:
    def __init__(self, state_file=None):
        self.state_file = state_file or STATE_FILE

    def is_first_unlock_today(self, today=None):
        today = today or dt.date.today()
        try:
            self.state_file.parent.mkdir(parents=True, exist_ok=True)
            with self.state_file.open("a+", encoding="utf-8") as state:
                if os.name == "nt":
                    import msvcrt

                    state.seek(0, os.SEEK_END)
                    if state.tell() == 0:
                        state.write(" ")
                        state.flush()
                    state.seek(0)
                    msvcrt.locking(state.fileno(), msvcrt.LK_LOCK, 1)
                try:
                    state.seek(0)
                    previous = state.read().strip()
                    state.seek(0, os.SEEK_END)
                    state.seek(0)
                    state.truncate()
                    state.write(today.isoformat())
                    state.flush()
                    return previous != today.isoformat()
                finally:
                    if os.name == "nt":
                        state.seek(0)
                        msvcrt.locking(state.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            logging.exception("Could not read or update the daily briefing state")
            return True


class WeatherService:
    def alerts(self):
        url = (
            f"https://api.open-meteo.com/v1/forecast?latitude={LAT}&longitude={LON}"
            "&current=weather_code&daily=temperature_2m_max,precipitation_probability_max"
            "&timezone=auto&forecast_days=1"
        )
        try:
            with urllib.request.urlopen(url, timeout=8) as response:
                data = json.load(response)
            current_code = data["current"]["weather_code"]
            day = data["daily"]
            rain_chance = int(day["precipitation_probability_max"][0])
            high = round(day["temperature_2m_max"][0])
            alerts = []
            if current_code in {51, 53, 55, 61, 63, 65, 80, 81, 82, 95, 96, 99}:
                alerts.append("Rain or thunderstorms are occurring in the area.")
            elif rain_chance >= RAIN_ALERT_THRESHOLD:
                alerts.append(f"Rain is likely today, with a {rain_chance} percent chance.")
            if high >= EXTREME_HEAT_C:
                alerts.append(f"Extreme heat is expected, with a high of {high} degrees.")
            return alerts
        except Exception as error:
            logging.warning("Weather alerts unavailable: %s", error)
            return []


class SystemMonitor:
    def alerts(self):
        alerts = []
        try:
            import psutil
        except Exception as error:
            logging.warning("System status unavailable: %s", error)
            return alerts

        try:
            battery = psutil.sensors_battery()
            if battery is not None and battery.percent < 30 and not battery.power_plugged:
                alerts.append(
                    f"Battery is at {round(battery.percent)} percent; "
                    "I suggest finding a charger."
                )
        except Exception as error:
            logging.warning("Battery status unavailable: %s", error)

        try:
            disk = psutil.disk_usage(str(HERE))
            if disk.percent >= DISK_ALERT_THRESHOLD:
                alerts.append(f"The system disk is nearly full, at {disk.percent} percent.")
        except Exception as error:
            logging.warning("Disk status unavailable: %s", error)
        return alerts


class NewsService:
    def headlines(self):
        try:
            request = urllib.request.Request(
                NEWS_URL,
                headers={"User-Agent": "JarvisBriefing/1.0"},
            )
            with urllib.request.urlopen(request, timeout=8) as response:
                root = ET.fromstring(response.read())
            headlines = [
                item.findtext("title", "").strip()
                for item in root.findall("./channel/item")
                if item.findtext("title", "").strip()
            ][:3]
            if len(headlines) < 2:
                logging.warning("BBC News RSS returned fewer than two headlines")
                return []
            return headlines
        except Exception as error:
            logging.warning("News headlines unavailable: %s", error)
            return []


class BriefingGenerator:
    def __init__(
        self,
        state=None,
        weather_alert_provider=None,
        system_alert_provider=None,
        headline_provider=None,
    ):
        self.state = state or BriefingState()
        self.weather_alert_provider = weather_alert_provider or WeatherService().alerts
        self.system_alert_provider = system_alert_provider or SystemMonitor().alerts
        self.headline_provider = headline_provider or NewsService().headlines

    def build(self, full=None, now=None):
        now = now or dt.datetime.now()
        if full is None:
            full = self.state.is_first_unlock_today(now.date())

        sign_off = random.choice(SIGN_OFFS)
        if not full:
            greeting = random.choice(SHORT_GREETINGS)
            return f"{greeting} {NAME}, it's {now:%H:%M}. {sign_off}"

        part = "morning" if now.hour < 12 else "afternoon" if now.hour < 18 else "evening"
        greeting = random.choice(FULL_GREETINGS).format(part=part)
        parts = [f"{greeting} {NAME}. It is {now:%H:%M} on {now:%A}, {now.day} {now:%B}."]
        parts.extend(self.weather_alert_provider())
        parts.extend(self.system_alert_provider())
        headlines = self.headline_provider()
        if headlines:
            parts.append("Here are today's headlines.")
            parts.extend(headlines)
        parts.extend(["All systems are ready.", sign_off])
        return " ".join(parts)


class SpeechSynthesizer:
    def speak(self, text):
        try:
            import edge_tts

            mp3 = Path(tempfile.gettempdir()) / "jarvis.mp3"
            asyncio.run(
                edge_tts.Communicate(text, VOICE, rate="+5%").save(str(mp3))
            )
            mci = ctypes.windll.winmm.mciSendStringW
            if mci(f'open "{mp3}" type mpegvideo alias j', None, 0, None):
                raise RuntimeError("could not open audio")
            try:
                if mci("play j wait", None, 0, None):
                    raise RuntimeError("could not play audio")
            finally:
                mci("close j", None, 0, None)
        except Exception as error:
            logging.warning("Online voice unavailable; using Windows voice: %s", error)
            import pyttsx3

            engine = pyttsx3.init()
            engine.say(text)
            engine.runAndWait()


class StartupChime:
    def play(self):
        try:
            import winsound

            winsound.MessageBeep(winsound.MB_ICONASTERISK)
        except Exception as error:
            logging.warning("Startup chime unavailable: %s", error)


class BriefingPanel:
    def __init__(self, speech=None, chime=None):
        self.speech = speech or SpeechSynthesizer()
        self.chime = chime or StartupChime()

    def show_while_speaking(self, text):
        try:
            import tkinter as tk

            self.chime.play()
            root = tk.Tk()
            root.title("Jarvis")
            root.overrideredirect(True)
            root.attributes("-topmost", True)
            root.configure(background="#0b1020")

            width, height = 190, 170
            x = root.winfo_screenwidth() - width - 24
            y = root.winfo_screenheight() - height - 60
            root.geometry(f"{width}x{height}+{x}+{y}")
            canvas = tk.Canvas(
                root,
                width=width,
                height=height,
                bg="#0b1020",
                highlightthickness=0,
            )
            canvas.pack()
            circle = canvas.create_oval(
                55, 25, 135, 105,
                fill="#36c8ff",
                outline="#9be8ff",
                width=3,
            )
            canvas.create_text(
                width // 2,
                137,
                text="J A R V I S",
                fill="#b9d8e8",
                font=("Segoe UI", 10),
            )
            finished = queue.Queue()

            def animate(step=0):
                radius = 37 + (step % 8) * 2
                center = width // 2, 65
                canvas.coords(
                    circle,
                    center[0] - radius,
                    center[1] - radius,
                    center[0] + radius,
                    center[1] + radius,
                )
                canvas.itemconfigure(
                    circle,
                    fill="#36c8ff" if step % 2 == 0 else "#2689ff",
                )
                try:
                    finished.get_nowait()
                    root.destroy()
                    return
                except queue.Empty:
                    root.after(100, animate, step + 1)

            def speech_worker():
                try:
                    self.speech.speak(text)
                except Exception:
                    logging.exception("Speech failed")
                finally:
                    finished.put(True)

            threading.Thread(target=speech_worker, daemon=True).start()
            root.after(100, animate)
            root.mainloop()
        except Exception:
            logging.exception("Briefing panel unavailable")
            self.speech.speak(text)


VOICE_COMMAND_SCRIPT = r"""
Add-Type -AssemblyName System.Speech
$recognizer = New-Object System.Speech.Recognition.SpeechRecognitionEngine
$choices = New-Object System.Speech.Recognition.Choices
$choices.Add("Jarvis open VS Code")
$choices.Add("Jarvis what time is it")
$choices.Add("Jarvis tell me the time")
$builder = New-Object System.Speech.Recognition.GrammarBuilder
$builder.Append($choices)
$grammar = New-Object System.Speech.Recognition.Grammar($builder)
$recognizer.LoadGrammar($grammar)
$recognizer.SetInputToDefaultAudioDevice()
while ($true) {
    $result = $recognizer.Recognize()
    if ($null -ne $result) { Write-Output ("JARVIS:" + $result.Text) }
}
"""


class VoiceCommandListener:
    def __init__(self, speech=None):
        self.speech = speech or SpeechSynthesizer()

    def listen(self):
        if os.name != "nt":
            raise RuntimeError("Voice commands currently require Windows.")
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        process = subprocess.Popen(
            ["powershell.exe", "-NoProfile", "-Command", VOICE_COMMAND_SCRIPT],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
            creationflags=flags,
        )
        logging.info("Voice command listener started")
        try:
            if process.stdout is None:
                raise RuntimeError("Voice listener did not provide an output stream")
            for line in process.stdout:
                if not line.startswith("JARVIS:"):
                    continue
                command = line.removeprefix("JARVIS:").strip().lower()
                logging.info("Voice command recognized: %s", command)
                if "open" in command and "vs code" in command:
                    try:
                        subprocess.Popen(["cmd.exe", "/c", "start", "", "code"])
                    except OSError:
                        logging.exception("Could not launch VS Code")
                        self.speech.speak("I could not open VS Code.")
                elif "time" in command:
                    self.speech.speak(f"It's {dt.datetime.now():%H:%M}.")
            if process.poll() is not None:
                error = process.stderr.read().strip() if process.stderr is not None else ""
                raise RuntimeError(
                    f"Voice listener stopped unexpectedly: {error or process.returncode}"
                )
        except KeyboardInterrupt:
            logging.info("Voice command listener stopped")
        finally:
            process.terminate()
            process.wait(timeout=5)


class JarvisApplication:
    def __init__(self, briefing=None, panel=None, listener=None):
        self.briefing = briefing or BriefingGenerator()
        self.panel = panel or BriefingPanel()
        self.listener = listener or VoiceCommandListener()

    def run(self, arguments=None):
        arguments = sys.argv[1:] if arguments is None else arguments
        if arguments and arguments[0] == "--listen":
            self.listener.listen()
        else:
            self.panel.show_while_speaking(self.briefing.build())


# Compatibility wrappers keep existing imports and tests stable.
def is_first_unlock_today(today=None):
    return BriefingState().is_first_unlock_today(today)


def weather_alerts():
    return WeatherService().alerts()


def system_alerts():
    return SystemMonitor().alerts()


def news_headlines():
    return NewsService().headlines()


def briefing(full=None, now=None):
    generator = BriefingGenerator(
        state=BriefingState(),
        weather_alert_provider=weather_alerts,
        system_alert_provider=system_alerts,
        headline_provider=news_headlines,
    )
    return generator.build(full=full, now=now)


def speak(text):
    SpeechSynthesizer().speak(text)


def play_startup_chime():
    StartupChime().play()


def show_panel_while_speaking(text):
    BriefingPanel().show_while_speaking(text)


def listen_for_commands():
    VoiceCommandListener().listen()


if __name__ == "__main__":
    try:
        JarvisApplication().run()
    except Exception:
        logging.exception("Jarvis failed")
