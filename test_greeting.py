import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import greeting


class BriefingTests(unittest.TestCase):
    def test_full_briefing_runs_once_per_day(self):
        fixed_now = dt.datetime(2026, 12, 29, 14, 5)
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(greeting, "STATE_FILE", Path(directory) / "last-briefing-date"):
                with patch.object(greeting, "weather_alerts", return_value=[]), \
                        patch.object(greeting, "system_alerts", return_value=[]), \
                        patch.object(greeting, "news_headlines", return_value=[]):
                    first = greeting.briefing(now=fixed_now)
                    second = greeting.briefing(now=fixed_now)

        self.assertIn("Tuesday, 29 December", first)
        self.assertIn("14:05", second)
        self.assertNotIn("All systems are ready", second)

    def test_weather_only_reports_relevant_alerts(self):
        def weather_payload(chance, high, code=0):
            payload = {
                "current": {"weather_code": code},
                "daily": {
                    "precipitation_probability_max": [chance],
                    "temperature_2m_max": [high],
                },
            }
            return json.dumps(payload).encode()

        with patch("greeting.urllib.request.urlopen") as urlopen:
            response = urlopen.return_value.__enter__.return_value
            response.read.return_value = weather_payload(chance=10, high=25)
            self.assertEqual(greeting.weather_alerts(), [])

            response.read.return_value = weather_payload(chance=60, high=37)
            alerts = greeting.weather_alerts()
            self.assertEqual(len(alerts), 2)
            self.assertIn("60 percent", alerts[0])
            self.assertIn("37 degrees", alerts[1])

    def test_news_limits_briefing_to_three_headlines(self):
        rss = b"""<rss><channel>
            <item><title>Headline one</title></item>
            <item><title>Headline two</title></item>
            <item><title>Headline three</title></item>
            <item><title>Headline four</title></item>
        </channel></rss>"""
        with patch("greeting.urllib.request.urlopen") as urlopen:
            urlopen.return_value.__enter__.return_value.read.return_value = rss
            self.assertEqual(
                greeting.news_headlines(),
                ["Headline one", "Headline two", "Headline three"],
            )

    def test_disk_warning_is_checked_when_battery_status_fails(self):
        psutil = SimpleNamespace(
            sensors_battery=lambda: (_ for _ in ()).throw(OSError("battery unavailable")),
            disk_usage=lambda _path: SimpleNamespace(percent=95),
        )
        with patch.dict(sys.modules, {"psutil": psutil}):
            alerts = greeting.system_alerts()

        self.assertEqual(len(alerts), 1)
        self.assertIn("disk is nearly full", alerts[0])


if __name__ == "__main__":
    unittest.main()
