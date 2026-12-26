# atlas-sync

## 1. Giới thiệu dự án

`atlas-sync` lấy bài viết từ Zendesk Help Center, chuyển 40 bài được chọn trong `config/articles.json` sang Markdown, rồi đồng bộ nội dung thay đổi vào OpenAI Vector Store để dùng với File Search. Store mặc định có tên `atlas-sync-40`: ứng dụng tự tìm và dùng store hiện có, hoặc tạo mới nếu chưa có. ID được lấy trực tiếp từ OpenAI API; không bắt buộc lưu trong biến môi trường. Nếu có nhiều store cùng tên, ứng dụng dừng để tránh chọn nhầm.

## 2. How to setup

1. Cài Python 3.13 và chuẩn bị OpenAI API key cùng Zendesk Help Center host.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

2. Mở `.env`, điền các giá trị bắt buộc:

- `OPENAI_API_KEY`: OpenAI API key.
- `ARTICLE_URL`: Zendesk Help Center host, ví dụ `https://support.example.com`.
- `ZENDESK_API_VERSION`: thường là `api/v2`.

3. Kiểm tra `config/articles.json` có đúng 40 ID duy nhất, bao gồm sanity-test ID `36501302096915`. `OPENAI_VECTOR_STORE_ID` là tùy chọn; nếu bỏ trống, ứng dụng tìm/tạo store `atlas-sync-40` qua OpenAI API. Nếu Railway đang pin biến này, hãy cập nhật sang ID của store mới; ID đã pin được ưu tiên hơn tên mặc định.

4. Runtime data mặc định nằm trong `data/`. Khi deploy với persistent volume, đặt `DATA_DIR` bằng mount path, ví dụ `/data`.

## 3. How to run locally

1. Mở PowerShell tại thư mục dự án và kích hoạt môi trường:

```powershell
.\.venv\Scripts\Activate.ps1
```

2. Chạy pipeline:

```powershell
.\.venv\Scripts\python.exe main.py
```

3. Theo dõi stdout: pipeline fetch bài, convert allowlist, tìm/tạo store, sync delta và xác minh kết quả. Mã thoát `0` là thành công; `1` báo lỗi hoặc store chưa xác minh đạt yêu cầu. Manifest nằm tại `${DATA_DIR}/manifest.json`; report và log từng lượt chạy ở `${DATA_DIR}/runs/<run-id>/`.

## 4. Link to daily job logs

- [Daily job execution logs (TXT)](media/daily_job_logs.txt)
- Schedule: Daily at 07:00 AM (UTC+7)

![Railway Cron Job](media/railway_cron_job.jpg)

_1. Railway cron job_

![Job Execution Logs](media/job_execution_logs.jpg)

_2. Job Execution Logs_

## 5. Screenshot of assistant answering a sample question

![Assistant answer](media/assistant_answer.jpg)

_3. Assistant answer_
