import calendar
import os
import re
import secrets
import sqlite3
import unicodedata
from collections import defaultdict
from datetime import date, timedelta
from functools import wraps
from pathlib import Path

from flask import (Flask, Response, abort, flash, g, jsonify, redirect,
                   render_template, request, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

import db as database
from scheduling import FMT, available_slots, is_available, now_vn, parse

WEEKDAYS = ["Thứ Hai", "Thứ Ba", "Thứ Tư", "Thứ Năm", "Thứ Sáu", "Thứ Bảy", "Chủ nhật"]
SPECIALTIES = ["Nội tổng quát", "Nhi khoa", "Da liễu", "Tim mạch", "Răng hàm mặt", "Mắt",
               "Tai mũi họng", "Sản phụ khoa", "Cơ xương khớp", "Thần kinh", "Tâm lý", "Khác"]
COLORS = ["#8247f5", "#0099ff", "#0ae8f0", "#17e885", "#ffa600", "#ff4f00", "#e55cff"]
DURATIONS = [15, 20, 30, 45, 60, 90, 120]
SETTING_CHOICES = {
    "slot_step": [15, 20, 30, 60],
    "buffer_min": [0, 5, 10, 15, 30],
    "notice_hours": [0, 1, 2, 4, 12, 24, 48],
    "horizon_days": [14, 30, 60, 90, 180],
}
TIME_OPTIONS = ["%02d:%02d" % (h, m) for h in range(24) for m in (0, 15, 30, 45)]
HASH_METHOD = "pbkdf2:sha256"  # Python hệ thống trên macOS không có scrypt
EMAIL_RE = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
PHONE_RE = re.compile(r"\+?\d{9,15}")


def slugify(text):
    text = text.lower().replace("đ", "d")
    text = unicodedata.normalize("NFD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-") or "bac-si"


def load_secret(folder):
    """Khóa ký phiên đăng nhập: lấy từ SECRET_KEY, hoặc sinh một lần rồi lưu trong instance/."""
    if os.environ.get("SECRET_KEY"):
        return os.environ["SECRET_KEY"]
    path = Path(folder) / "secret_key"
    if not path.exists():
        path.touch(mode=0o600)
        path.write_text(secrets.token_hex(32))
    return path.read_text()


def create_doctor(conn, name, email, password, specialty, clinic="", bio=""):
    """Tạo bác sĩ kèm giờ làm việc và một dịch vụ mặc định."""
    base = slug = slugify(name)
    n = 2
    while conn.execute("SELECT 1 FROM doctors WHERE slug=?", (slug,)).fetchone():
        slug, n = "%s-%d" % (base, n), n + 1
    doctor_id = conn.execute(
        "INSERT INTO doctors (name, slug, email, password_hash, specialty, clinic, bio) VALUES (?,?,?,?,?,?,?)",
        (name, slug, email, generate_password_hash(password, method=HASH_METHOD), specialty, clinic, bio),
    ).lastrowid
    for weekday in range(5):
        for start, end in (("08:00", "12:00"), ("13:30", "17:00")):
            conn.execute("INSERT INTO weekly_hours (doctor_id, weekday, start, end) VALUES (?,?,?,?)",
                         (doctor_id, weekday, start, end))
    conn.execute("INSERT INTO services (doctor_id, name, duration, location) VALUES (?,?,?,?)",
                 (doctor_id, "Khám tổng quát", 30, clinic or "Tại phòng khám"))
    return doctor_id


def create_app(config=None):
    # Cố định đường dẫn để dữ liệu không phụ thuộc vào thư mục đang đứng khi chạy.
    app = Flask(__name__, instance_path=str(Path(__file__).resolve().parent / "instance"))
    os.makedirs(app.instance_path, exist_ok=True)
    app.config.update(DATABASE=os.path.join(app.instance_path, "booking.db"),
                      SESSION_COOKIE_SAMESITE="Lax", MAX_CONTENT_LENGTH=256 * 1024)
    app.config.update(config or {})
    if not app.config.get("SECRET_KEY"):
        app.config["SECRET_KEY"] = load_secret(app.instance_path)
    conn = database.connect(app.config["DATABASE"])
    conn.executescript(database.SCHEMA)
    conn.close()

    # ---------- Hạ tầng ----------
    def get_db():
        if "db" not in g:
            g.db = database.connect(app.config["DATABASE"])
        return g.db

    def one(sql, *args):
        return get_db().execute(sql, args).fetchone()

    def rows(sql, *args):
        return get_db().execute(sql, args).fetchall()

    def one_or_404(sql, *args):
        return one(sql, *args) or abort(404)

    @app.teardown_appcontext
    def close_db(_):
        if "db" in g:
            g.pop("db").close()

    @app.before_request
    def prepare():
        g.doctor = one("SELECT * FROM doctors WHERE id=?", session["doctor_id"]) if "doctor_id" in session else None
        session.setdefault("csrf", secrets.token_hex(16))
        if request.method == "POST" and not secrets.compare_digest(
                request.form.get("csrf", "").encode(), session["csrf"].encode()):
            abort(400, "Phiên làm việc đã hết hạn. Hãy tải lại trang và thử lại.")

    @app.context_processor
    def shared():
        return dict(csrf=session.get("csrf", ""), me=g.get("doctor"), WEEKDAYS=WEEKDAYS, TIME_OPTIONS=TIME_OPTIONS)

    @app.template_filter("vndate")
    def vndate(value):
        d = date.fromisoformat(value[:10])
        return "%s, %d tháng %d, %d" % (WEEKDAYS[d.weekday()], d.day, d.month, d.year)

    @app.template_filter("initials")
    def initials(name):
        words = [w for w in name.split() if w.lower().rstrip(".") not in ("bs", "ths", "ts", "pgs", "gs")]
        return "".join(w[0] for w in words[-2:]).upper() or "BS"

    @app.errorhandler(400)
    @app.errorhandler(404)
    def show_error(err):
        message = "Không tìm thấy trang bạn cần." if err.code == 404 else err.description
        return render_template("error.html", code=err.code, message=message), err.code

    def login_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if not g.doctor:
                return redirect(url_for("login"))
            return view(*args, **kwargs)
        return wrapped

    def field(name, limit=200):
        return request.form.get(name, "").strip()[:limit]

    def valid_date(value):
        try:
            return date.fromisoformat(value)
        except ValueError:
            return None

    # ---------- Bệnh nhân ----------
    @app.get("/")
    def home():
        q, specialty = request.args.get("q", "").strip(), request.args.get("chuyen-khoa", "")
        doctors = rows("SELECT * FROM doctors d WHERE EXISTS (SELECT 1 FROM services s WHERE s.doctor_id=d.id"
                       " AND s.active=1 AND s.deleted=0) ORDER BY name")
        specialties = sorted({d["specialty"] for d in doctors})
        if specialty:
            doctors = [d for d in doctors if d["specialty"] == specialty]
        if q:
            needle = slugify(q)
            doctors = [d for d in doctors if needle in slugify("%s %s %s" % (d["name"], d["specialty"], d["clinic"]))]
        return render_template("home.html", doctors=doctors, specialties=specialties, q=q, specialty=specialty)

    @app.get("/bs/<slug>")
    def doctor_page(slug):
        doctor = one_or_404("SELECT * FROM doctors WHERE slug=?", slug)
        services = rows("SELECT * FROM services WHERE doctor_id=? AND active=1 AND deleted=0 ORDER BY duration, id",
                        doctor["id"])
        return render_template("doctor.html", doctor=doctor, services=services)

    def booking_context(service_id, token):
        """Dịch vụ đang đặt, và lịch hẹn cũ nếu đang đổi lịch (dịch vụ khi đó có thể đã bị tắt)."""
        service = one_or_404("SELECT * FROM services WHERE id=?", service_id)
        old, duration = None, service["duration"]
        if token:
            old = one_or_404("SELECT * FROM bookings WHERE token=? AND service_id=? AND status='confirmed'",
                             token, service_id)
            if parse(old["start"]) <= now_vn():
                abort(400, "Lịch hẹn đã diễn ra nên không thể đổi.")
            duration = int((parse(old["end"]) - parse(old["start"])).total_seconds() // 60)
        elif not service["active"] or service["deleted"]:
            abort(404)
        doctor = one("SELECT * FROM doctors WHERE id=?", service["doctor_id"])
        return doctor, service, old, duration

    @app.get("/api/slots/<int:service_id>")
    def api_slots(service_id):
        doctor, _, old, duration = booking_context(service_id, request.args.get("doi-lich"))
        first = valid_date(request.args.get("month", "") + "-01")
        if not first:
            return jsonify(error="Tháng không hợp lệ"), 400
        last = first.replace(day=calendar.monthrange(first.year, first.month)[1])
        slots = available_slots(get_db(), doctor, duration, first, last, exclude_booking=old["id"] if old else None)
        return jsonify(slots=slots)

    @app.route("/bs/<slug>/<int:service_id>", methods=["GET", "POST"])
    def book(slug, service_id):
        token = request.values.get("doi-lich")
        doctor, service, old, duration = booking_context(service_id, token)
        if doctor["slug"] != slug:
            abort(404)
        errors, keep_start = [], ""
        if request.method == "POST":
            try:
                start = parse(field("start"))
            except ValueError:
                start = None
                errors.append("Hãy chọn ngày và giờ khám.")
            name, email, phone = field("name"), field("email"), re.sub(r"[\s.\-()]", "", field("phone"))
            if not old:
                if not name:
                    errors.append("Hãy nhập họ tên.")
                if not EMAIL_RE.fullmatch(email):
                    errors.append("Email chưa đúng định dạng.")
                if not PHONE_RE.fullmatch(phone):
                    errors.append("Số điện thoại chưa đúng (9–15 chữ số).")
            if not errors:
                end = (start + timedelta(minutes=duration)).strftime(FMT)
                with database.transaction(get_db()) as conn:
                    free = is_available(conn, doctor, duration, start, exclude_booking=old["id"] if old else None)
                    if free and old:
                        changed = conn.execute(
                            "UPDATE bookings SET start=?, end=? WHERE id=? AND status='confirmed'",
                            (start.strftime(FMT), end, old["id"])).rowcount
                        if not changed:
                            abort(400, "Lịch hẹn này vừa bị hủy nên không thể đổi.")
                    elif free:
                        token = secrets.token_urlsafe(16)
                        conn.execute(
                            "INSERT INTO bookings (token, doctor_id, service_id, service_name, location, start, end,"
                            " patient_name, patient_email, patient_phone, reason, created_at)"
                            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                            (token, doctor["id"], service["id"], service["name"], service["location"],
                             start.strftime(FMT), end, name, email, phone, field("reason", 1000),
                             now_vn().strftime(FMT)))
                if free:
                    if old:
                        flash("Đã đổi lịch hẹn sang giờ mới.", "ok")
                    return redirect(url_for("booking_detail", token=token))
                errors.append("Khung giờ này vừa có người đặt hoặc không còn trống. Hãy chọn giờ khác.")
            elif start:
                keep_start = start.strftime(FMT)
        today = now_vn().date()
        return render_template("book.html", doctor=doctor, service=service, old=old, duration=duration, errors=errors,
                               keep_start=keep_start, today=today.isoformat(),
                               last_day=(today + timedelta(days=doctor["horizon_days"])).isoformat()), \
            422 if errors else 200

    def get_booking(token):
        return one_or_404(
            "SELECT b.*, d.name doctor_name, d.slug, d.clinic, d.specialty FROM bookings b"
            " JOIN doctors d ON d.id=b.doctor_id WHERE token=?", token)

    @app.get("/lich-hen/<token>")
    def booking_detail(token):
        b = get_booking(token)
        return render_template("booking.html", b=b, upcoming=parse(b["start"]) > now_vn())

    @app.post("/lich-hen/<token>/huy")
    def patient_cancel(token):
        b = get_booking(token)
        if parse(b["start"]) <= now_vn():
            abort(400, "Lịch hẹn đã diễn ra nên không thể hủy.")
        get_db().execute("UPDATE bookings SET status='cancelled', cancelled_by='patient', cancel_reason=?"
                         " WHERE id=? AND status='confirmed'", (field("reason", 500), b["id"]))
        return redirect(url_for("booking_detail", token=token))

    @app.get("/lich-hen/<token>/lich.ics")
    def booking_ics(token):
        b = get_booking(token)

        def esc(text):
            return re.sub(r"([\\;,])", r"\\\1", text).replace("\r", "").replace("\n", "\\n")

        def utc(value):
            return (parse(value) - timedelta(hours=7)).strftime("%Y%m%dT%H%M00Z")
        lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//LichKham//VI", "BEGIN:VEVENT",
                 "UID:%s@lichkham" % b["token"], "DTSTAMP:" + utc(b["created_at"]),
                 "DTSTART:" + utc(b["start"]), "DTEND:" + utc(b["end"]),
                 "SUMMARY:" + esc("%s - %s" % (b["service_name"], b["doctor_name"])),
                 "LOCATION:" + esc(b["location"]),
                 "STATUS:" + ("CONFIRMED" if b["status"] == "confirmed" else "CANCELLED"),
                 "END:VEVENT", "END:VCALENDAR", ""]
        return Response("\r\n".join(lines), mimetype="text/calendar",
                        headers={"Content-Disposition": "attachment; filename=lich-kham.ics"})

    # ---------- Tài khoản bác sĩ ----------
    @app.route("/dang-ky", methods=["GET", "POST"])
    def register():
        errors = []
        if request.method == "POST":
            name, email, password = field("name"), field("email").lower(), request.form.get("password", "")
            if not name:
                errors.append("Hãy nhập họ tên.")
            if not EMAIL_RE.fullmatch(email):
                errors.append("Email chưa đúng định dạng.")
            if len(password) < 8:
                errors.append("Mật khẩu cần ít nhất 8 ký tự.")
            if field("specialty") not in SPECIALTIES:
                errors.append("Hãy chọn chuyên khoa.")
            if not errors:
                try:
                    with database.transaction(get_db()) as conn:
                        doctor_id = create_doctor(conn, name, email, password, field("specialty"), field("clinic"))
                except sqlite3.IntegrityError:
                    errors.append("Email này đã được đăng ký.")
                else:
                    session.clear()
                    session["doctor_id"] = doctor_id
                    flash("Chào mừng! Hãy kiểm tra giờ làm việc trước khi chia sẻ link đặt lịch.", "ok")
                    return redirect(url_for("availability"))
        return render_template("register.html", errors=errors, SPECIALTIES=SPECIALTIES), 422 if errors else 200

    @app.route("/dang-nhap", methods=["GET", "POST"])
    def login():
        errors = []
        if request.method == "POST":
            doctor = one("SELECT * FROM doctors WHERE email=?", field("email").lower())
            if doctor and check_password_hash(doctor["password_hash"], request.form.get("password", "")):
                session.clear()
                session["doctor_id"] = doctor["id"]
                return redirect(url_for("meetings"))
            errors.append("Email hoặc mật khẩu không đúng.")
        return render_template("login.html", errors=errors), 422 if errors else 200

    @app.post("/dang-xuat")
    def logout():
        session.clear()
        return redirect(url_for("home"))

    # ---------- Trang quản lý của bác sĩ ----------
    @app.get("/quan-ly")
    @login_required
    def meetings():
        tab = request.args.get("tab", "sap-toi")
        now = now_vn().strftime(FMT)
        conditions = {
            "sap-toi": ("status='confirmed' AND end > ?", "ASC"),
            "da-qua": ("status='confirmed' AND end <= ?", "DESC"),
            "da-huy": ("status='cancelled' AND ? IS NOT NULL", "DESC"),
        }
        if tab not in conditions:
            abort(404)
        counts = {k: one("SELECT COUNT(*) FROM bookings WHERE doctor_id=? AND " + c[0], g.doctor["id"], now)[0]
                  for k, c in conditions.items()}
        where, order = conditions[tab]
        days = defaultdict(list)
        for b in rows("SELECT b.*, s.color FROM bookings b JOIN services s ON s.id=b.service_id"
                      " WHERE b.doctor_id=? AND " + where + " ORDER BY start " + order + " LIMIT 200",
                      g.doctor["id"], now):
            days[b["start"][:10]].append(b)
        return render_template("meetings.html", tab=tab, days=days, counts=counts, now=now)

    @app.post("/quan-ly/lich-hen/<int:booking_id>/huy")
    @login_required
    def doctor_cancel(booking_id):
        done = get_db().execute(
            "UPDATE bookings SET status='cancelled', cancelled_by='doctor', cancel_reason=?"
            " WHERE id=? AND doctor_id=? AND status='confirmed' AND start > ?",
            (field("reason", 500), booking_id, g.doctor["id"], now_vn().strftime(FMT))).rowcount
        if done:
            flash("Đã hủy lịch hẹn. App chưa gửi email, hãy gọi báo cho bệnh nhân.", "ok")
        else:
            flash("Không thể hủy lịch hẹn này.", "error")
        return redirect(url_for("meetings"))

    @app.get("/quan-ly/dich-vu")
    @login_required
    def services():
        return render_template("services.html", services=rows(
            "SELECT * FROM services WHERE doctor_id=? AND deleted=0 ORDER BY id", g.doctor["id"]))

    @app.route("/quan-ly/dich-vu/moi", methods=["GET", "POST"], defaults={"service_id": None})
    @app.route("/quan-ly/dich-vu/<int:service_id>", methods=["GET", "POST"])
    @login_required
    def edit_service(service_id):
        service = one_or_404("SELECT * FROM services WHERE id=? AND doctor_id=? AND deleted=0",
                             service_id, g.doctor["id"]) if service_id else None
        errors = []
        if request.method == "POST":
            duration = request.form.get("duration", 0, type=int)
            color = field("color")
            if not field("name"):
                errors.append("Hãy nhập tên dịch vụ.")
            if duration not in DURATIONS:
                errors.append("Thời lượng không hợp lệ.")
            if color not in COLORS:
                color = COLORS[0]
            if not errors:
                values = (field("name"), duration, field("location"), field("description", 1000), color)
                if service:
                    get_db().execute("UPDATE services SET name=?, duration=?, location=?, description=?, color=?"
                                     " WHERE id=?", values + (service_id,))
                else:
                    get_db().execute("INSERT INTO services (name, duration, location, description, color, doctor_id)"
                                     " VALUES (?,?,?,?,?,?)", values + (g.doctor["id"],))
                flash("Đã lưu dịch vụ.", "ok")
                return redirect(url_for("services"))
        values = request.form if errors else (service or {"duration": 30, "color": COLORS[0]})
        return render_template("service_form.html", service=service, v=values, errors=errors,
                               DURATIONS=DURATIONS, COLORS=COLORS), 422 if errors else 200

    @app.post("/quan-ly/dich-vu/<int:service_id>/<any(toggle, delete):action>")
    @login_required
    def service_action(service_id, action):
        change = "active = 1 - active" if action == "toggle" else "deleted = 1"
        get_db().execute("UPDATE services SET " + change + " WHERE id=? AND doctor_id=?",
                         (service_id, g.doctor["id"]))
        if action == "delete":
            flash("Đã xóa dịch vụ. Các lịch hẹn đã đặt vẫn được giữ.", "ok")
        return redirect(url_for("services"))

    def read_intervals(start_key, end_key):
        """Đọc và kiểm tra các khoảng giờ từ form. Trả về (danh sách, lỗi)."""
        items = list(zip(request.form.getlist(start_key), request.form.getlist(end_key)))
        if any(s not in TIME_OPTIONS or e not in TIME_OPTIONS or s >= e for s, e in items):
            return items, "giờ kết thúc phải sau giờ bắt đầu"
        ordered = sorted(items)
        if any(a[1] > b[0] for a, b in zip(ordered, ordered[1:])):
            return items, "các khoảng giờ bị chồng lên nhau"
        return ordered, None

    @app.route("/quan-ly/lich-lam-viec", methods=["GET", "POST"])
    @login_required
    def availability():
        errors, hours = [], {i: [] for i in range(7)}
        if request.method == "POST":
            for i in range(7):
                hours[i], problem = read_intervals("start_%d" % i, "end_%d" % i)
                if problem:
                    errors.append("%s: %s." % (WEEKDAYS[i], problem))
            if not errors:
                with database.transaction(get_db()) as conn:
                    conn.execute("DELETE FROM weekly_hours WHERE doctor_id=?", (g.doctor["id"],))
                    conn.executemany("INSERT INTO weekly_hours (doctor_id, weekday, start, end) VALUES (?,?,?,?)",
                                     [(g.doctor["id"], i, s, e) for i in hours for s, e in hours[i]])
                flash("Đã cập nhật giờ làm việc hằng tuần.", "ok")
                return redirect(url_for("availability"))
        else:
            for r in rows("SELECT * FROM weekly_hours WHERE doctor_id=? ORDER BY start", g.doctor["id"]):
                hours[r["weekday"]].append((r["start"], r["end"]))
        today = now_vn().date()
        special = defaultdict(list)
        for r in rows("SELECT * FROM overrides WHERE doctor_id=? AND date>=? ORDER BY date, start",
                      g.doctor["id"], today.isoformat()):
            special[r["date"]].append(r)
        return render_template("availability.html", hours=hours, special=special, errors=errors,
                               today=today.isoformat(), choices=SETTING_CHOICES), 422 if errors else 200

    @app.post("/quan-ly/ngay-ngoai-le")
    @login_required
    def add_override():
        day = valid_date(field("date"))
        intervals, problem = ([], None) if field("kind") == "off" else read_intervals("start", "end")
        if not day or day < now_vn().date():
            problem = "hãy chọn một ngày từ hôm nay trở đi"
        elif field("kind") != "off" and not intervals:
            problem = "hãy thêm ít nhất một khoảng giờ"
        if problem:
            flash("Chưa lưu được: %s." % problem, "error")
            return redirect(url_for("availability"))
        key = day.isoformat()
        with database.transaction(get_db()) as conn:
            conn.execute("DELETE FROM overrides WHERE doctor_id=? AND date=?", (g.doctor["id"], key))
            conn.executemany("INSERT INTO overrides (doctor_id, date, start, end) VALUES (?,?,?,?)",
                             [(g.doctor["id"], key, s, e) for s, e in intervals or [(None, None)]])
        flash("Đã lưu lịch riêng cho %s." % vndate(key), "ok")
        outside = sum(
            not any(s <= b["start"][11:] and b["end"][11:] <= e for s, e in intervals)
            for b in rows("SELECT start, end FROM bookings WHERE doctor_id=? AND status='confirmed'"
                          " AND substr(start,1,10)=?", g.doctor["id"], key))
        if outside:
            flash("Ngày này có %d lịch hẹn đã đặt nằm ngoài giờ mới. Các lịch đó vẫn giữ nguyên, "
                  "hãy xem ở mục Lịch hẹn." % outside, "error")
        return redirect(url_for("availability"))

    @app.post("/quan-ly/ngay-ngoai-le/<day>/xoa")
    @login_required
    def delete_override(day):
        get_db().execute("DELETE FROM overrides WHERE doctor_id=? AND date=?", (g.doctor["id"], day))
        flash("Đã bỏ lịch riêng, ngày này trở lại giờ hằng tuần.", "ok")
        return redirect(url_for("availability"))

    @app.post("/quan-ly/quy-tac")
    @login_required
    def save_settings():
        values = [request.form.get(k, type=int) for k in SETTING_CHOICES]
        if any(v not in allowed for v, allowed in zip(values, SETTING_CHOICES.values())):
            abort(400, "Giá trị cài đặt không hợp lệ.")
        get_db().execute("UPDATE doctors SET slot_step=?, buffer_min=?, notice_hours=?, horizon_days=? WHERE id=?",
                         (*values, g.doctor["id"]))
        flash("Đã lưu quy tắc đặt lịch.", "ok")
        return redirect(url_for("availability"))

    @app.route("/quan-ly/ho-so", methods=["GET", "POST"])
    @login_required
    def profile():
        if request.method == "POST":
            if field("name") and field("specialty") in SPECIALTIES:
                get_db().execute("UPDATE doctors SET name=?, specialty=?, clinic=?, bio=? WHERE id=?",
                                 (field("name"), field("specialty"), field("clinic"), field("bio", 1000),
                                  g.doctor["id"]))
                flash("Đã lưu hồ sơ.", "ok")
            else:
                flash("Hãy nhập họ tên và chọn chuyên khoa.", "error")
            return redirect(url_for("profile"))
        return render_template("profile.html", SPECIALTIES=SPECIALTIES)

    return app


if __name__ == "__main__":
    create_app().run(host="127.0.0.1", port=int(os.environ.get("PORT", 5050)))
