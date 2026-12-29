"""Jarvis-style briefing, activated whenever this script runs."""
import asyncio, ctypes, datetime as dt, json, logging, tempfile, time, urllib.request
from pathlib import Path

# ---- Settings ----
NAME = "sir"
CITY, LAT, LON = "Phalaborwa", -23.943, 31.141
VOICE = "en-GB-RyanNeural"

HERE = Path(__file__).parent
logging.basicConfig(filename=HERE / "jarvis.log", format="%(asctime)s %(message)s")

SKIES = {0: "clear skies", 1: "mostly clear skies", 2: "partly cloudy skies",
         3: "overcast skies", 45: "fog", 48: "fog", 51: "light drizzle",
         53: "drizzle", 55: "heavy drizzle", 61: "light rain", 63: "rain",
         65: "heavy rain", 80: "light showers", 81: "showers",
         82: "heavy showers", 95: "thunderstorms", 96: "thunderstorms with hail",
         99: "thunderstorms with hail"}

def weather():
    url = (f"https://api.open-meteo.com/v1/forecast?latitude={LAT}&longitude={LON}"
           "&current=temperature_2m,apparent_temperature,weather_code"
           "&daily=temperature_2m_max,precipitation_probability_max"
           "&timezone=auto&forecast_days=1")
    for _ in range(6):          # Wi-Fi may still be reconnecting
        try:
            with urllib.request.urlopen(url, timeout=8) as r:
                d = json.load(r)
            now, day = d["current"], d["daily"]
            return (f"In {CITY} it is currently {round(now['temperature_2m'])} degrees, "
                    f"feeling like {round(now['apparent_temperature'])}, with "
                    f"{SKIES.get(now['weather_code'], 'mixed conditions')}. "
                    f"Expect a high of {round(day['temperature_2m_max'][0])}, and a "
                    f"{day['precipitation_probability_max'][0]} percent chance of rain.")
        except Exception as e:
            logging.warning("Weather: %s", e)
            time.sleep(5)
    return "I am afraid the weather service is unavailable."

def battery():
    try:
        import psutil
        b = psutil.sensors_battery()
        if b is None:
            return ""
        tail = " and charging" if b.power_plugged else ""
        warn = " I suggest finding a charger." if b.percent < 30 and not b.power_plugged else ""
        return f"Battery is at {round(b.percent)} percent{tail}.{warn}"
    except Exception as e:
        logging.warning("Battery: %s", e)
        return ""

def briefing():
    now = dt.datetime.now()
    part = "morning" if now.hour < 12 else "afternoon" if now.hour < 18 else "evening"
    return (f"Good {part}, {NAME}. It is {now:%H:%M} on {now:%A}, {now.day} {now:%B}. "
            f"{weather()} {battery()} All systems are ready.")

def speak(text):
    try:                        # natural online voice
        import edge_tts
        mp3 = Path(tempfile.gettempdir()) / "jarvis.mp3"
        asyncio.run(edge_tts.Communicate(text, VOICE, rate="+5%").save(str(mp3)))
        mci = ctypes.windll.winmm.mciSendStringW
        if mci(f'open "{mp3}" type mpegvideo alias j', None, 0, None):
            raise RuntimeError("could not open audio")
        mci("play j wait", None, 0, None)
        mci("close j", None, 0, None)
    except Exception as e:      # offline fallback: built-in Windows voice
        logging.warning("Online voice: %s", e)
        import pyttsx3
        engine = pyttsx3.init()
        engine.say(text)
        engine.runAndWait()

if __name__ == "__main__":
    try:
        speak(briefing())
    except Exception:
        logging.exception("Briefing failed")