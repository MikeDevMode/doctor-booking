"""Kết nối SQLite và lược đồ dữ liệu. Mọi thời gian lưu theo giờ Việt Nam: 'YYYY-MM-DDTHH:MM'."""
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS doctors (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    slug TEXT NOT NULL UNIQUE,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    specialty TEXT NOT NULL,
    clinic TEXT NOT NULL DEFAULT '',
    bio TEXT NOT NULL DEFAULT '',
    slot_step INTEGER NOT NULL DEFAULT 30,     -- khoảng cách giữa các giờ bắt đầu (phút)
    buffer_min INTEGER NOT NULL DEFAULT 0,     -- thời gian nghỉ giữa hai lịch hẹn (phút)
    notice_hours INTEGER NOT NULL DEFAULT 2,   -- phải đặt trước ít nhất bao nhiêu giờ
    horizon_days INTEGER NOT NULL DEFAULT 60   -- cho đặt trước tối đa bao nhiêu ngày
);
CREATE TABLE IF NOT EXISTS services (
    id INTEGER PRIMARY KEY,
    doctor_id INTEGER NOT NULL REFERENCES doctors(id),
    name TEXT NOT NULL,
    duration INTEGER NOT NULL,
    location TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    color TEXT NOT NULL DEFAULT '#8247f5',
    active INTEGER NOT NULL DEFAULT 1,
    deleted INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS weekly_hours (
    id INTEGER PRIMARY KEY,
    doctor_id INTEGER NOT NULL REFERENCES doctors(id),
    weekday INTEGER NOT NULL,                  -- 0 = thứ Hai ... 6 = Chủ nhật
    start TEXT NOT NULL,
    end TEXT NOT NULL
);
-- Ngày ngoại lệ thay thế hoàn toàn giờ hằng tuần. start/end NULL = nghỉ cả ngày.
CREATE TABLE IF NOT EXISTS overrides (
    id INTEGER PRIMARY KEY,
    doctor_id INTEGER NOT NULL REFERENCES doctors(id),
    date TEXT NOT NULL,
    start TEXT,
    end TEXT
);
CREATE TABLE IF NOT EXISTS bookings (
    id INTEGER PRIMARY KEY,
    token TEXT NOT NULL UNIQUE,
    doctor_id INTEGER NOT NULL REFERENCES doctors(id),
    service_id INTEGER NOT NULL REFERENCES services(id),
    service_name TEXT NOT NULL,                -- chụp lại tại lúc đặt
    location TEXT NOT NULL DEFAULT '',
    start TEXT NOT NULL,
    end TEXT NOT NULL,
    patient_name TEXT NOT NULL,
    patient_email TEXT NOT NULL,
    patient_phone TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'confirmed',  -- confirmed | cancelled
    cancelled_by TEXT,                         -- doctor | patient
    cancel_reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_bookings ON bookings(doctor_id, status, start);
CREATE INDEX IF NOT EXISTS idx_hours ON weekly_hours(doctor_id, weekday);
CREATE INDEX IF NOT EXISTS idx_overrides ON overrides(doctor_id, date);
"""


def connect(path):
    # isolation_level=None: tự quản lý transaction bằng BEGIN/COMMIT.
    conn = sqlite3.connect(path, isolation_level=None, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


class transaction:
    """BEGIN IMMEDIATE giữ khóa ghi ngay từ đầu, nên kiểm tra rồi ghi là một bước không thể chen ngang."""

    def __init__(self, conn):
        self.conn = conn

    def __enter__(self):
        self.conn.execute("BEGIN IMMEDIATE")
        return self.conn

    def __exit__(self, exc_type, *_):
        self.conn.execute("ROLLBACK" if exc_type else "COMMIT")
