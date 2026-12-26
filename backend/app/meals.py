"""IST meal preferences, applied only after commerce eligibility checks."""
import re
from datetime import datetime, time
from typing import Literal
from zoneinfo import ZoneInfo

INDIA = ZoneInfo("Asia/Kolkata")
Meal = Literal["breakfast", "lunch", "snacks", "dinner", "late night"]
WINDOWS = [(5, 11, "breakfast"), (11, 16, "lunch"), (16, 18, "snacks"), (18, 23, "dinner")]
TAGS = {
    "breakfast": ("idli", "dosa", "upma", "paratha", "vada"),
    "lunch": ("thali", "rice", "biryani", "bowl", "salad", "khichdi"),
    "snacks": ("chaat", "puri", "pav", "dabeli", "roll", "tikka", "vada"),
    "dinner": ("curry", "paneer", "dal", "thali", "biryani", "khichdi", "rogan josh"),
    "late night": ("roll", "noodles", "rice", "khichdi", "dosa"),
}
LIGHT = ("salad", "idli", "upma", "sprouts", "khichdi")


def meal_at(now):
    hour = now.astimezone(INDIA).hour
    return next((name for start, end, name in WINDOWS if start <= hour < end), "late night")


def requested_meal(text, now=None):
    text = text.lower().replace("-", " ")
    explicit = re.search(r"\b(breakfast|lunch|dinner|late night|(?:evening )?snacks?)\b", text)
    if explicit:
        return "snacks" if "snack" in explicit[0] else explicit[0]
    if re.search(r"\b(?:eat|have|food|meal|try|recommend|suggest)(?: right)? now\b", text):
        return meal_at(now or datetime.now(INDIA))
    return None


def open_now(restaurant, now):
    if not restaurant.is_open:
        return False
    try:
        start, end = map(time.fromisoformat, restaurant.open_hours.split("-"))
    except ValueError:
        return False
    current = now.astimezone(INDIA).time()
    if start > end:
        return current >= start or current < end
    return start <= current < end


def score(name, meal, light=False):
    name = name.lower()
    return (2 if light and any(tag in name for tag in LIGHT) else 0) + int(
        any(tag in name for tag in TAGS[meal])
    )


def ranked_menu(restaurants, dishes, meal, light=False, now=None):
    now = now or datetime.now(INDIA)
    opened = {r.id: r for r in restaurants if open_now(r, now)}
    eligible = [d for d in dishes if d.restaurant_id in opened]
    eligible.sort(key=lambda d: (-score(d.name, meal, light), -d.rating, d.prep_minutes, d.id))
    ids = dict.fromkeys(d.restaurant_id for d in eligible)
    return [opened[key] for key in ids], eligible
