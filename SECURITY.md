# Chính sách bảo mật

BK-DeadlinePlanner lưu trên máy người dùng: mật khẩu LMS (`.env`), phiên đăng nhập LMS, token Gmail và bản lưu mail gần nhất (`~/.config/bk-deadline-planner/`). Vì vậy mọi lỗ hổng có thể làm lộ những dữ liệu này đều được xử lý ưu tiên.

## Phiên bản được hỗ trợ

Chỉ nhánh `main` mới nhất được vá lỗi bảo mật.

## Báo lỗ hổng

**Đừng mở issue công khai.** Hãy báo riêng qua GitHub:

1. Vào tab **Security** của repo → **Report a vulnerability**
   (hoặc mở thẳng <https://github.com/Tom1az/BK-DeadlinePlanner/security/advisories/new>).
2. Mô tả lỗ hổng, cách tái hiện và ảnh hưởng có thể xảy ra.
3. **Không gửi kèm** mật khẩu, token, file `client_secret*.json` hay dữ liệu thật của bất kỳ ai.

Bạn sẽ nhận được phản hồi trong vòng 7 ngày. Sau khi có bản vá, lỗ hổng sẽ được công bố kèm ghi nhận người báo (nếu bạn muốn).

## Phạm vi

Trong phạm vi: code trong repo này, gồm bảng điều khiển `127.0.0.1:8765`, cách lưu trữ thông tin đăng nhập và token, các script cài đặt.

Ngoài phạm vi: LMS HCMUT, SSO của trường, Google và các dịch vụ bên thứ ba khác. Lỗi ở các hệ thống đó hãy báo trực tiếp cho đơn vị quản lý.

## Nếu nghi ngờ thông tin của bạn bị lộ

- **Google:** thu hồi quyền của app tại <https://myaccount.google.com/permissions>, rồi xoá thư mục `~/.config/bk-deadline-planner/gmail_tokens/`.
- **LMS:** đổi mật khẩu HCMUT, cập nhật lại trong tab *Tài khoản*.
