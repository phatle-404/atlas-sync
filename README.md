# atlas-sync

Pipeline đồng bộ bài viết Zendesk Help Center vào OpenAI Vector Store để dùng làm knowledge base cho File Search (Responses API / Playground).

## Luồng chạy

1. **Fetch** bài viết từ Zendesk → `data/raw/articles.json`
   ```powershell
   .venv\Scripts\python.exe -m src.cli.fetch_articles
   ```
2. **Convert** HTML sang Markdown → `data/markdown/*.md`
   ```powershell
   .venv\Scripts\python.exe -m src.cli.convert_markdown
   ```
   Mỗi file có frontmatter (`id`, `title`, ...) và dòng `Article URL: <url>` ngay dưới tiêu đề để model trích dẫn nguồn. Ảnh được giữ dạng Markdown image với URL gốc.
3. **Tạo / chuẩn bị Vector Store**
   - Tạo Store bằng CLI (lấy `store.id` từ response và tự ghi vào `.env`):
     ```powershell
     .venv\Scripts\python.exe -m src.cli.create_store
     ```
     Có thể đặt tên khác bằng `--name <tên>`, mặc định là `atlas-sync`.
   - Nếu `.env` đã có `OPENAI_VECTOR_STORE_ID` và Store tồn tại, lệnh sẽ dùng lại Store đó và không tạo mới. Dùng `--force` nếu muốn tạo Store mới và ghi đè ID.
   - Có thể tạo thủ công trên OpenAI Platform rồi điền ID vào `.env` với key `OPENAI_VECTOR_STORE_ID`.
4. **Upload / đồng bộ Markdown vào Vector Store**
   ```powershell
   .venv\Scripts\python.exe -m src.cli.upload_documents
   ```
   Kết quả tổng kết được in ra console và ghi vào `data/upload_report.json`.
   - File mới: upload lên Files API rồi attach vào Vector Store.
   - File đã có và `content_hash` không đổi: bỏ qua.
   - File đã thay đổi: mặc định bỏ qua và ghi nhận; chỉ reindex khi chạy thêm `--reindex`:
     ```powershell
     .venv\Scripts\python.exe -m src.cli.upload_documents --reindex
     ```
   - File lỗi (`failed`, upload lỗi, timeout): ghi vào report, không tự xóa dữ liệu cũ và không tự retry.

## Biến môi trường

Xem `.env.example`. Các biến chính:

- `OPENAI_API_KEY`, `OPENAI_BASE_URL` (optional, mặc định endpoint OpenAI; nếu điền `https://api.openai.com` sẽ tự thêm `/v1`), `OPENAI_MODEL_NAME` (mặc định `gpt-4.1-mini`)
- `OPENAI_VECTOR_STORE_ID` (được ghi tự động khi chạy `src.cli.create_store`, hoặc điền thủ công)
- `ARTICLE_URL`, `ZENDESK_API_VERSION`

## Upload & Vector Store

- **Nội dung index**: trước khi upload, dòng `Article URL: <url>` được lặp lại định kỳ (khoảng mỗi 200 token, đo bằng `tiktoken cl100k_base`) để mọi chunk đều chứa URL chuẩn; URL ảnh `article_attachments/<id>` được thay bằng nhãn `[Image: ...]` để model không lấy nhầm ID ảnh làm article URL. File Markdown local không bị thay đổi.
- **Chunking & embedding**: attach file với static chunking `max_chunk_size_tokens = 500`, `chunk_overlap_tokens = 50`. Embedding do OpenAI Vector Store quản lý mặc định (`text-embedding-3-small`); pipeline không tự gọi Embeddings API.
- **Metadata**: mỗi file trong Vector Store có `attributes` gồm `file_name`, `article_id`, `source_url`, `content_hash` (SHA-256 của nội dung index), `file_id`.
- **Chống trùng & reindex**: trước khi upload, pipeline list toàn bộ file trong Vector Store và đối chiếu theo `file_name` + `content_hash`. Khi reindex, file mới được upload, attach và chờ `completed` rồi mới xóa file cũ; nếu file mới lỗi thì file cũ vẫn được giữ nguyên.
- **Phân biệt ID**: `file_id` là ID của Files API; `vector_store_file_id` là ID của bản ghi file trong Vector Store. Cả hai được lưu trong report.
- **Số chunks**: OpenAI Vector Store không trả về số chunk chính xác đã embed; report ghi `estimated_chunks` ước tính local bằng `tiktoken` (`cl100k_base`) với tham số 500/50.

## Test nhanh trên Playground

- Upload 30 file Markdown hiện có trong `data/markdown/` bằng lệnh upload ở trên.
- Trong Playground/Responses API, bật tool **File Search** và chọn đúng Vector Store trong `OPENAI_VECTOR_STORE_ID`.
- Hỏi: `How do I access the Troubleshooting page of the OptiSigns Player?`
- Kiểm tra citation trỏ về file `how-to-access-the-troubleshooting-page-of-the-optisigns-player-36501302096915.md` và câu trả lời dùng đúng `Article URL: .../36501302096915-...` (không có ID ảnh `36501689295763`).

## Kiểm tra code

```powershell
.venv\Scripts\python.exe -m ruff check .
.venv\Scripts\python.exe -m unittest discover -s tests
```
