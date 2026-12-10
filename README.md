# bk-morning ☀️

Mỗi ngày 9h, 15h, 21h, tool tự đăng nhập LMS HCMUT và đọc mail, rồi tạo một **dashboard** gồm:

- Deadline của **các môn học kỳ hiện tại**, lấy từ **Lịch (Calendar)** trên Dashboard LMS, chia theo mức gấp (🔴 24h / 🟠 3 ngày / 🟡 tuần này / 🟢 hơn 7 ngày), kèm biểu đồ 14 ngày tới.
- Tự nhận biết bài **đã nộp** (bởi bạn hoặc nhóm) để không nhắc nữa. Các sự kiện không phải bài nộp (thông báo, giờ mở quiz…) được gắn nhãn 📌 Sự kiện.
- Nhãn **tự nộp / nhóm nộp**, cài theo môn và có thể chỉnh riêng từng bài. Bài nhóm sắp đến hạn hiện lời nhắc "🔔 Nhắc <tên> nộp".
- **Mail từ giảng viên** (trong mail trường và Gmail cá nhân). Giảng viên được nhận diện bằng danh sách lấy từ trang Participants của từng môn trên LMS.
- Toast thông báo trên Windows sau mỗi lần chạy. Trình duyệt chỉ tự mở dashboard ở lần chạy đầu tiên trong ngày.

Mọi thao tác đều làm được trên **bảng điều khiển web** (`./bk ui`) hoặc bằng **dòng lệnh** (`./bk <lệnh>`). Dữ liệu chỉ lưu trên máy bạn.

---

## 1. Cài đặt (một lần, trong WSL)

```bash
cd ~/workspace/bk-morning
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m playwright install chromium
# Nếu Chromium báo thiếu thư viện hệ thống:
sudo .venv/bin/python -m playwright install-deps chromium

cp config.example.yaml config.yaml     # nếu chưa có
```

## 2. Mở bảng điều khiển

```bash
./bk ui                          # mở http://127.0.0.1:8765 trong trình duyệt Windows
./scripts/install_shortcut.sh    # (tuỳ chọn) tạo icon "bk-morning" trên Desktop để mở nhanh
```

Đóng terminal (hoặc Ctrl+C) là tắt bảng điều khiển. Việc tự chạy 9h/15h/21h **không cần** bảng điều khiển đang mở.

| Khu vực | Chức năng |
|---|---|
| Thanh trên cùng | **Cập nhật ngay** (lấy dữ liệu mới) và thời gian lần chạy cuối |
| **Dashboard** | Xem report hiện tại. Bấm **✎ Đổi** trên từng thẻ deadline để chuyển giữa *Tự nộp* và *Nhóm* (kèm tên người nộp) hoặc *Bỏ qua* riêng bài đó. Thay đổi được lưu vào `config.yaml` và áp dụng ngay, không cần chạy lại |
| **Môn học** | Chọn *Tự nộp / Nhóm / Bỏ qua* cho từng môn, điền tên người nộp. Bấm "N bài ▾" để chỉnh riêng từng bài nộp |
| **Tài khoản** | Tài khoản HCMUT, nút *Kiểm tra đăng nhập* / *Đăng nhập thủ công*; danh sách hộp thư và nút *Cấp quyền* Gmail; *Gửi thông báo thử* |
| **Lịch chạy & log** | Đăng ký hoặc gỡ lịch 9h·15h·21h, xem lần chạy kế tiếp và kết quả, xem log |
| Khung góc phải | Output của tác vụ đang chạy (cập nhật, kiểm tra LMS, cấp quyền…) |

## 3. Thiết lập lần đầu

Làm lần lượt các bước dưới. Mỗi bước có cách làm trên **UI** và lệnh **CLI** tương ứng.

### Bước 1: Tài khoản HCMUT
- **UI:** tab *Tài khoản*, nhập tên đăng nhập và mật khẩu, bấm **Lưu**, rồi bấm **Kiểm tra đăng nhập**. Khung góc phải sẽ in danh sách môn và deadline.
- **CLI:** `cp .env.example .env && chmod 600 .env`, sửa file `.env`, rồi chạy `./bk courses`.

Nếu SSO có captcha hoặc OTP, bấm **Đăng nhập thủ công…** (CLI: `./bk login`). Một cửa sổ trình duyệt thật sẽ mở ra để bạn đăng nhập một lần, sau đó tool dùng lại phiên đó.

### Bước 2: Lấy danh sách môn
- **UI:** bấm **Cập nhật ngay**. Tab *Môn học* sẽ hiện các môn của học kỳ hiện tại.
- **CLI:** `./bk run --no-open`.

### Bước 3: Phân loại môn: tự nộp hay nộp nhóm
- **UI:** tab *Môn học*. Với mỗi môn chọn *Tự nộp*, *Nhóm* (rồi điền tên người nộp) hoặc *Bỏ qua* (không theo dõi môn đó). Với những bài khác chế độ của môn, bấm "N bài ▾" và chọn riêng. Bấm **Lưu**, rồi bấm **Cập nhật ngay** để dashboard áp dụng.
- **CLI:** `./bk setup` (trả lời từng câu hỏi), hoặc sửa tay `config.yaml`:

```yaml
courses:
  CO3093:
    mode: self              # self = tự nộp | group = nhóm | ignore = bỏ qua
    overrides:              # ngoại lệ theo bài, khớp theo một phần tên bài
      "Bài tập lớn": { mode: group, submitter: "Nguyễn Văn A" }
  CO3101:
    mode: group
    submitter: "Trần Thị B"
```

### Bước 4: Gmail (mail trường và Gmail cá nhân)
Tool đọc mail qua Gmail API với quyền **chỉ đọc**, không lưu mật khẩu Google. Bạn cần tạo OAuth client một lần (miễn phí):

1. Vào https://console.cloud.google.com, tạo project mới (ví dụ `bk-morning`).
2. **APIs & Services → Library**, bật **Gmail API**.
3. **OAuth consent screen** (Google Auth Platform): chọn User type **External** và điền tên app cùng email của bạn.
   - Trong mục *Audience*, bấm **Publish app** để chuyển sang *In production*. Nếu để chế độ *Testing*, token sẽ hết hạn sau 7 ngày. App chưa được Google xác minh vẫn dùng được: lúc cấp quyền bạn sẽ thấy cảnh báo, bấm *Advanced → Go to bk-morning (unsafe)*.
4. **Clients → + Create client** (giao diện cũ gọi là *Credentials → Create credentials → OAuth client ID*), chọn loại **Desktop app** → **Create**, rồi bấm **Download JSON** để tải file về.
5. Copy file đó vào WSL:
   ```bash
   cp /mnt/c/Users/<tên-bạn>/Downloads/client_secret_*.json ~/.config/bk-morning/google_client_secret.json
   chmod 600 ~/.config/bk-morning/google_client_secret.json
   ```
6. Cấp quyền cho từng hộp thư:
   - **UI:** tab *Tài khoản → Hộp thư*: sửa tên và email, bấm **Lưu**, rồi bấm **Cấp quyền** ở từng dòng. Trình duyệt sẽ mở trang của Google, bạn đăng nhập **đúng tài khoản** đó.
   - **CLI:** sửa `mail.accounts` trong `config.yaml`, rồi chạy `./bk auth-gmail "Mail trường"` và `./bk auth-gmail "Gmail cá nhân"`.

**Nếu mail trường báo "app bị chặn bởi quản trị viên":** nghĩa là Google Workspace của trường không cho ứng dụng bên ngoài truy cập. Có hai cách:
- Dễ nhất: trong mail trường, vào *Settings → Forwarding*, tự động forward sang Gmail cá nhân, rồi xoá hộp thư "Mail trường" khỏi danh sách.
- Hoặc dùng IMAP với *App password* (mail trường phải bật xác minh 2 bước): xem phần `type: imap` trong `config.example.yaml`.

### Bước 5: Kiểm tra thông báo
- **UI:** *Tài khoản → Gửi thông báo thử*, rồi bấm **Cập nhật ngay**.
- **CLI:** `./bk test-notify`, rồi `./bk run --open`.

### Bước 6: Tự chạy 9h / 15h / 21h
- **UI:** tab *Lịch chạy & log*, bấm **Đăng ký 9h · 15h · 21h**. Gỡ bằng nút **Gỡ lịch**.
- **CLI:** `./scripts/install_task.sh` (gỡ: `./scripts/install_task.sh --uninstall`).

Task được đăng ký trong Windows Task Scheduler với tên `bk-morning`. Nếu máy tắt đúng giờ hẹn, task sẽ chạy bù ngay khi bạn đăng nhập Windows. Muốn đổi giờ thì sửa `$Times` trong `scripts/install_task.ps1` rồi đăng ký lại.

---

## Các lệnh CLI

| Lệnh | Việc |
|---|---|
| `./bk ui [--port 8765] [--no-open]` | Mở bảng điều khiển |
| `./bk run [--open\|--no-open] [--no-notify]` | Lấy dữ liệu, render `output/dashboard.html`, hiện toast |
| `./bk setup` | Phân loại môn và bài (hỏi đáp trong terminal) |
| `./bk courses` | Kiểm tra đăng nhập, in danh sách môn và deadline kèm trạng thái chưa nộp / ĐÃ NỘP / sự kiện |
| `./bk auth-gmail "<tên>"` | Cấp quyền Gmail cho một hộp thư |
| `./bk login` | Đăng nhập LMS bằng tay (khi SSO có captcha hoặc OTP) |
| `./bk test-notify` | Gửi toast thử |
| `./bk demo` | Dashboard với dữ liệu giả |

## Cấu hình (`config.yaml`)

Chỉ cần ghi những khoá muốn đổi. Giá trị mặc định nằm trong `bk_morning/config.py`, giải thích từng khoá có trong `config.example.yaml`.

| Khoá | Mặc định | Ý nghĩa |
|---|---|---|
| `lms.lookback_days` | 7 | Vẫn hiện bài đã quá hạn tối đa bao nhiêu ngày |
| `lms.lookahead_days` | 60 | Lấy deadline trong bao nhiêu ngày tới |
| `mail.lookback_days` | 3 | Xem mail trong bao nhiêu ngày gần đây |
| `mail.extra_teachers` | `[]` | Email hoặc họ tên giảng viên mà tool không tự nhận ra |
| `mail.show_other_domain_mail` | `true` | Hiện thêm mail khác từ `hcmut.edu.vn` (phòng ban, bạn học) trong mục thu gọn |
| `output.open_browser` | `first_of_day` | `always` / `first_of_day` / `never` |
| `output.toast` | `true` | Bật hoặc tắt thông báo Windows |
| `priority.remind_group_hours` | 48 | Hiện "nhắc nhóm" khi bài nhóm còn dưới N giờ |

## File và dữ liệu nằm ở đâu

| Đường dẫn | Nội dung |
|---|---|
| `.env` | Tài khoản HCMUT (chmod 600, không commit lên git) |
| `config.yaml` | Cấu hình và phân loại môn |
| `output/dashboard.html` | Dashboard mới nhất |
| `logs/bk-morning.log` | Log chi tiết |
| `logs/cron.out` | Output khi chạy qua Task Scheduler |
| `~/.config/bk-morning/` | Phiên đăng nhập LMS, token Gmail, OAuth client, `state.json`, ảnh debug (chmod 700) |

Bảng điều khiển chỉ nghe ở `127.0.0.1`, nên máy khác trong mạng không truy cập được. Mọi thao tác thay đổi đều bắt buộc gửi kèm một header riêng, nên trang web lạ không gửi lệnh vào được.

## Xử lý sự cố
- **Đăng nhập LMS lỗi:** xem output trong khung góc phải hoặc `logs/bk-morning.log`. Ảnh chụp màn hình và HTML của trang SSO được lưu ở `~/.config/bk-morning/debug/`. Nếu vừa đổi mật khẩu, lưu mật khẩu mới ở tab *Tài khoản* (phiên cũ sẽ tự bị xoá).
- **LMS tạm thời lỗi:** dashboard vẫn hiện dữ liệu của lần lấy thành công gần nhất, kèm cảnh báo màu vàng.
- **Môn của học kỳ trước vẫn hiện** (do LMS không đặt ngày kết thúc cho môn): chọn *Bỏ qua* cho môn đó.
- **Không nhận ra mail giảng viên** (ví dụ giảng viên ẩn email trên LMS): thêm email hoặc họ tên vào `mail.extra_teachers`.
- **Token Gmail hết hạn:** bấm lại **Cấp quyền**. Nếu lỗi này lặp lại mỗi tuần, nghĩa là app OAuth vẫn đang ở chế độ *Testing* (xem bước 4.3).
- **Không thấy toast:** kiểm tra *Windows Settings → System → Notifications* xem thông báo của Windows PowerShell có đang bật không.
- **Task không chạy:** tab *Lịch chạy & log* hiện mã kết quả của lần chạy trước. Xem thêm `logs/cron.out`.

## Cách hoạt động
- **LMS:** Playwright (Chromium headless) đăng nhập qua `sso.hcmut.edu.vn` (CAS), sau đó gọi các API AJAX mà chính Dashboard Moodle đang dùng:
  - `core_course_get_enrolled_courses_by_timeline_classification` (classification `inprogress`) để lấy các môn đang học. Sự kiện của môn khác bị bỏ qua.
  - `core_calendar_get_calendar_monthly_view` để lấy **mọi sự kiện trên Lịch**, giống những gì bạn thấy ở khung Calendar trên Dashboard, từ 7 ngày trước đến 60 ngày tới.
  - `core_calendar_get_action_events_by_timesort` (dữ liệu của khung Timeline) để biết bài nào **còn phải làm**. Một bài nộp có trên Lịch mà không còn trong Timeline nghĩa là đã được nộp, nên tool chuyển nó sang mục "✅ Đã nộp". Với bài nhóm, nếu bạn cùng nhóm đã nộp thì tool cũng không nhắc nữa.
  - Sự kiện có hoạt động gắn kèm (assignment, quiz…, đến hạn hoặc đóng) được tính là **deadline**. Còn lại (thông báo, giờ mở quiz, sự kiện cá nhân hoặc của môn) được tính là **📌 Sự kiện**: vẫn hiện trên dashboard nhưng có mức ưu tiên thấp hơn và không bị tính là việc phải làm.
  - Nếu API Lịch lỗi, tool chỉ dùng Timeline và hiện cảnh báo trên dashboard.
  
  Danh sách giảng viên lấy từ trang Participants của từng môn và được cache 7 ngày.
- **Mail:** Gmail API (`gmail.readonly`) lấy mail `from:hcmut.edu.vn` trong N ngày gần đây. Mail được tính là của giảng viên nếu khớp email hoặc họ tên với danh sách lấy từ LMS. Khi so họ tên, tool bỏ dấu, không quan tâm thứ tự và bỏ học hàm như TS., ThS.
- **Điểm ưu tiên:** `100·e^(−giờ_còn_lại/48)`. Bài quá hạn được 120 điểm, quiz ×1.15, bài nhóm ×0.5. Trong mỗi cột, việc của bạn luôn xếp trên bài nhóm.
- **Lịch chạy:** Windows Task Scheduler gọi `powershell -WindowStyle Hidden`, rồi `wsl.exe`, rồi `run.sh`, rồi `./bk run`.

## Cấu trúc project
```
bk_morning/
  cli.py        # các lệnh ./bk
  ui.py         # bảng điều khiển (server HTTP, chỉ dùng thư viện chuẩn)
  lms.py        # đăng nhập SSO + Moodle AJAX
  mail.py       # Gmail API / IMAP + nhận diện giảng viên
  priority.py   # chấm điểm, phân cột, tách bài đã nộp / sự kiện
  render.py     # render dashboard
  notify.py     # mở trình duyệt Windows, toast
  config.py, state.py
  templates/dashboard.html.j2, templates/ui.html
scripts/        # install_task.sh/.ps1 (lịch chạy), install_shortcut.sh (icon Desktop)
run.sh          # entry point cho Task Scheduler
bk              # wrapper: ./bk <lệnh>
```
