# Lịch Khám

App đặt lịch khám bác sĩ theo luồng của Calendly. Python 3.9+, Flask, SQLite.

## Chạy

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python seed.py      # dữ liệu mẫu, có thể bỏ qua
.venv/bin/python app.py       # http://127.0.0.1:5050
```

Email và mật khẩu của bác sĩ mẫu nằm trong `seed.py`. Chạy test: `.venv/bin/python -m pytest`.

## Cấu trúc

- `scheduling.py`: tính giờ trống từ giờ hằng tuần, ngày ngoại lệ, lịch đã đặt và quy tắc đặt lịch
- `app.py`: các trang và xử lý form
- `db.py`: lược đồ SQLite; dữ liệu nằm ở `instance/booking.db`
- `templates/`, `static/`: giao diện

## Trước khi đưa lên mạng cho người thật dùng

- Chưa gửi email/SMS. Bệnh nhân cần giữ link lịch hẹn; bác sĩ phải tự báo khi hủy.
- Ai cũng đăng ký được tài khoản bác sĩ, chưa có bước xác minh.
- Chưa giới hạn số lần đăng nhập sai hay số lịch đặt, và chưa có quên mật khẩu.
- Cần chạy sau HTTPS bằng máy chủ WSGI (gunicorn, waitress), bật `SESSION_COOKIE_SECURE` và đặt `SECRET_KEY`.
- Lý do khám là dữ liệu sức khỏe: cần sao lưu, phân quyền và tuân thủ quy định bảo vệ dữ liệu cá nhân.
- Mọi giờ đều là giờ Việt Nam (GMT+7).
