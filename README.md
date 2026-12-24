<div align="center">

<img src="assets/logo.png" alt="BK Study Hub logo" width="128">

# BK Study Hub

**Một app cho việc học của sinh viên Bách Khoa (HCMUT): lịch, deadline, tài liệu và đăng ký môn.**

![Python](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white)
![Platform](https://img.shields.io/badge/platform-Windows%20%2B%20WSL-0078D6?logo=windows&logoColor=white)
![Playwright](https://img.shields.io/badge/LMS-Playwright-2EAD33?logo=playwright&logoColor=white)
![Gmail API](https://img.shields.io/badge/Gmail%20API-read--only-EA4335?logo=gmail&logoColor=white)
[![License: MIT](https://img.shields.io/badge/license-MIT-yellow)](LICENSE)

[Tính năng](#tính-năng) · [Cài đặt](#cài-đặt) · [Thiết lập](#thiết-lập-lần-đầu) · [Sử dụng](#sử-dụng) · [Cấu hình](#cấu-hình) · [Xử lý sự cố](#xử-lý-sự-cố) · [Chia sẻ cho bạn bè](#chia-sẻ-app-cho-bạn-bè) · [Đóng góp](#đóng-góp)

</div>

---

Mỗi ngày lúc **9h, 15h, 21h**, BK Study Hub tự đăng nhập [LMS HCMUT](https://lms.hcmut.edu.vn), đọc hộp thư của bạn rồi tạo một dashboard cho biết hôm nay cần làm gì, bài nào nhóm nộp hộ và giảng viên vừa gửi mail gì. Mọi dữ liệu chỉ nằm trên máy bạn.

## Tính năng

- 🗓️ **Hôm nay và Lịch**: lịch học, lịch thi, việc riêng từ Google Calendar cùng deadline trên một màn, kèm giờ trống để giữ chỗ làm bài.
- 📚 **Tài liệu**: tìm chung tài liệu LMS và tệp trên máy. Đầu học kỳ tự tạo `Documents/HK2xx` với một thư mục cho mỗi môn.
- 📝 **Đăng ký môn**: tra lớp trên mybk, xếp thời khóa biểu tạm, báo trùng giờ, và gửi đăng ký sau khi bạn duyệt.
- 📅 **Deadline học kỳ hiện tại**: lấy từ Lịch (Calendar) trên LMS và chia theo mức gấp: 🔴 24h · 🟠 3 ngày · 🟡 tuần này · 🟢 hơn 7 ngày. Có kèm biểu đồ 14 ngày tới.
- ✅ **Tự nhận biết bài đã nộp** (bởi bạn hoặc bạn cùng nhóm) để không nhắc nữa. Thông báo, giờ mở quiz… được gắn nhãn 📌 *Sự kiện* thay vì tính là việc phải làm.
- 👥 **Tự nộp / nhóm nộp**: cài theo môn, rồi chỉnh riêng từng bài ngay trên dashboard bằng nút **✎ Đổi** (tự nộp, nhóm kèm tên người nộp, hoặc bỏ qua). Bài nhóm sắp đến hạn hiện lời nhắc "🔔 Nhắc *tên* nộp".
- ✉️ **Mail giảng viên** từ cả mail trường và Gmail cá nhân. Giảng viên được nhận diện từ trang *Participants* của từng môn trên LMS.
- 🔔 **Thông báo Windows** sau mỗi lần chạy. Trình duyệt chỉ tự mở dashboard ở lần chạy đầu tiên trong ngày.
- 🖥️ **Bảng điều khiển web** (`./bk ui`) cho mọi thao tác. Ai thích terminal thì có **CLI** (`./bk <lệnh>`) tương ứng.
- 🔒 **Riêng tư**: không có server trung gian. Gmail chỉ có quyền đọc, mật khẩu và token chỉ lưu trên máy.

> Muốn xem thử giao diện trước khi cài đặt tài khoản? Chạy `./bk demo` để xem dashboard với dữ liệu giả.

## Yêu cầu

| | |
|---|---|
| Hệ điều hành | Windows 10/11 + **WSL2** (Ubuntu). Lịch chạy và thông báo dùng Task Scheduler / toast của Windows |
| Python | 3.10 trở lên (trong WSL) |
| Tài khoản | Tài khoản HCMUT (SSO). Muốn đọc mail thì cần thêm một Google Cloud project miễn phí |

## Cài đặt

```bash
git clone https://github.com/Tom1az/BK-DeadlinePlanner.git
cd BK-DeadlinePlanner

python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m playwright install chromium
# Nếu Chromium báo thiếu thư viện hệ thống:
sudo .venv/bin/python -m playwright install-deps chromium

cp config.example.yaml config.yaml
```

Mở bảng điều khiển:

```bash
./bk ui                          # mở http://127.0.0.1:8765 trong trình duyệt Windows
./scripts/install_shortcut.sh    # (tuỳ chọn) tạo icon BK Study Hub trên Desktop
```

- Mở bằng `./bk ui`: đóng terminal (hoặc Ctrl+C) là tắt bảng điều khiển.
- Mở bằng **icon Desktop**: chạy ẩn, không có cửa sổ terminal, và tự tắt khoảng 10 phút sau khi bạn đóng cửa sổ. Bấm icon lúc nó đang chạy thì chỉ mở lại cửa sổ.

Bảng điều khiển mở trong **cửa sổ riêng** như một app (chế độ app của Chrome, hoặc Edge nếu máy không có Chrome): không có thanh địa chỉ hay tab, có logo riêng trên taskbar. Muốn mở thành tab thường thì đặt `output.ui_window: browser`.

Việc tự chạy 9h/15h/21h **không cần** bảng điều khiển đang mở.

## Thiết lập lần đầu

Làm lần lượt 6 bước dưới. Mỗi bước có cách làm trên **UI** và lệnh **CLI** tương ứng.

### 1. Tài khoản HCMUT

- **UI:** tab *Tài khoản*, nhập tên đăng nhập và mật khẩu, bấm **Lưu**, rồi **Kiểm tra đăng nhập**. Khung góc phải sẽ in danh sách môn và deadline.
- **CLI:** `cp .env.example .env && chmod 600 .env`, sửa `.env`, rồi chạy `./bk courses`.

Nếu SSO có captcha hoặc OTP, bấm **Đăng nhập thủ công…** (CLI: `./bk login`). Một cửa sổ trình duyệt thật sẽ mở ra để bạn đăng nhập một lần, sau đó tool dùng lại phiên đó.

### 2. Lấy danh sách môn

- **UI:** bấm **Cập nhật ngay**. Tab *Môn học* sẽ hiện các môn của học kỳ hiện tại.
- **CLI:** `./bk run --no-open`

### 3. Phân loại môn: tự nộp hay nhóm nộp

- **UI:** tab *Môn học*. Với mỗi môn chọn *Tự nộp*, *Nhóm* (rồi điền tên người nộp) hoặc *Bỏ qua* (không theo dõi). Bấm **Lưu**, rồi **Cập nhật ngay**.
- **Từng bài:** trên dashboard, bấm **✎ Đổi** ở thẻ deadline. Thay đổi được lưu và áp dụng ngay, không cần chạy lại. Bài đã *Bỏ qua* có thể bật lại ở tab *Môn học* → **Xem N bài**.
- **CLI:** `./bk setup` (hỏi đáp trong terminal), hoặc sửa tay `config.yaml`:

```yaml
courses:
  CO3093:
    mode: self              # self = tự nộp | group = nhóm | ignore = bỏ qua
    overrides:              # ngoại lệ theo bài: đúng tên bài, hoặc một phần tên bài
      "Bài tập lớn": { mode: group, submitter: "Nguyễn Văn A" }
      "Lab 0 - Warm up": { mode: ignore }
  CO3101:
    mode: group
    submitter: "Trần Thị B"
```

### 4. Gmail (mail trường và Gmail cá nhân)

Tool đọc mail qua Gmail API với quyền **chỉ đọc** (`gmail.readonly`) và không lưu mật khẩu Google. Tool cần một file OAuth client (`google_client_secret.json`). Có hai cách để có file này:

#### Cách A: nhận file từ người chia sẻ (bạn bè)

Nếu một người bạn đã chia sẻ app cho bạn, họ sẽ **gửi riêng** cho bạn file `google_client_secret.json` (qua Zalo, Drive…) và thêm Gmail của bạn vào danh sách được dùng.

1. Copy file vào WSL:
   ```bash
   mkdir -p ~/.config/bk-deadline-planner
   cp /mnt/c/Users/<tên-bạn>/Downloads/google_client_secret.json ~/.config/bk-deadline-planner/
   chmod 600 ~/.config/bk-deadline-planner/google_client_secret.json
   ```
2. Làm tiếp bước **Cấp quyền** ở cuối mục này.
3. Lúc cấp quyền, Google hiện cảnh báo *"Google hasn't verified this app"*. Đây là bình thường với app chưa qua xác minh của Google: bấm **Advanced → Go to BK-DeadlinePlanner (unsafe)**. App chỉ xin quyền **đọc** Gmail, xem [Privacy Policy](https://tom1az.github.io/BK-DeadlinePlanner/privacy.html).

> [!IMPORTANT]
> Không đăng file `google_client_secret.json` lên mạng hay commit vào git. File chỉ dành cho người được chia sẻ.

#### Cách B: tự tạo OAuth client của riêng bạn

Không phụ thuộc vào ai, không giới hạn số người dùng. Miễn phí, làm một lần khoảng 10 phút:

1. Vào [Google Cloud Console](https://console.cloud.google.com), tạo project mới (ví dụ `BK-DeadlinePlanner`).
2. **APIs & Services → Library**, bật **Gmail API**.
3. **Google Auth Platform**:
   - **Branding:** điền tên app, email hỗ trợ, link homepage, privacy policy và terms of service. Repo có sẵn [`index.html`](index.html), [`privacy.html`](privacy.html) và [`terms.html`](terms.html) ở thư mục gốc để đăng lên GitHub Pages.
   - **Audience:** chọn **External**, rồi bấm **Publish app** để chuyển sang *In production*. Nếu để *Testing* thì token hết hạn sau 7 ngày. App chưa được Google xác minh vẫn dùng được (tối đa 100 người): lúc cấp quyền sẽ có cảnh báo, bấm *Advanced → Go to BK-DeadlinePlanner (unsafe)*.
4. **Clients → + Create client** (giao diện cũ: *Credentials → Create credentials → OAuth client ID*), loại **Desktop app** → **Create** → **Download JSON**.
5. Copy file đó vào WSL:
   ```bash
   mkdir -p ~/.config/bk-deadline-planner
   cp /mnt/c/Users/<tên-bạn>/Downloads/client_secret_*.json ~/.config/bk-deadline-planner/google_client_secret.json
   chmod 600 ~/.config/bk-deadline-planner/google_client_secret.json
   ```

#### Cấp quyền cho từng hộp thư

- **UI:** tab *Tài khoản → Hộp thư*: sửa tên và email, bấm **Lưu**, rồi **Cấp quyền** ở từng dòng và đăng nhập **đúng tài khoản** đó.
- **CLI:** sửa `mail.accounts` trong `config.yaml`, rồi `./bk auth-gmail "Mail trường"` và `./bk auth-gmail "Gmail cá nhân"`.

> [!NOTE]
> **Mail trường báo "app bị chặn bởi quản trị viên"?** Google Workspace của trường không cho ứng dụng bên ngoài truy cập. Có hai cách:
> - Dễ nhất: trong mail trường vào *Settings → Forwarding*, tự động forward sang Gmail cá nhân, rồi xoá hộp thư "Mail trường" khỏi danh sách.
> - Hoặc dùng IMAP với *App password* (cần bật xác minh 2 bước): xem `type: imap` trong [`config.example.yaml`](config.example.yaml).

### 5. Kiểm tra thông báo

- **UI:** *Tài khoản → Gửi thông báo thử*, rồi **Cập nhật ngay**.
- **CLI:** `./bk test-notify`, rồi `./bk run --open`.

### 6. Tự chạy 9h · 15h · 21h

- **UI:** **Kết nối → Tự cập nhật** → **Bật tự cập nhật 9h, 15h, 21h**. Gỡ bằng **Gỡ lịch**.
- **CLI:** `./scripts/install_task.sh` (gỡ: `./scripts/install_task.sh --uninstall`).

Task tên `BK Study Hub` trong Windows Task Scheduler. Nếu máy tắt đúng giờ hẹn, task chạy bù ngay khi bạn đăng nhập Windows. Muốn đổi giờ, sửa `$Times` trong `scripts/install_task.ps1` rồi đăng ký lại.

## Sử dụng

### Bảng điều khiển (`./bk ui`)

| Khu vực | Chức năng |
|---|---|
| Thanh bên trái | Các màn, giờ cập nhật gần nhất, lần tự cập nhật kế tiếp và nút chuyển giao diện **Sáng / Tối** (mặc định sáng) |
| **Hôm nay** | Nút **Cập nhật ngay**. Lịch trong ngày từ Google Calendar cùng deadline, giờ trống để giữ chỗ làm bài, lịch thi sắp tới, mail cần duyệt |
| **Lịch** | Lưới tuần: lịch học, lịch thi, deadline, tự học, cá nhân; bật tắt từng loại. Lịch học lấy thêm từ phiếu đăng ký mybk. Loại sự kiện được đoán từ tên, chỉnh ở `agenda.keywords` |
| **Tài liệu** | Tìm chung tài liệu LMS và tệp trên máy theo môn. Đầu học kỳ, app tự tạo `Documents/HK2xx` với một thư mục cho mỗi môn trên LMS |
| **Đăng ký môn** | Thời khóa biểu nháp: gõ mã môn để tra lớp trên mybk (lịch, phòng, sĩ số). Chọn nhóm cho từng môn, app báo trùng giờ (có xét tuần học). Các lớp đã đăng ký cũng hiện trên thời khóa biểu tạm. Bấm *Duyệt để đăng ký*, xem lại lần cuối rồi app mới gửi đăng ký **thật** lên mybk. App không đổi nhóm hay hủy môn. Chọn Thứ Hai của tuần 1 thì các lớp đã đăng ký hiện luôn trong *Hôm nay* và *Lịch* |
| **Deadline** | Dải 14 ngày, bấm một ngày để xem riêng bài của ngày đó. Bấm tên bài để mở trên LMS, bấm nút người nộp để đổi người nộp hoặc bỏ qua riêng bài đó. Kèm mail giảng viên và nút chép lời nhắc cho nhóm |
| **Kết nối → Môn học** | Chọn *Tự nộp / Nhóm / Bỏ qua* cho từng môn và tên người nộp. "N bài ▾" để chỉnh từng bài |
| **Kết nối → Tài khoản** | Tài khoản HCMUT, *Kiểm tra đăng nhập* / *Đăng nhập thủ công*, danh sách hộp thư và *Cấp quyền* Gmail, *Gửi thông báo thử* |
| **Kết nối → Tự cập nhật** | Bật hoặc gỡ lịch, lần chạy kế tiếp, kết quả, nhật ký kỹ thuật |

### CLI

| Lệnh | Việc |
|---|---|
| `./bk ui [--port 8765] [--no-open]` | Mở bảng điều khiển |
| `./bk run [--open\|--no-open] [--no-notify]` | Lấy dữ liệu, render `output/dashboard.html`, hiện thông báo |
| `./bk setup` | Phân loại môn và bài (hỏi đáp) |
| `./bk courses` | Kiểm tra đăng nhập, in môn và deadline kèm trạng thái chưa nộp / ĐÃ NỘP / sự kiện |
| `./bk auth-gmail "<tên>"` | Cấp quyền Gmail cho một hộp thư |
| `./bk docs [--source lms\|local]` | Quét lại tài liệu |
| `./bk folders` | Tạo các thư mục môn học còn thiếu trong `Documents/HK2xx` |
| `./bk login` | Đăng nhập LMS bằng tay (SSO có captcha/OTP) |
| `./bk test-notify` | Gửi thông báo thử |
| `./bk demo` | Dashboard với dữ liệu giả |

## Cấu hình

`config.yaml` chỉ cần chứa những khoá muốn đổi. Giá trị mặc định nằm trong [`bk_deadline_planner/config.py`](bk_deadline_planner/config.py), giải thích từng khoá trong [`config.example.yaml`](config.example.yaml).

| Khoá | Mặc định | Ý nghĩa |
|---|---|---|
| `lms.lookback_days` | `7` | Vẫn hiện bài đã quá hạn tối đa bao nhiêu ngày |
| `lms.lookahead_days` | `60` | Lấy deadline trong bao nhiêu ngày tới |
| `mail.lookback_days` | `3` | Xem mail trong bao nhiêu ngày gần đây |
| `mail.extra_teachers` | `[]` | Email hoặc họ tên giảng viên mà tool không tự nhận ra |
| `mail.show_other_domain_mail` | `true` | Hiện thêm mail khác từ `hcmut.edu.vn` (phòng ban, bạn học) trong mục thu gọn |
| `output.open_browser` | `first_of_day` | `always` / `first_of_day` / `never` |
| `output.toast` | `true` | Bật hoặc tắt thông báo Windows |
| `output.ui_window` | `app` | `app` = bảng điều khiển mở trong cửa sổ riêng, `browser` = mở thành tab |
| `docs.auto_folders` | `true` | Tự tạo thư mục môn khi LMS có học kỳ mới. Chỉ tạo, không xoá hay đổi tên |
| `docs.semester_root` | *(trống)* | Nơi đặt `HK2xx`, để trống là Documents của Windows |
| `docs.local_folders` | `[]` | Thư mục khác cần tìm trong màn Tài liệu |
| `agenda.calendars` | `[primary]` | Các Google Calendar được đọc cho màn Hôm nay và Lịch |
| `priority.remind_group_hours` | `48` | Hiện "nhắc nhóm" khi bài nhóm còn dưới N giờ |

## Dữ liệu và bảo mật

| Đường dẫn | Nội dung |
|---|---|
| `.env` | Tài khoản HCMUT (chmod 600, đã có trong `.gitignore`) |
| `config.yaml` | Cấu hình và phân loại môn (đã có trong `.gitignore`) |
| `output/dashboard.html` | Dashboard mới nhất |
| `logs/bk-deadline-planner.log` | Log chi tiết |
| `logs/cron.out` | Output khi chạy qua Task Scheduler |
| `~/.config/bk-deadline-planner/` | Phiên đăng nhập LMS, token Gmail, OAuth client, `state.json` (gồm cả bản lưu mail lần chạy gần nhất), ảnh debug. Thư mục chmod 700. Đổi vị trí bằng biến `BK_PLANNER_HOME` |

- Bảng điều khiển chỉ nghe ở `127.0.0.1`, máy khác trong mạng không truy cập được.
- Mọi thao tác thay đổi đều bắt buộc gửi kèm một header riêng, nên trang web lạ không gửi lệnh vào được.
- **Đừng commit** `.env`, `config.yaml` hay file `client_secret_*.json`.

## Xử lý sự cố

<details>
<summary><b>Đăng nhập LMS lỗi</b></summary>

Xem output ở khung góc phải hoặc `logs/bk-deadline-planner.log`. Ảnh chụp màn hình và HTML của trang SSO được lưu ở `~/.config/bk-deadline-planner/debug/`. Nếu vừa đổi mật khẩu, lưu mật khẩu mới ở tab *Tài khoản* (phiên cũ sẽ tự bị xoá).
</details>

<details>
<summary><b>LMS tạm thời lỗi</b></summary>

Dashboard vẫn hiện dữ liệu của lần lấy thành công gần nhất, kèm cảnh báo màu vàng.
</details>

<details>
<summary><b>Môn học kỳ trước vẫn hiện</b></summary>

Do LMS không đặt ngày kết thúc cho môn. Chọn *Bỏ qua* cho môn đó ở tab *Môn học*.
</details>

<details>
<summary><b>Không nhận ra mail giảng viên</b></summary>

Ví dụ giảng viên ẩn email trên LMS. Thêm email hoặc họ tên vào `mail.extra_teachers`.
</details>

<details>
<summary><b>Token Gmail hết hạn mỗi tuần</b></summary>

App OAuth vẫn đang ở chế độ *Testing*. Vào Google Auth Platform → *Audience* → **Publish app** (xem [bước 4](#4-gmail-mail-trường-và-gmail-cá-nhân)), rồi bấm lại **Cấp quyền**.
</details>

<details>
<summary><b>Bấm "Lưu" trên dashboard báo bảng điều khiển đang chạy bản cũ</b></summary>

Sau khi cập nhật code, đóng cửa sổ rồi mở lại bằng icon hoặc `./bk ui`: app tự thay bản cũ đang chạy ngầm.
</details>

<details>
<summary><b>Không thấy thông báo / task không chạy</b></summary>

- Kiểm tra *Windows Settings → System → Notifications* xem thông báo của Windows PowerShell có đang bật không.
- Đã đổi tên hoặc chuyển thư mục app: lịch cũ trỏ sai chỗ. Màn *Hôm nay* sẽ báo, bấm **Đăng ký lại**.
- Tab *Lịch chạy & log* hiện mã kết quả của lần chạy trước. Xem thêm `logs/cron.out`.
</details>

## Cách hoạt động

```
Task Scheduler ──► powershell (ẩn) ──► wsl.exe ──► run.sh ──► ./bk run
                                                              │
            ┌─────────────────────────────────────────────────┤
            ▼                                                 ▼
  LMS (Playwright + Moodle AJAX)                   Gmail API / IMAP (read-only)
            │                                                 │
            └──────► chấm điểm ưu tiên ──► dashboard.html ◄───┘ ──► thông báo Windows
```

- **LMS:** Playwright (Chromium headless) đăng nhập qua `sso.hcmut.edu.vn` (CAS), rồi gọi các API AJAX mà chính Dashboard Moodle đang dùng:
  - `core_course_get_enrolled_courses_by_timeline_classification` (`inprogress`): các môn đang học.
  - `core_calendar_get_calendar_monthly_view`: mọi sự kiện trên Lịch, từ 7 ngày trước đến 60 ngày tới.
  - `core_calendar_get_action_events_by_timesort` (khung Timeline): bài nào **còn phải làm**. Bài có trên Lịch mà không còn trong Timeline nghĩa là đã nộp, kể cả khi bạn cùng nhóm nộp.
  - Sự kiện gắn với hoạt động (assignment, quiz…) là **deadline**. Còn lại (thông báo, giờ mở quiz, sự kiện cá nhân) là **📌 Sự kiện**: vẫn hiện nhưng ưu tiên thấp hơn.
  - Danh sách giảng viên lấy từ trang *Participants* của từng môn, cache 7 ngày.
- **Mail:** lấy mail `from:hcmut.edu.vn` trong N ngày gần đây. Mail được tính là của giảng viên nếu khớp email hoặc họ tên với danh sách từ LMS. Khi so họ tên, tool bỏ dấu, bỏ thứ tự và bỏ học hàm (TS., ThS.…).
- **Điểm ưu tiên:** `100·e^(−giờ_còn_lại/48)`. Bài quá hạn 120 điểm, quiz ×1.15, bài nhóm ×0.5, sự kiện ×0.4. Trong mỗi cột, việc của bạn luôn xếp trên bài nhóm.

## Cấu trúc project

```
bk_deadline_planner/
├── cli.py          # các lệnh ./bk
├── ui.py           # bảng điều khiển (HTTP server, chỉ dùng thư viện chuẩn)
├── lms.py          # đăng nhập SSO + Moodle AJAX
├── mail.py         # Gmail API / IMAP + nhận diện giảng viên
├── agenda.py       # màn Hôm nay và Lịch (Google Calendar + deadline + lớp đã đăng ký)
├── gcal.py         # đọc và đồng bộ Google Calendar
├── docs.py         # chỉ mục tài liệu LMS và trên máy
├── semesters.py    # thư mục HK2xx cho từng môn
├── mybk.py         # tra lớp và gửi đăng ký môn
├── timetable.py    # thời khóa biểu tạm, trùng giờ
├── mail_agent.py   # trợ lý đọc mail giảng viên (tùy chọn)
├── priority.py     # chấm điểm, phân cột, tách bài đã nộp / sự kiện
├── render.py       # render dashboard
├── notify.py       # mở trình duyệt Windows, thông báo
├── config.py, state.py
└── templates/      # dashboard.html.j2, ui.html
assets/             # logo, favicon, icon Desktop
index.html, privacy.html, terms.html  # trang GitHub Pages cho màn hình xin quyền của Google
LICENSE, SECURITY.md
scripts/            # install_task.sh/.ps1 (lịch chạy), install_shortcut.sh (icon Desktop)
run.sh              # entry point cho Task Scheduler
bk                  # wrapper: ./bk <lệnh>
```

## Chia sẻ app cho bạn bè

Dành cho người đã làm **Cách B** và muốn cho bạn bè dùng chung OAuth client của mình (để họ dùng **Cách A**):

1. **Giữ app ở trạng thái *In production*** (Google Auth Platform → *Audience*). Không cần gửi Google xác minh: app chưa xác minh vẫn dùng được, nhưng **tối đa 100 người dùng trong suốt vòng đời app** (người đã dùng rồi thì vẫn tính dù sau đó thu hồi quyền).
2. **Gửi riêng** file `google_client_secret.json` cho từng người (Zalo, Drive chia sẻ riêng…). **Không** đăng công khai, không commit vào repo. Repo đã chặn sẵn tên file này trong `.gitignore`.
3. Gửi họ link repo và nhắc làm theo **Cách A** ở bước 4.
4. Đăng `index.html`, `privacy.html`, `terms.html` lên GitHub Pages và điền đủ link vào *Branding* (ví dụ của repo này: `https://tom1az.github.io/BK-DeadlinePlanner/`, `/privacy.html`, `/terms.html`), để màn hình xin quyền hiện đúng tên app và chính sách.

**Theo dõi và thu hồi:**
- Số người dùng xem ở *Audience → OAuth user cap*.
- Lỡ để lộ file: vào *Clients*, chọn client → **Reset secret** (hoặc tạo client mới), rồi gửi file mới cho những người đang dùng. File cũ sẽ hết tác dụng.

> [!NOTE]
> Vì sao không gửi Google xác minh? Quyền `gmail.readonly` thuộc nhóm *restricted*: muốn xác minh phải có domain riêng, video demo và có thể phải qua đánh giá bảo mật bên thứ ba có phí, làm lại hằng năm. Với nhóm nhỏ dưới 100 người thì không cần.
>
> Mail trường có thể bị admin chặn với app chưa xác minh: xem ghi chú ở bước 4.

## Đóng góp

Mọi đóng góp đều được hoan nghênh: báo lỗi, đề xuất tính năng hay pull request.

1. Fork repo và tạo branch mới: `git checkout -b feature/ten-tinh-nang`
2. Kiểm tra nhanh bằng `./bk demo` (không cần tài khoản) và `./bk run --no-open` (nếu có tài khoản).
3. Commit, push và mở Pull Request, mô tả ngắn thay đổi kèm ảnh chụp nếu đổi giao diện.

Khi báo lỗi, hãy gửi kèm đoạn log liên quan trong `logs/bk-deadline-planner.log`, và **xoá thông tin cá nhân** (MSSV, email, tên môn…) trước khi gửi.

Phát hiện lỗ hổng bảo mật? Đừng mở issue công khai, hãy báo riêng theo [SECURITY.md](SECURITY.md).

## Chính sách và giấy phép

- [Trang chủ](https://tom1az.github.io/BK-DeadlinePlanner/) · [Privacy Policy](https://tom1az.github.io/BK-DeadlinePlanner/privacy.html) · [Terms of Service](https://tom1az.github.io/BK-DeadlinePlanner/terms.html) · [Chính sách bảo mật](SECURITY.md)
- Mã nguồn phát hành theo [giấy phép MIT](LICENSE).

BK Study Hub là dự án mã nguồn mở của sinh viên, **không phải sản phẩm chính thức** của Trường Đại học Bách khoa – ĐHQG-HCM hay của Google. Tool chỉ đọc dữ liệu của chính tài khoản bạn, với tần suất thấp (3 lần/ngày). Hãy dùng có trách nhiệm và luôn kiểm tra lại deadline trên LMS chính thức.
