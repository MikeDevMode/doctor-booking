import sys
import threading
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import app as app_module  # noqa: E402
from db import connect, transaction  # noqa: E402

NOW = datetime(2030, 1, 7, 7, 0)  # thứ Hai, 07:00
PATIENT = dict(name="Người Thử", email="thu@example.com", phone="0901 234 567", reason="Đau đầu")


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    clock = {"now": NOW}
    monkeypatch.setattr(app_module, "HASH_METHOD", "pbkdf2:sha256:1000")  # băm nhanh cho test
    monkeypatch.setattr(app_module, "now_vn", lambda: clock["now"])
    monkeypatch.setattr("scheduling.now_vn", lambda: clock["now"])
    application = app_module.create_app({"DATABASE": str(tmp_path / "t.db"), "SECRET_KEY": "test", "TESTING": True})
    conn = connect(application.config["DATABASE"])
    with transaction(conn):
        app_module.create_doctor(conn, "BS. Đỗ An", "a@example.com", "mat-khau-1", "Nhi khoa")
        app_module.create_doctor(conn, "BS. Lê Bình", "b@example.com", "mat-khau-2", "Mắt")

    class Ctx:
        db, now = conn, clock

        def client(self):
            return application.test_client()

        def post(self, client, url, follow=False, **data):
            client.get("/")
            with client.session_transaction() as s:
                data.setdefault("csrf", s["csrf"])
            return client.post(url, data=data, follow_redirects=follow)

        def login(self, email="a@example.com", password="mat-khau-1"):
            client = self.client()
            assert self.post(client, "/dang-nhap", email=email, password=password).status_code == 302
            return client

        def book(self, start, client=None, **extra):
            return self.post(client or self.client(), "/bs/bs-do-an/1", start=start, **{**PATIENT, **extra})

        def slots(self, day, query=""):
            data = self.client().get("/api/slots/1?month=%s%s" % (day[:7], query)).get_json()
            return data["slots"].get(day, [])

    yield Ctx()
    conn.close()


def token_of(response):
    assert response.status_code == 302, response.get_data(as_text=True)
    return response.headers["Location"].rsplit("/", 1)[1]


def test_slots_follow_hours_notice_and_horizon(ctx):
    assert ctx.slots("2030-01-07")[0] == "09:00"  # đặt trước ít nhất 2 giờ
    tuesday = ctx.slots("2030-01-08")
    assert tuesday[0] == "08:00" and "11:30" in tuesday and "12:00" not in tuesday and tuesday[-1] == "16:30"
    assert ctx.slots("2030-01-12") == []  # thứ Bảy
    assert ctx.slots("2030-03-08") and not ctx.slots("2030-03-11")  # tối đa 60 ngày


def test_booking_blocks_slot_across_services(ctx):
    ctx.db.execute("INSERT INTO services (doctor_id, name, duration) VALUES (1, 'Dài', 60)")
    token_of(ctx.book("2030-01-08T09:00"))
    assert "09:00" not in ctx.slots("2030-01-08")
    long_slots = ctx.client().get("/api/slots/3?month=2030-01").get_json()["slots"]["2030-01-08"]
    assert "08:00" in long_slots and "08:30" not in long_slots and "09:30" in long_slots
    assert ctx.book("2030-01-08T09:00").status_code == 422


@pytest.mark.parametrize("start", ["2030-01-08T09:10", "2030-01-12T09:00", "2030-01-06T09:00", "2031-01-07T09:00", "x", ""])
def test_rejects_times_not_offered(ctx, start):
    assert ctx.book(start).status_code == 422
    assert ctx.db.execute("SELECT COUNT(*) FROM bookings").fetchone()[0] == 0


def test_invalid_details_keep_time_and_input(ctx):
    page = ctx.book("2030-01-08T09:00", phone="abc")
    html = page.get_data(as_text=True)
    assert page.status_code == 422 and 'data-start="2030-01-08T09:00"' in html and "Người Thử" in html


def test_simultaneous_bookings_only_one_wins(ctx):
    codes, barrier = [], threading.Barrier(8)

    def attempt():
        client = ctx.client()
        client.get("/")
        with client.session_transaction() as s:
            csrf = s["csrf"]
        barrier.wait()
        codes.append(client.post("/bs/bs-do-an/1", data={**PATIENT, "csrf": csrf, "start": "2030-01-08T09:00"}).status_code)
    threads = [threading.Thread(target=attempt) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(codes) == [302] + [422] * 7


def test_buffer(ctx):
    ctx.db.execute("UPDATE doctors SET buffer_min=15 WHERE id=1")
    token_of(ctx.book("2030-01-08T09:00"))
    slots = ctx.slots("2030-01-08")
    assert "08:30" not in slots and "09:30" not in slots and "08:00" in slots and "10:00" in slots


def test_cancel_frees_slot(ctx):
    token = token_of(ctx.book("2030-01-08T09:00"))
    ctx.post(ctx.client(), "/lich-hen/%s/huy" % token, reason="Bận")
    assert "09:00" in ctx.slots("2030-01-08")
    assert "đã bị hủy" in ctx.client().get("/lich-hen/" + token).get_data(as_text=True)


def test_reschedule_moves_same_booking(ctx):
    token = token_of(ctx.book("2030-01-08T09:00"))
    ctx.db.execute("UPDATE services SET active=0, duration=60 WHERE id=1")  # vẫn đổi được, giữ thời lượng cũ
    url = "/bs/bs-do-an/1"
    assert token_of(ctx.post(ctx.client(), url, start="2030-01-09T10:00", **{"doi-lich": token})) == token
    rows = ctx.db.execute("SELECT start, end, status FROM bookings").fetchall()
    assert [tuple(r) for r in rows] == [("2030-01-09T10:00", "2030-01-09T10:30", "confirmed")]


def test_past_booking_is_locked(ctx):
    token = token_of(ctx.book("2030-01-08T09:00"))
    ctx.now["now"] = datetime(2030, 1, 8, 9, 5)
    assert ctx.post(ctx.client(), "/lich-hen/%s/huy" % token).status_code == 400
    assert ctx.client().get("/bs/bs-do-an/1?doi-lich=" + token).status_code == 400


def test_doctor_updates_weekly_hours(ctx):
    doctor = ctx.login()
    ctx.post(doctor, "/quan-ly/lich-lam-viec", start_1=["18:00", "08:00"], end_1=["19:00", "09:00"])
    assert ctx.slots("2030-01-08") == ["08:00", "08:30", "18:00", "18:30"]
    assert ctx.slots("2030-01-09") == []
    bad = ctx.post(doctor, "/quan-ly/lich-lam-viec", start_1=["08:00", "09:00"], end_1=["10:00", "11:00"])
    assert bad.status_code == 422 and len(ctx.slots("2030-01-08")) == 4


def test_date_overrides(ctx):
    doctor = ctx.login()
    token_of(ctx.book("2030-01-08T09:00"))
    page = ctx.post(doctor, "/quan-ly/ngay-ngoai-le", follow=True, date="2030-01-08", kind="off")
    assert "1 lịch hẹn" in page.get_data(as_text=True)
    assert ctx.slots("2030-01-08") == []
    ctx.post(doctor, "/quan-ly/ngay-ngoai-le", date="2030-01-12", kind="custom", start="08:00", end="09:00")
    assert ctx.slots("2030-01-12") == ["08:00", "08:30"]
    ctx.post(doctor, "/quan-ly/ngay-ngoai-le/2030-01-08/xoa")
    assert "08:00" in ctx.slots("2030-01-08")


def test_doctors_are_isolated(ctx):
    token_of(ctx.book("2030-01-08T09:00"))
    other = ctx.login("b@example.com", "mat-khau-2")
    assert "Người Thử" not in other.get("/quan-ly").get_data(as_text=True)
    ctx.post(other, "/quan-ly/lich-hen/1/huy")
    ctx.post(other, "/quan-ly/dich-vu/1/delete")
    assert other.get("/quan-ly/dich-vu/1").status_code == 404
    assert ctx.db.execute("SELECT status FROM bookings").fetchone()[0] == "confirmed"
    assert ctx.db.execute("SELECT deleted FROM services WHERE id=1").fetchone()[0] == 0


def test_auth_and_csrf(ctx):
    for path in ("", "/dich-vu", "/dich-vu/moi", "/lich-lam-viec", "/ho-so"):
        assert ctx.client().get("/quan-ly" + path).status_code == 302
    assert ctx.post(ctx.client(), "/dang-nhap", email="a@example.com", password="sai").status_code == 422
    assert ctx.book("2030-01-08T09:00", csrf="sai").status_code == 400


def test_doctor_pages_and_registration(ctx):
    client = ctx.client()
    data = dict(name="BS. Đỗ An", email="moi@example.com", password="mat-khau-3", specialty="Mắt")
    assert ctx.post(client, "/dang-ky", **data).status_code == 302
    assert ctx.db.execute("SELECT slug FROM doctors WHERE id=3").fetchone()[0] == "bs-do-an-2"
    assert ctx.post(ctx.client(), "/dang-ky", **data).status_code == 422
    for path in ("?tab=sap-toi", "?tab=da-qua", "?tab=da-huy", "/dich-vu", "/dich-vu/moi", "/dich-vu/3", "/lich-lam-viec", "/ho-so"):
        assert client.get("/quan-ly" + path).status_code == 200, path
    ctx.post(client, "/quan-ly/dich-vu/moi", name="Đo mắt", duration=45, color="#0099ff")
    assert "Đo mắt" in client.get("/bs/bs-do-an-2").get_data(as_text=True)


def test_ics_uses_utc_and_escapes(ctx):
    token = token_of(ctx.book("2030-01-08T09:00"))
    ctx.db.execute("UPDATE bookings SET location='Phòng 1, tầng 2'")
    ics = ctx.client().get("/lich-hen/%s/lich.ics" % token).get_data(as_text=True)
    assert "DTSTART:20300108T020000Z" in ics and "Phòng 1\\, tầng 2" in ics


def test_search_ignores_accents_and_output_is_escaped(ctx):
    assert "BS. Đỗ An" in ctx.client().get("/?q=do an").get_data(as_text=True)
    token = token_of(ctx.book("2030-01-08T09:00", name="<script>x</script>"))
    assert "<script>x" not in ctx.client().get("/lich-hen/" + token).get_data(as_text=True)
