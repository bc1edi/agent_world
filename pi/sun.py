"""Altezza del sole calcolata offline (formule astronomiche semplici, senza servizi online)."""
import json
import math
import os
import time
from pathlib import Path

DAY_ABOVE_DEGREES = 4.0
NIGHT_BELOW_DEGREES = -8.0
TWILIGHT_STEPS = 12
RECHECK_SECONDS = 60


def sun_elevation(latitude, longitude, timestamp):
    """Altezza del sole sull'orizzonte in gradi, per un istante (secondi Unix) e un luogo."""
    days = timestamp / 86400 + 2440587.5 - 2451545.0
    mean_longitude = (280.460 + 0.9856474 * days) % 360
    mean_anomaly = math.radians((357.528 + 0.9856003 * days) % 360)
    ecliptic_longitude = math.radians(mean_longitude + 1.915 * math.sin(mean_anomaly) + 0.020 * math.sin(2 * mean_anomaly))
    obliquity = math.radians(23.439 - 0.0000004 * days)
    declination = math.asin(math.sin(obliquity) * math.sin(ecliptic_longitude))
    right_ascension = math.atan2(math.cos(obliquity) * math.sin(ecliptic_longitude), math.cos(ecliptic_longitude))
    sidereal = math.radians((280.46061837 + 360.98564736629 * days + longitude) % 360)
    hour_angle = sidereal - right_ascension
    latitude_radians = math.radians(latitude)
    sine = (math.sin(latitude_radians) * math.sin(declination)
            + math.cos(latitude_radians) * math.cos(declination) * math.cos(hour_angle))
    return math.degrees(math.asin(max(-1.0, min(1.0, sine))))


class Sky:
    """Dice se è giorno, crepuscolo o notte. La posizione resta in memoria e non viene mai scritta altrove."""

    def __init__(self, location_path):
        self.coordinates = None
        try:
            data = json.loads(Path(location_path).read_text())
            self.coordinates = (float(data["lat"]), float(data["lon"]))
        except (OSError, ValueError, KeyError):
            pass
        forced = os.environ.get("AGENT_WORLD_SUN_ELEVATION")
        self.forced_elevation = float(forced) if forced else None
        self._checked_at = 0.0
        self._state = ("day", 0)

    def state(self, now):
        """Restituisce ("day"|"night", gradino di crepuscolo da 0 a TWILIGHT_STEPS). Il gradino 0 è luce piena."""
        if self.forced_elevation is None and now - self._checked_at < RECHECK_SECONDS:
            return self._state
        self._checked_at = now
        elevation = self.forced_elevation
        if elevation is None:
            if self.coordinates is None:
                return self._state
            elevation = sun_elevation(*self.coordinates, now)
        self._state = self.classify(elevation)
        return self._state

    @staticmethod
    def classify(elevation):
        if elevation >= DAY_ABOVE_DEGREES:
            return "day", 0
        if elevation <= NIGHT_BELOW_DEGREES:
            return "night", 0
        progress = (DAY_ABOVE_DEGREES - elevation) / (DAY_ABOVE_DEGREES - NIGHT_BELOW_DEGREES)
        return "day", max(1, round(progress * TWILIGHT_STEPS))
