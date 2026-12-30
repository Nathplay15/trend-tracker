"""Dates worth preparing a video for, in China and in the West."""
from datetime import date, timedelta

# {name: {year: "MM-DD"}}: holidays of the Chinese lunar calendar
LUNAR = {
    "Chinese New Year": {2027: "02-06", 2028: "01-26", 2029: "02-13", 2030: "02-03", 2031: "01-23"},
    "Lantern Festival": {2027: "02-20", 2028: "02-09", 2029: "02-27", 2030: "02-17", 2031: "02-06"},
    "Dragon Boat Festival": {2027: "06-09", 2028: "05-28", 2029: "06-16", 2030: "06-05", 2031: "06-24"},
    "Qixi, Chinese Valentine's Day": {2027: "08-08", 2028: "08-26", 2029: "08-16", 2030: "08-05", 2031: "08-24"},
    "Mid-Autumn Festival": {2027: "09-15", 2028: "10-03", 2029: "09-22", 2030: "09-12", 2031: "10-01"},
}
FIXED = {
    "New Year": "01-01", "Valentine's Day": "02-14", "Labour Day (China)": "05-01", "520, day of love in China": "05-20",
    "Chinese National Day": "10-01", "Halloween": "10-31", "Singles' Day (11.11)": "11-11", "Christmas": "12-25",
}


def between(start: date, end: date) -> list[dict]:
    out = []
    for year in range(start.year, end.year + 1):
        days = {**FIXED, **{name: years[year] for name, years in LUNAR.items() if year in years}}
        out += [{"name": name, "date": f"{year}-{day}"} for name, day in days.items()]
    return sorted((e for e in out if start.isoformat() <= e["date"] <= end.isoformat()), key=lambda e: e["date"])


def upcoming(days: int, today: date | None = None) -> list[dict]:
    today = today or date.today()
    return between(today, today + timedelta(days=days))
