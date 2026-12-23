"""Tính các khung giờ còn trống của bác sĩ."""
from collections import defaultdict
from datetime import datetime, time, timedelta, timezone

VN_TZ = timezone(timedelta(hours=7))  # Việt Nam không có giờ mùa hè
FMT = "%Y-%m-%dT%H:%M"


def now_vn():
    return datetime.now(VN_TZ).replace(tzinfo=None)


def parse(value):
    return datetime.strptime(value, FMT)


def available_slots(conn, doctor, duration, first, last, now=None, exclude_booking=None):
    """Trả về {'YYYY-MM-DD': ['HH:MM', ...]} cho các ngày từ first đến last (kể cả last)."""
    now = now or now_vn()
    earliest = now + timedelta(hours=doctor["notice_hours"])
    first = max(first, now.date())
    last = min(last, now.date() + timedelta(days=doctor["horizon_days"]))
    if first > last:
        return {}

    weekly = defaultdict(list)
    for r in conn.execute("SELECT * FROM weekly_hours WHERE doctor_id=?", (doctor["id"],)):
        weekly[r["weekday"]].append((r["start"], r["end"]))

    overrides = defaultdict(list)
    for r in conn.execute(
        "SELECT * FROM overrides WHERE doctor_id=? AND date BETWEEN ? AND ?",
        (doctor["id"], first.isoformat(), last.isoformat()),
    ):
        overrides[r["date"]]  # tạo khóa kể cả khi là ngày nghỉ
        if r["start"]:
            overrides[r["date"]].append((r["start"], r["end"]))

    # Nới một ngày mỗi bên để thời gian nghỉ quanh nửa đêm vẫn được tính.
    busy = [
        (parse(r["start"]), parse(r["end"]))
        for r in conn.execute(
            "SELECT start, end FROM bookings WHERE doctor_id=? AND status='confirmed'"
            " AND id IS NOT ? AND start < ? AND end > ?",
            (
                doctor["id"],
                exclude_booking,
                (last + timedelta(days=2)).isoformat(),
                (first - timedelta(days=1)).isoformat(),
            ),
        )
    ]

    length = timedelta(minutes=duration)
    step = timedelta(minutes=doctor["slot_step"])
    buffer = timedelta(minutes=doctor["buffer_min"])
    result = {}
    day = first
    while day <= last:
        key = day.isoformat()
        intervals = overrides[key] if key in overrides else weekly.get(day.weekday(), [])
        times = []
        for start, end in sorted(intervals):
            cursor = datetime.combine(day, time.fromisoformat(start))
            closing = datetime.combine(day, time.fromisoformat(end))
            while cursor + length <= closing:
                free = all(
                    cursor >= b_end + buffer or cursor + length + buffer <= b_start
                    for b_start, b_end in busy
                )
                if cursor >= earliest and free:
                    times.append(cursor.strftime("%H:%M"))
                cursor += step
        if times:
            result[key] = times
        day += timedelta(days=1)
    return result


def is_available(conn, doctor, duration, start, now=None, exclude_booking=None):
    day = start.date()
    slots = available_slots(conn, doctor, duration, day, day, now, exclude_booking)
    return start.strftime("%H:%M") in slots.get(day.isoformat(), [])
