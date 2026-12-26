# atlas-sync

Pipeline đồng bộ một tập **30 bài viết cố định** từ Zendesk Help Center vào một OpenAI Vector Store sạch để dùng làm knowledge base cho File Search (Responses API / Playground).

## Luồng chạy

`main.py` chạy một lượt theo thứ tự:

1. Fetch toàn bộ bài viết từ Zendesk và lưu raw snapshot đầy đủ vào `data/raw/articles.json`.
2. Đọc danh sách 30 article ID cố định trong `config/articles.json`.
3. Chỉ convert 30 bài trong danh sách thành Markdown; `data/markdown/` cuối cùng chỉ có đúng 30 file.
4. Đối chiếu manifest, Vector Store và nội dung Markdown để tính delta.
5. Upload bài mới hoặc bài thay đổi, sau đó kiểm tra Vector Store có đúng 30 tài liệu `completed`.
6. Ghi manifest, log và báo cáo.

```powershell
.venv\Scripts\python.exe main.py
```

`config/articles.json` phải có đúng 30 ID duy nhất và luôn chứa bài sanity test `36501302096915`. Nếu một ID không còn trong raw snapshot, pipeline dừng trước khi convert hoặc upload.

## Vector Store sạch

Mặc định pipeline tìm Vector Store có tên chính xác `atlas-sync-30`. Nếu tìm thấy đúng một store, pipeline gọi retrieve bằng ID từ API rồi dùng store đó; nếu chưa có, pipeline tạo store mới và dùng ID trả về ngay trong lần chạy hiện tại. ID không cần lưu vào Railway Variables.

Nếu tìm thấy nhiều store cùng tên, pipeline dừng với lỗi và yêu cầu xử lý trùng lặp hoặc đặt `OPENAI_VECTOR_STORE_ID` để chọn rõ một store. Có thể đặt biến này như override thủ công; khi được cấu hình, pipeline retrieve và xác thực đúng ID đó.

```powershell
.venv\Scripts\python.exe -m src.cli.create_store --name atlas-sync-30
```

Lệnh CLI tạo store thủ công và ghi ID vào `.env`; nó không cần thiết cho luồng `main.py` thông thường. `--force` tạo store mới dù đã có ID cấu hình và chỉ nên dùng có chủ đích. Store cũ không bị xóa hay sửa.

Store được dùng phải là store chuyên dụng cho bộ 30 bài. Nếu phát hiện file ngoài danh sách mục tiêu, pipeline báo lỗi thay vì tự xóa dữ liệu.

## Delta, manifest và log

- `${DATA_DIR}/manifest.json`: trạng thái đồng bộ thành công gần nhất của từng bài, gồm `article_id`, `file_name`, `content_hash`, `file_id`, `vector_store_file_id` và thời điểm đồng bộ. File được ghi atomic và chỉ cập nhật cho bài thành công.
- `${DATA_DIR}/runs/<run-id>/report.json`: tổng kết và chi tiết của một lần chạy.
- `${DATA_DIR}/runs/<run-id>/sync.jsonl`: từng sự kiện theo bài và một dòng tổng kết. Các sự kiện JSON cũng được ghi ra stdout để Railway thu thập.
- Local, `DATA_DIR` mặc định là `<project-root>/data`. Trên Railway, mount Volume tại `/data` và đặt biến `DATA_DIR=/data` để manifest và artifact của các lần chạy được giữ lại.

Mỗi bài có một hành động chính:

| Hành động | Ý nghĩa |
|---|---|
| `added` | Bài chưa từng có bản thành công trong store/manifest |
| `updated` | Nội dung đã thay đổi; upload bản mới, chờ `completed`, rồi mới xóa bản cũ |
| `skipped` | Remote đã có bản `completed` với cùng `content_hash` |
| `failed` | Lỗi ở bước upload, attach, index, dọn bản cũ hoặc kiểm tra store |

Vector Store là nguồn kiểm tra thực tế. Nếu mất manifest, pipeline vẫn đối chiếu metadata `article_id` và `content_hash` trên remote để tránh upload trùng và ghi lại manifest.

Store phải có đúng 30 tài liệu `completed`, không trùng article ID và không có file ngoài danh sách. Khi cập nhật một bài, store có thể tạm thời có 31 tài liệu trong lúc chờ bản mới hoàn tất; bản cũ chỉ bị xóa sau khi bản mới `completed`.

Pipeline trả exit code `0` khi không có lỗi và store được xác minh; ngược lại trả `1`.

## Chạy riêng từng bước

```powershell
# Fetch toàn bộ bài, lưu raw snapshot đầy đủ
.venv\Scripts\python.exe -m src.cli.fetch_articles

# Chỉ convert 30 bài trong allowlist
.venv\Scripts\python.exe -m src.cli.convert_markdown

# Delta sync: dùng OPENAI_VECTOR_STORE_ID nếu có, nếu không tra/tạo atlas-sync-30
.venv\Scripts\python.exe -m src.cli.upload_documents
```

## Docker

Image tên `atlas-sync`, chạy `python main.py` đúng một lần rồi thoát theo exit code của pipeline; không có cron, web server hay tiến trình nền.

```bash
docker build -t atlas-sync .
docker run --rm --name atlas-sync --env-file .env -e DATA_DIR=/app/data -v atlas-sync-data:/app/data atlas-sync
```

- `.env` được đọc từ máy host khi tạo container qua `--env-file`; file này không được copy vào image (đã nằm trong `.dockerignore`). Dùng định dạng Docker đơn giản `KEY=value`, không có tiền tố `export` và không nội suy `${VAR}`.
- Local Docker mount tại `/app/data` để giữ raw snapshot, Markdown, manifest và artifacts của các lần chạy. Railway mount Volume tại `/data` và cấu hình `DATA_DIR=/data`. Container chạy bằng user `app`; xác nhận mount point có quyền ghi cho user đó. Nếu không mount volume, dữ liệu local mất sau khi container thoát; việc chống upload trùng vẫn dựa được vào metadata trên Vector Store nhưng lịch sử manifest/log sẽ không còn.
- Container chạy bằng user không phải root; image đã preload encoding `cl100k_base` của `tiktoken` khi build.
- Build dùng multi-stage: `pip` và `ruff` chỉ tồn tại ở stage builder; image runtime không chứa `pip`, `ensurepip` hay `ruff`.
- Container chỉ chạy pipeline một lần rồi thoát; Volume giữ trạng thái nhưng không lên lịch chạy lại. Dùng một cơ chế trigger của Railway nếu cần chạy định kỳ, không cần thêm daemon vào image.
- **Ghi chú bảo mật (2026-12-26):** `docker scout cves atlas-sync:latest --only-severity critical,high` còn báo các lỗ hổng Debian chưa có bản vá trong `perl-base` (2 critical, 1 high) và `libsqlite3-0` (1 high). Ứng dụng không gọi Perl, không dùng SQLite, chạy một lần và không mở cổng mạng. Cần quét lại khi Debian phát hành bản vá hoặc cân nhắc chuyển sang base image tối giản hơn.

## Biến môi trường

Xem `.env.example`. Các biến chính:

- `OPENAI_API_KEY`, `OPENAI_BASE_URL` (optional, mặc định endpoint OpenAI; nếu điền `https://api.openai.com` sẽ tự thêm `/v1`), `OPENAI_MODEL_NAME` (mặc định `gpt-4.1-mini`)
- `OPENAI_VECTOR_STORE_ID` (optional override; mặc định pipeline tra/tạo store tên `atlas-sync-30`)
- `DATA_DIR` (optional, mặc định `<project-root>/data`; Railway dùng `/data` khi mount Volume tại đường dẫn này)
- `ARTICLE_URL`, `ZENDESK_API_VERSION`

## Upload & Vector Store

- **Nội dung index**: trước khi upload, dòng `Article URL: <url>` được lặp lại định kỳ (khoảng mỗi 200 token, đo bằng `tiktoken cl100k_base`) để mọi chunk đều chứa URL chuẩn; URL ảnh `article_attachments/<id>` được thay bằng nhãn `[Image: ...]` để model không lấy nhầm ID ảnh làm article URL. File Markdown local không bị thay đổi.
- **Chunking & embedding**: attach file với static chunking `max_chunk_size_tokens = 500`, `chunk_overlap_tokens = 50`. Embedding do OpenAI Vector Store quản lý mặc định (`text-embedding-3-small`); pipeline không tự gọi Embeddings API.
- **Metadata**: mỗi file trong Vector Store có `attributes` gồm `file_name`, `article_id`, `source_url`, `content_hash` (SHA-256 của nội dung index), `file_id`.
- **Phân biệt ID**: `file_id` là ID của Files API; `vector_store_file_id` là ID của bản ghi file trong Vector Store. Cả hai được lưu trong manifest và report.
- **Số chunks**: OpenAI Vector Store không trả về số chunk chính xác đã embed; report ghi `estimated_chunks` ước tính local bằng `tiktoken` (`cl100k_base`) với tham số 500/50.

## Test nhanh trên Playground

- Chạy pipeline để store có đúng 30 bài, sau đó bật tool **File Search** và chọn đúng Vector Store trong `OPENAI_VECTOR_STORE_ID`.
- Hỏi: `How do I access the Troubleshooting page of the OptiSigns Player?`
- Kiểm tra citation trỏ về file `how-to-access-the-troubleshooting-page-of-the-optisigns-player-36501302096915.md` và câu trả lời dùng đúng `Article URL: .../36501302096915-...` (không có ID ảnh `36501689295763`).

## Kiểm tra code

```powershell
.venv\Scripts\python.exe -m ruff check .
.venv\Scripts\python.exe -m unittest discover -s tests
```
