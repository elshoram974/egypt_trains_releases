"""Adds an alert to data/alerts.json, or takes one back, from the form in
.github/workflows/alert.yml. The app reads the file every ten minutes."""

import json
import os
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
FILE = ROOT / "data" / "alerts.json"
STATIONS = json.loads((ROOT / "tools" / "stations.json").read_text("utf-8"))
CAIRO = ZoneInfo("Africa/Cairo")

TYPES = {
    "ملغي": "cancelled",
    "متأخر": "delayed",
    "لن يقف في محطات": "skips",
    "ملحوظة فقط": "info",
    "رفع التنبيه عن قطارات أو خط": "lift",
    "مسح كل التنبيهات": "clear",
}
REASONS = {
    "بدون سبب": "other",
    "شبورة": "fog",
    "طقس سيئ (مطر أو رياح)": "weather",
    "حادث": "accident",
    "أعمال صيانة": "works",
    "عطل": "fault",
    "إجازة رسمية": "holiday",
}
# A line without Cairo, which every line shares: a train is on it when it
# calls at two of these.
LINES = {
    "القاهرة – الإسكندرية": [
        "بنها", "قويسنا", "بركة السبع", "طنطا", "كفر الزيات",
        "ايتاي البارود", "دمنهور", "أبو حمص", "كفر الدوار", "سيدي جابر",
        "الإسكندرية",
    ],
    "الصعيد (القاهرة – أسوان)": [
        "الجيزة", "الواسطى", "بني سويف", "مغاغة", "بني مزار", "المنيا",
        "ملوي", "ديروط", "أسيوط", "طما", "طهطا", "سوهاج", "جرجا",
        "نجع حمادي", "قنا", "الأقصر", "إسنا", "إدفو", "كوم امبو", "أسوان",
    ],
    "الشرقية والقناة": [
        "منية القمح", "الزقازيق", "أبو حماد", "التل الكبير", "الإسماعيلية",
        "بورسعيد", "السويس", "أبو كبير", "فاقوس",
    ],
    "وسط الدلتا (طنطا – المنصورة – دمياط)": [
        "محلة روح", "المحلة الكبرى", "سمنود", "طلخا", "المنصورة", "شربين",
        "دمياط", "قلين", "كفر الشيخ", "دسوق", "ميت غمر", "زفتى",
    ],
}


def stop(message):
    print(f"::error::{message}")
    sys.exit(1)


def digits(text):
    return text.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")).strip()


def plain(name):
    """A name without what people write in more than one way."""
    name = re.sub("[أإآ]", "ا", name.strip())
    return re.sub(r"\s+", " ", name.replace("ى", "ي").replace("ة", "ه"))


IDS = {plain(name): id for name, id in STATIONS.items()}


def station(name):
    if plain(name) not in IDS:
        stop(f"المحطة «{name}» غير معروفة. الأسماء المقبولة في tools/stations.json")
    return IDS[plain(name)]


def day(text, today):
    text = digits(text)
    if not text:
        return today
    if m := re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", text):
        parts = [int(p) for p in m.groups()]
    elif m := re.fullmatch(r"(\d{1,2})[/-](\d{1,2})", text):
        d, month = int(m[1]), int(m[2])
        # In December a day of January is of the next year.
        parts = [today.year + (month < today.month - 6), month, d]
    else:
        stop(f"التاريخ «{text}» غير مفهوم. اكتبه مثل 28/12")
    try:
        return date(*parts)
    except ValueError:
        stop(f"لا يوجد يوم بهذا التاريخ: {text}")


def number(text, name):
    text = digits(text)
    if not text:
        return None
    if not text.isdecimal():
        stop(f"{name}: اكتب رقمًا فقط")
    return int(text)


def make(form, now):
    """The alert the form asks for."""
    kind = TYPES[form["type"]]
    trains = sorted(set(re.findall(r"\d+", digits(form["trains"]))), key=int)
    line = LINES.get(form["line"], [])
    skips = [s for s in re.split(r"[،,]", form["skips"]) if s.strip()]
    if kind in ("cancelled", "skips") and not trains:
        stop("اكتب أرقام القطارات. لا يمكن إلغاء خط كامل مرة واحدة")
    if (kind == "skips") != bool(skips):
        stop("المحطات تُكتب مع «لن يقف في محطات» فقط")
    if trains and line:
        stop("اختر قطارات أو خطًا، وليس الاثنين معًا")
    first = day(form["from"], now.date())
    days = number(form["days"], "عدد الأيام")
    days = 1 if days is None else days
    alert = {
        "type": "cancelled" if kind == "skips" else kind,
        "from": first.isoformat(),
    }
    if days:
        last = first + timedelta(days=days - 1)
        alert["to"] = last.isoformat()
        if hour := digits(form["until"]):
            if not re.fullmatch(r"([01]?\d|2[0-3])(:[0-5]\d)?", hour):
                stop("الساعة تُكتب بنظام 24 ساعة مثل 11 أو 14:30")
            h, m = (hour + ":0").split(":")[:2]
            alert["until"] = datetime(
                last.year, last.month, last.day, int(h), int(m), tzinfo=CAIRO
            ).isoformat()
    if trains:
        alert["trains"] = trains
    if line:
        alert["line"] = [station(s) for s in line]
    if skips:
        alert["skips"] = [station(s) for s in skips]
    late = number(form["late"], "دقائق التأخير")
    if late and kind == "delayed":
        alert["late"] = late
    alert["reason"] = REASONS[form["reason"]]
    text = form["text"].strip()
    if link := re.search(r"https://\S+", text):
        alert["source"] = link[0]
        text = " ".join(text.replace(link[0], " ").split())
    if text:
        alert["ar"] = text
    if kind == "info" and not text:
        stop("اكتب نص الملحوظة")
    return alert


def over(alert, today):
    # A train of yesterday may still be on its way.
    return "to" in alert and date.fromisoformat(alert["to"]) < today - timedelta(1)


def lift(alerts, form):
    """The alerts without the trains named, or without those of the line."""
    trains = set(re.findall(r"\d+", digits(form["trains"])))
    line = [station(s) for s in LINES.get(form["line"], [])]
    if not trains and not line:
        stop("اكتب أرقام القطارات أو اختر الخط الذي سيُرفع عنه التنبيه")
    left = []
    for alert in alerts:
        if line and alert.get("line") == line:
            continue
        if "trains" in alert:
            kept = [t for t in alert["trains"] if t not in trains]
            if not kept:
                continue
            alert = {**alert, "trains": kept}
        left.append(alert)
    if left == alerts:
        stop("لا يوجد تنبيه على هذه القطارات أو هذا الخط")
    return left


def change(alerts, form, now):
    alerts = [a for a in alerts if not over(a, now.date())]
    kind = TYPES[form["type"]]
    if kind == "clear":
        return []
    if kind == "lift":
        return lift(alerts, form)
    # The newest first: it is the one shown where there is room for one.
    return [make(form, now), *alerts]


def main():
    fields = ("type", "trains", "line", "late", "skips", "from", "days",
              "until", "reason", "text")
    form = {f: os.environ.get("ALERT_" + f.upper(), "") for f in fields}
    alerts = json.loads(FILE.read_text("utf-8"))["alerts"]
    alerts = change(alerts, form, datetime.now(CAIRO))
    text = json.dumps({"alerts": alerts}, ensure_ascii=False, indent=2) + "\n"
    FILE.write_text(text, "utf-8")
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a", encoding="utf-8") as out:
            out.write(f"## التنبيهات الآن: {len(alerts)}\n```json\n{text}```\n")


if __name__ == "__main__":
    main()
