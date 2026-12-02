# Báo cáo Lab Day 17 — Agent Knowledge Base

**Họ tên:** Vũ Xuân Bách · **MSSV:** 2A202603803 · **Provider / model:** `LLM_PROVIDER=openai`, `MODEL_STRONG=gpt-6-sol`, `MODEL_FAST=gpt-6-luna`

## 0. Đọc repo (mục 0.1)

1. **Vì sao benchmark công bằng giữa các hệ thống? Token của các thread song song được cộng vào đâu?**
   - Cả 5 hệ thống có retrieval đều gọi chung `llm.chat()`, dùng cùng `generate()`, `ANSWER_SYSTEM`, model và `max_tokens=500` — khác biệt duy nhất là ngữ cảnh đưa vào prompt. Khi cache hit trong `out/cache/llm_cache.jsonl`, hệ thống vẫn cộng lại cả latency gốc (`sec`), nên chạy lại không làm lệch số đo.
   - Mỗi thread có một bộ đếm `Usage` riêng qua `threading.local()`. Trong `imap()`/`pmap()`, luồng con gọi `reset_usage()` trước khi chạy rồi dùng `_merge()` dưới `_lock` để cộng dồn token, số call và thời gian về `Usage` của luồng cha.

2. **Metadata của một trang trong `data/raw/`; `prev/next`, `links`, `symbols` dùng ở phần nào?**
   - Mỗi file `.md` có 7 trường đầu trang: `url`, `title`, `section`, `prev`, `next`, `links`, `symbols` (`load_pages()` thêm `slug` và `markdown`).
   - `prev/next` và `links` dùng để agent duyệt trang liên tiếp ở Part 3 (`tool_follow_links`) và nối cạnh `NEXT`, `LINKS_TO` ở Part 5–6. `symbols` dùng để thống kê API ở Part 1, dựng node/cạnh `MENTIONS`, `MEMBER_OF` (và gián tiếp `RELATED`) ở Part 5, đồng thời làm seed cho GraphRAG ở Part 6.

3. **Các loại câu hỏi trong `questions.json`; loại nào bạn đoán flat RAG sẽ thua?**
   - 25 câu chia thành 6 loại: `single_hop` (13), `multi_hop` (4), `cross_component` (3), `aggregation` (2), `conflict` (1), `unanswerable` (2).
   - **Dự đoán:** Flat RAG sẽ yếu nhất ở `cross_component` và `conflict` vì chỉ tìm một lần lấy 6 đoạn ngắn (`k=6`), nên các đoạn ở trang chính dễ chiếm hết chỗ, làm sót trang của thành phần thứ hai hoặc trang chứa thông tin mâu thuẫn (`q11`).

## 1. Khám phá corpus

| Section | Số trang | Section | Số trang |
|---|---|---|---|
| `timeline-js` | 24 | `best-practices` | 7 |
| `timeline-react` | 21 | `integrations` | 6 |
| `examples` | 13 | `about` | 5 |
| `features` | 12 | `graph-nexus` | 3 |
| `installing` | 10 | `site` | 1 |
| `basics` | 8 | **Tổng** | **110** |

Trang dài nhất / ngắn nhất: `graph-nexus-timeline-js-api` (41.246 ký tự) / `examples-teammessages` (105 ký tự) · Cặp gần trùng: **16 cặp** (`timeline-js` ↔ `timeline-react`, Jaccard 5-word shingles ≥ 0.5) · Top symbol: `Chart.load` (12 trang), `Chart.layout` (10), `Chart.foreground` (8).

**Nhận xét:** Corpus có 16 cặp trang gần như trùng lặp giữa bản JS và React (giống tới 97.8%), dễ làm top-k chunk bị lặp cùng một nội dung. Thông tin một tính năng hay API lại rải nhiều trang (như `Chart.load` xuất hiện ở 12 trang, quy định chung nằm ở `about` tách khỏi `features`), cộng thêm độ dài trang chênh từ 105 tới 41.246 ký tự nên cắt đoạn lấy top-k một lần rất dễ thiếu mạch ngữ cảnh.

## 2. Chunking, BM25, flat RAG

| Câu hỏi | Gold page | `fixed` top-6 | `heading` top-6 |
|---|---|---|---|
| `q01` (`single_hop`) | `webgl` | Có (1/1, #1) | Có (1/1, #1) |
| `q09` (`cross_component`) | `map-mode`, `combos` | Thiếu (1/2, #2) | Thiếu (1/2, #1) |
| `q10` (`cross_component`) | `3d-view`, `map-mode` | Thiếu (1/2, #3) | Thiếu (1/2, #1) |
| `q11` (`conflict`) | `pdf-export`, `security`, `third-party-libraries` | Thiếu (2/3, sót `pdf-export`) | **Đủ (3/3)** (#6, #2, #1) |
| `q14` (`cross_component`) | `timeline-react-migration`, `timeline-js-migration` | Đủ (2/2, #2 & #1) | Đủ (2/2, #2 & #1) |
| `q18` (`multi_hop`) | `deprecation-process`, `upgrading` | Thiếu (1/2, #2) | Thiếu (1/2, #4) |

**Vai trò của breadcrumb và tokenizer:** Nhiều mục con không nhắc lại tên trang (như `Dependencies` của `PDF Export` chỉ viết *"None. The PDF writer is built into Nexus..."*). Gắn breadcrumb `PDF Export > Dependencies` và chia đoạn gọn theo heading (trung vị 386 vs 1200 ký tự) giúp BM25 giữ đúng chủ đề mà không bị loãng. Còn tokenizer tách dấu chấm và `camelCase` (`GraphNexus.webGLSupport` → `graph`, `nexus`, `web`, `gl`, `support`) giúp truy vấn tiếng Anh tự nhiên khớp thẳng vào tên hàm/option trong docs.

## 3. Agentic loop

| Câu | Bước | Chuỗi hành động | Dừng vì |
|---|---|---|---|
| `q01` (dừng bước 1) | 1 | `answer()` | Ngữ cảnh đầu đã đủ (`sufficient=True`) |
| `q07` (cần đọc thêm, dùng `open_page`) | 2 | `open_page(graph-nexus-features-graph-centrality)` → `answer()` | Đọc cả trang xong thì đủ (`sufficient=True`) |
| `q24` (`unanswerable`) | 2 | `search(...)` → `search(...)` (`added=0`) | Bị kẹt, không thêm được đoạn mới (`sufficient=False`) |
| `q25` (`unanswerable`) | 4 | `search` × 3 → `answer()` | Hết `max_steps=4` vẫn thiếu (`sufficient=False`) |

**So chi phí với `flat`:** `flat` luôn tốn 1 call model mạnh, còn `agentic` tốn `steps + 1` calls (`steps` call model nhanh để judge + 1 call model mạnh trả lời): tối thiểu 2 calls (`q01`: `901/120` vs `549/37` token), lên 3 calls khi mở trang (`q07`: `4001/535`), tới 5 calls khi đi hết 4 bước (`q25`: `4951/928` vs `814/116`). Nhờ `k=4` và model `fast` rẻ, câu 1 bước có thể rẻ hơn `flat`, nhưng câu nhiều bước tốn gấp 4–6 lần token đầu vào.

## 4. Compiled wiki

- **Dòng `CONFLICT:` tìm được và đối chiếu trang gốc:**
  - Trong `data/wiki/export.md` (và `_lint.md`), wiki trích ra:
    `CONFLICT: PDF export is built in and requires no extra dependency, import, or script tag [graph-nexus-features-pdf-export] vs PDF export requires importing PDFKit, with SVG-to-PDFKit optional [graph-nexus-about-security].`
  - **Kiểm tra trang gốc (`data/raw/`):** Mâu thuẫn có thật. `graph-nexus-features-pdf-export.md` ghi *"None. The PDF writer is built into Nexus..."*, còn `graph-nexus-about-security.md` và `third-party-libraries.md` lại ghi *"requires importing PDFKit and optionally SVG-to-PDFKit"*. Tổng cộng `_lint.md` gom được 21 dòng đối chiếu và loại 16 cặp trùng lặp.
- **Chi phí index (`out/index_costs.json`):** **132** calls (110 `fast` + 22 `strong`), **197.826** token vào / **65.181** token ra (**$0.3749**).

## 5. Knowledge graph

Đồ thị đầy đủ gồm **901 node** (`Symbol`: 266, `Feature`: 191, `Page`: 110, `Option`: 92, `Value`: 68, `Component`: 46, `Method`: 39, `Library`: 34, `Mode`: 17, `Event`: 16, `Section`: 11, `Object`: 11) và **2.877 cạnh**:

| Lớp | Quan hệ & số lượng |
|---|---|
| `deterministic` (1.242) | `MENTIONS` (434), `LINKS_TO` (347), `MEMBER_OF` (256), `IN_SECTION` (110), `NEXT` (95) |
| `llm` (500) | `CONFIGURED_BY` (209), `REQUIRES` (108), `PART_OF` (67), `DEFAULT_IS` (56), `ALTERNATIVE_TO` (26), `INCOMPATIBLE_WITH` (13), `IGNORES` (11), `REPLACED_BY` (10) |
| `derived` (1.135) | `MENTIONED_IN` (751), `RELATED` (384) |

- **Tỉ lệ triple bị loại:** sai ontology **0.0%** (0/500), sai evidence **0.0%** (0/500) — `gpt-6-sol` bám sát schema và trích nguyên văn.
- **3 triple hữu ích nhất:**
  1. `PDF chart export -[REQUIRES]-> PDFKit` (`[graph-nexus-about-security]`) — bắt trúng mâu thuẫn ở `q11`.
  2. `map mode -[IGNORES]-> extents` (`[graph-nexus-features-chart-export]`) — nắm gọn tương tác chéo giữa map mode và export.
  3. `bind -[REPLACED_BY]-> on` (`[graph-nexus-basics-events-basics]`) — tóm tắt rõ API thay thế khi nâng cấp.
- **1 triple sai lọt bộ lọc & lý do:** `direct transfers -[REQUIRES]-> selected account` (`[examples-centrality]`, *"Select an account to see its direct transfers here."*). Đây chỉ là thao tác UI trong app demo, không phải phụ thuộc SDK, nhưng vẫn lọt vì hợp kiểu ontology và có trích dẫn thật trên trang.

## 6. GraphRAG

- **`q11` (mâu thuẫn PDF) vs top-6 của `flat`:** Subgraph (`HUB_DEGREE=40`) mở rộng **132 node / 278 cạnh** (42 trang), `textualize()` chọn 6 trang: `pdf-export`, `chart-export`, `api`, `graph-nexus`, `basics-architecture`, `about-security` (**2/3 trang gold**; `--hybrid` kéo thêm `third-party-libraries` thành 3/3, bằng `flat`). Dù `pdf-export` đứng #1, cả `graph` và `hybrid` vẫn trả lời nghiêng về `PDFKit` vì ontology không có quan hệ phủ định *"không cần thư viện"*, và chunk BM25 gắn cho `pdf-export` lại là `Introduction` thay vì `Dependencies`.
- **Bỏ hub cut-off (`HUB_DEGREE`):** Subgraph ở `q11` phình gần gấp đôi lên **218 node / 473 cạnh** (chạm **84/110 trang**, ~76% corpus) qua các hub như `Nexus`, `graph-nexus-api` nhưng không cải thiện chất lượng câu trả lời mà còn tăng nhiễu ứng viên.

## 7. Benchmark

| system | accuracy | gold-page recall | latency (s) | LLM calls | tokens in / out | cost / q (USD) | errors |
|---|---|---|---|---|---|---|---|
| `closed_book` | 32% | 0% | 4.49 | 1.0 | 51 / 331 | 0.0034 | 0 |
| `flat` | 80% | 93% | 1.95 | 1.0 | 999 / 63 | 0.0026 | 0 |
| `agentic` | 88% | 92% | 4.02 | 2.2 | 1943 / 194 | 0.0024 | 0 |
| `wiki` | 66% | 68% | 1.75 | 1.0 | 1227 / 73 | 0.0032 | 0 |
| `graph` | 54% | 64% | 1.73 | 1.0 | 2602 / 61 | 0.0058 | 0 |
| `hybrid` | 88% | 98% | 1.92 | 1.0 | 2814 / 67 | 0.0063 | 0 |

*Theo loại câu:* `single_hop` (`agentic` 92%, `hybrid` 88%, `flat` 85%) · `multi_hop` (`flat`/`agentic`/`wiki`/`hybrid` 88%, `graph` 38%) · `cross_component` (`agentic`/`hybrid` 100%, `flat` 83%) · `aggregation` (`agentic` 100%, `flat`/`graph`/`hybrid` 75%, `wiki` 50%) · `conflict` (`wiki` 100%, còn lại 50%) · `unanswerable` (`wiki`/`graph`/`hybrid` 100%, `flat`/`agentic` 50%).

1. **Hệ thống thắng từng loại:** `agentic` dẫn đầu `single_hop` (92%) và `aggregation` (100%) nhờ `open_page` đọc trọn trang (ở `q07`, `flat` sót `betweenness` nên chỉ 0.5 còn `agentic` 1.0). `agentic` và `hybrid` cùng thắng `cross_component` (100%: `q09` cả hai nối đủ `combos` + `map-mode` trong khi `flat` chỉ 0.5). `wiki` thắng `conflict` (`q11`: 100%) nhờ dòng `CONFLICT:` biên dịch sẵn. `wiki`, `graph`, `hybrid` thắng `unanswerable` (100%, từ chối sạch ở `q25` trong khi `flat`/`agentic` suy diễn nhầm `npm install graph-nexus` đạt 0.0). `graph` thuần yếu ở `single_hop`/`multi_hop` (46%/38%) do hay bỏ sót trang đích (`q04`, `q05` = 0.0).
2. **Recall vs accuracy:** Recall tương quan thuận nhưng **recall = 100% vẫn có thể sai/thiếu**: `q12` cả 5 hệ đều đạt recall 1.0 nhưng chỉ 0.5 vì thiếu gợi ý xuất SVG; `q11` (`flat`/`hybrid`) recall 1.0 vẫn 0.5 vì lấy nhầm chunk `Introduction`; `q21` (`wiki`) recall 1.0 nhưng 0.0 vì bước tóm tắt làm rơi mất danh sách 17 ngôn ngữ.
3. **Điểm hoà vốn:** Chi phí index 1 lần là **$0.3749** (`wiki`) và **$0.9787** (`graph`). Khi hỏi, `flat` tốn **$0.0026/câu** (`agentic` **$0.0024**), còn `wiki` (**$0.0032**), `graph` (**$0.0058**) và `hybrid` (**$0.0063**) đều **đắt hơn trên từng câu** vì ngữ cảnh dài hơn (1.227–2.814 vs 999 token). Do đó **cả `wiki` lẫn `graph` không bao giờ hoà vốn** về token, chỉ đáng trả nếu cần độ phủ `conflict`/`unanswerable`.
4. **Kiểm tra judge & độ tin cậy:** Kiểm tra tay 5 câu (`closed_book/q06`, `flat/q11`, `wiki/q11`, `agentic/q25`, `hybrid/q12`) đồng ý **5/5**. Do judge dùng cùng model `gpt-6-sol` với generator nên có thể ưu ái câu trả lời tự tin/giống văn phong của chính mình (như `closed_book/q06` đoán trúng vẫn được 1.0). Bootstrap 95% CI (1.000 lần trên 25 câu): `agentic - flat` = **+8.0%** (`[+2.0%, +16.0%]`, có ý nghĩa), `hybrid - flat` = **+8.0%** (`[-2.0%, +20.0%]`, chứa 0), `graph - flat` = **-26.0%** (`[-48.0%, -4.0%]`).
5. **Giới hạn:** Cỡ mẫu nhỏ (`n=25`, `conflict` chỉ có 1 câu), chạy 1 lần, judge cùng họ model với generator, và giá USD dùng mức placeholder mặc định (`2/10` và `0.10/0.50`).

## 8. Khuyến nghị

> *"Với bộ tài liệu SDK thật của công ty, tôi sẽ chọn `flat` (heading + BM25) làm mặc định, nâng lên `agentic` cho các luồng cần độ chính xác cao, và chỉ chạy job `wiki` định kỳ để rà soát mâu thuẫn tài liệu. Bởi `flat` không tốn phí index mà đã đạt 80% accuracy ($0.0026/câu, 1.95s), còn `agentic` tăng lên 88% (vượt `flat` có ý nghĩa thống kê với CI `[+2%, +16%]`) với chi phí mỗi câu còn thấp hơn ($0.0024). Ngược lại, `graph` thuần tốn gần $1 index nhưng chỉ đạt 54%, còn `hybrid` dù đạt 88% (1.92s) lại đắt gấp 2.6 lần mỗi câu ($0.0063) so với `agentic`."*

## Bonus — Global Summaries (Louvain Community Search)

- **Triển khai (`kb/graph_rag.py`):** Gom đồ thị (bỏ `SKIP_RELATIONS`) bằng `nx.community.louvain_communities` thành **19 cộng đồng** (`C14` gom `graph-centrality`, `C13` gom `webgl`), tóm tắt bằng `MODEL_FAST` (`max_tokens=4000`, tổng **19 calls**, `68.783 in / 20.622 out`, **$0.0172**), và truy vấn `global_answer()` theo Map-Reduce (`--global`).
- **Đo trên nhóm `aggregation`:** `q07` đạt **1.0** (`recall=1.0`, dùng 2 cộng đồng, 20 calls, `$0.00320`, 8.46s) và `q21` đạt **1.0** (`recall=1.0`, dùng 1 cộng đồng, 20 calls, `$0.00287`, 6.64s) — đạt **100% accuracy / 100% recall** trên nhóm này (so với 75% của `flat`/`graph`/`hybrid` và 50% của `wiki`), giải quyết tốt câu hỏi tổng hợp toàn cụm dù độ trễ (~7–8s) và số call cao hơn.
