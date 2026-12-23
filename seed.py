"""Tạo dữ liệu mẫu (bác sĩ hư cấu). Chạy: python seed.py"""
from app import create_app, create_doctor
from db import connect, transaction

DEMO_PASSWORD = "demo-bacsi-123"  # chỉ dùng cho dữ liệu mẫu trên máy cá nhân
DOCTORS = [
    ("BS. Nguyễn Minh An", "an@example.com", "Nội tổng quát", "Phòng khám Mẫu Quận 1",
     "Khám và theo dõi sức khỏe tổng quát cho người lớn.",
     [("Tư vấn trực tuyến", 15, "Gọi video", "#0099ff"), ("Tái khám", 20, "Phòng 201", "#17e885")]),
    ("BS. Trần Thu Hà", "ha@example.com", "Nhi khoa", "Phòng khám Mẫu Quận 3",
     "Khám nhi, tư vấn dinh dưỡng và tiêm chủng cho trẻ.",
     [("Tư vấn dinh dưỡng", 45, "Phòng 105", "#ffa600")]),
    ("BS. Lê Quang Huy", "huy@example.com", "Tim mạch", "Phòng khám Mẫu Quận 7",
     "Tầm soát và điều trị các bệnh lý tim mạch.",
     [("Tầm soát tim mạch", 60, "Phòng 302", "#ff4f00")]),
    ("BS. Phạm Ngọc Linh", "linh@example.com", "Da liễu", "Phòng khám Mẫu Thủ Đức",
     "Điều trị mụn, viêm da và chăm sóc da.",
     [("Tư vấn da trực tuyến", 20, "Gọi video", "#e55cff")]),
]

if __name__ == "__main__":
    conn = connect(create_app().config["DATABASE"])
    if conn.execute("SELECT 1 FROM doctors").fetchone():
        raise SystemExit("Đã có dữ liệu nên không thêm gì. Muốn làm lại, hãy xóa instance/booking.db.")
    with transaction(conn):
        for name, email, specialty, clinic, bio, services in DOCTORS:
            doctor_id = create_doctor(conn, name, email, DEMO_PASSWORD, specialty, clinic, bio)
            for s_name, duration, location, color in services:
                conn.execute("INSERT INTO services (doctor_id, name, duration, location, color) VALUES (?,?,?,?,?)",
                             (doctor_id, s_name, duration, location, color))
    print("Đã tạo %d bác sĩ mẫu. Email và mật khẩu nằm trong seed.py." % len(DOCTORS))
