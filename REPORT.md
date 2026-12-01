# Báo cáo Lab Day 17 — Agent Knowledge Base

> Sao chép tệp này thành `REPORT.md` ở gốc repo. Tối đa 4 trang. Mỗi nhận định nên dẫn về một con số hoặc một câu hỏi cụ thể (`q11`, `q14`…).

**Họ tên:** Vũ Xuân Bách · **MSSV:** 2A202603803 · **Provider / model:** `LLM_PROVIDER=openai`, `MODEL_STRONG=gpt-6-sol`, `MODEL_FAST=gpt-6-luna`

## 0. Đọc repo (mục 0.1)

1. Vì sao benchmark công bằng giữa các hệ thống? Token của các thread song song được cộng vào đâu?
   - Benchmark công bằng vì cả 5 hệ thống có retrieval đều dùng chung một hàm gọi model (`llm.chat`) và bước trả lời cuối giống hệt nhau (cùng `generate()`, cùng prompt hệ thống `ANSWER_SYSTEM`, cùng model mạnh và giới hạn độ dài). Thứ duy nhất thay đổi là phần ngữ cảnh tìm được đưa cho model đọc. Ngoài ra, khi gọi lại từ cache, hệ thống vẫn cộng đủ số token và thời gian phản hồi gốc nên số liệu giữa các lần chạy vẫn nhất quán.
   - Khi chạy đa luồng qua `imap()`/`pmap()`, mỗi luồng con có một bộ đếm `Usage` riêng để không bị ghi đè lên nhau. Trước khi làm xong việc, luồng con sẽ gom toàn bộ số lượt gọi, token và thời gian của mình cộng dồn về bộ đếm của luồng cha đang điều phối.

2. Metadata của một trang trong `data/raw/`; `prev/next`, `links`, `symbols` dùng ở phần nào?
   - Mỗi trang trong `data/raw/` lưu 7 thông tin đầu trang gồm: `url`, `title`, `section`, `prev`, `next`, `links` và `symbols` (khi nạp bằng `load_pages()` sẽ có thêm `slug` và nội dung `markdown`).
   - Về nơi sử dụng: `prev/next` và `links` giúp agent lần theo các trang liên quan ở Part 3 (`tool_follow_links`) và dùng để nối các trang với nhau trong Knowledge Graph ở Part 5–6 (`NEXT`, `LINKS_TO`). Còn `symbols` dùng để thống kê các hàm API phổ biến ở Part 1, tạo các nút/cạnh API sẵn có trong đồ thị ở Part 5 (`MENTIONS`, `MEMBER_OF`, gián tiếp tạo `RELATED`), và làm điểm xuất phát khi tìm kiếm trên đồ thị ở Part 6.

3. Các loại câu hỏi trong `questions.json`; loại nào bạn đoán flat RAG sẽ thua (ghi lại để đối chiếu ở mục 7)?
   - Bộ dữ liệu gồm 25 câu hỏi chia thành 6 loại: `single_hop` (13 câu), `multi_hop` (4 câu), `cross_component` (3 câu), `aggregation` (2 câu), `conflict` (1 câu) và `unanswerable` (2 câu).
   - **Dự đoán:** Tôi đoán flat RAG sẽ yếu nhất ở các loại `cross_component` và `conflict` vì hệ thống chỉ tìm kiếm một lần lấy 6 đoạn ngắn (`k=6`), nên các đoạn trùng từ khóa ở một trang chính rất dễ chiếm hết chỗ. Với `cross_component`, truy vấn có thể thiếu mảnh ghép từ thành phần còn lại; còn với `conflict` (`q11`), mô hình dễ chỉ nhận được thông tin từ một trang và bỏ sót trang còn lại đang nói ngược lại, dẫn đến kết luận phiến diện thay vì chỉ ra mâu thuẫn.

## 1. Khám phá corpus

| Section | Số trang |
|---|---|
| `timeline-js` | 24 |
| `timeline-react` | 21 |
| `examples` | 13 |
| `features` | 12 |
| `installing` | 10 |
| `basics` | 8 |
| `best-practices` | 7 |
| `integrations` | 6 |
| `about` | 5 |
| `graph-nexus` | 3 |
| `site` | 1 |

Trang dài nhất / ngắn nhất: `graph-nexus-timeline-js-api` (41.246 ký tự) / `examples-teammessages` (105 ký tự) · Số cặp gần trùng: 16 cặp (`timeline-js` và `timeline-react`, Jaccard 5-word shingles ≥ 0.5) · Top symbol: `Chart.load` (12 trang), `Chart.layout` (10 trang), `Chart.foreground` (8 trang).

Nhận xét (2–4 câu): đặc điểm nào làm chunk-level retrieval khó?
- Bộ tài liệu có tới 16 cặp trang gần như giống hệt nhau giữa `timeline-js` và `timeline-react` (có cặp giống tới 97.8%), nên khi tìm kiếm top-k theo từng đoạn ngắn, kết quả rất dễ bị lặp lại cùng một nội dung từ cả hai bản mà bỏ sót trang khác. Ngoài ra, kiến thức về một API hay tính năng lại không nằm gọn một chỗ mà rải ra nhiều trang tách biệt chẳng hạn `Chart.load` xuất hiện ở 12 trang hay `Chart.layout` ở 10 trang, chưa kể các quy định chung nằm ở `about` còn chi tiết tính năng nằm ở `features`. Cộng thêm việc độ dài các trang chênh lệch quá lớn (từ 105 lên tới 41.246 ký tự), việc chỉ cắt đoạn rồi lấy top-k một lần rất dễ bị thiếu ngữ cảnh hoặc đứt mạch thông tin.

## 2. Chunking, BM25, flat RAG

| Câu hỏi | Gold page | `fixed` top-6 có gold? | `heading` top-6 có gold? |
|---|---|---|---|
| `q01` (`single_hop`) | `graph-nexus-integrations-webgl` | Có (1/1, hạng 1) | Có (1/1, hạng 1) |
| `q09` (`cross_component`) | `graph-nexus-basics-map-mode`, `graph-nexus-basics-combos` | Thiếu (1/2, hạng 2) | Thiếu (1/2, hạng 1) |
| `q10` (`cross_component`) | `graph-nexus-features-3d-view`, `graph-nexus-basics-map-mode` | Thiếu (1/2, hạng 3) | Thiếu (1/2, hạng 1) |
| `q11` (`conflict`) | `graph-nexus-features-pdf-export`, `graph-nexus-about-security`, `graph-nexus-integrations-third-party-libraries` | Thiếu (2/3, sót `pdf-export`) | **Đủ (3/3)** (hạng 6, 2, 1) |
| `q14` (`cross_component`) | `graph-nexus-timeline-react-migration`, `graph-nexus-timeline-js-migration` | Đủ (2/2, hạng 2 & 1) | Đủ (2/2, hạng 2 & 1) |
| `q18` (`multi_hop`) | `graph-nexus-about-deprecation-process`, `graph-nexus-installing-upgrading` | Thiếu (1/2, hạng 2) | Thiếu (1/2, hạng 4) |

Vì sao breadcrumb và tokenizer tách `camelCase` giúp BM25?
- Trong tài liệu kỹ thuật, nhiều mục con không tự nhắc lại tên chủ đề chính — ví dụ mục `Dependencies` của trang `PDF Export` chỉ viết *"None. The PDF writer is built into Nexus..."* mà không lặp lại từ `PDF`. Việc gắn thêm breadcrumb (`PDF Export > Dependencies`) vào đầu mỗi đoạn giúp BM25 giữ được ngữ cảnh của trang và tiêu đề mục, đồng thời chia đoạn ngắn gọn theo heading (trung vị 386 ký tự so với 1200 ký tự của `fixed`) nên từ khóa đúng không bị loãng bởi các đoạn xung quanh.
- Còn tokenizer tách dấu chấm và `camelCase` (chẳng hạn tách `GraphNexus.webGLSupport` thành cả cụm gốc lẫn `graph`, `nexus`, `web`, `gl`, `support`, hoặc `selfLinks` thành `self`, `links`) giúp câu hỏi viết bằng ngôn ngữ tự nhiên (như *"WebGL support"*, *"self links"*) vẫn khớp được chính xác với tên hàm và tùy chọn API trong tài liệu.

## 3. Agentic loop

| Câu | Số bước | Chuỗi hành động | Dừng vì |
|---|---|---|---|
| `q01` (dừng ngay bước 1) | 1 | `answer()` | Judge đánh giá ngữ cảnh ban đầu đã đủ (`sufficient=True`) |
| `q07` (cần mở rộng thêm, dùng `open_page` thay vì `follow_links`) | 2 | `open_page(graph-nexus-features-graph-centrality)` → `answer()` | Sau khi đọc toàn trang, ngữ cảnh đã đủ (`sufficient=True`) |
| `q24` (`unanswerable`) | 2 | `search(commercial Nexus license cost...)` → `search(Nexus commercial license pricing...)` (`added=0`) | Bị kẹt (lần tìm thứ 2 không thêm được đoạn mới, `sufficient=False`) |
| `q25` (`unanswerable`) | 4 | `search` × 3 → `answer()` | Chạy hết `max_steps=4` vẫn thiếu thông tin (`sufficient=False`) |

Agentic tốn thêm bao nhiêu lời gọi LLM / token so với flat?
- Trong khi `flat` luôn chỉ tốn đúng **1 lần gọi** model mạnh (`generate()`), `agentic` tốn **`steps + 1` lần gọi** (`steps` lần gọi model nhanh để đánh giá + 1 lần model mạnh để trả lời): ít nhất là **2 lần gọi** (như `q01`: `901 in / 120 out` token so với `549 in / 37 out` của `flat`), tăng lên **3 lần gọi** khi phải mở thêm trang hoặc tìm lại (`q07`: `4001 in / 535 out`, `q24`: `2580 in / 169 out`), và tới **5 lần gọi** khi đi hết 4 bước (`q25`: `4951 in / 928 out` so với `814 in / 116 out` của `flat`). Nhờ `tool_search` chỉ lấy `k=4` (thay vì `k=6` ở `flat`) và phần đánh giá dùng model nhanh giá rẻ, chi phí USD ở câu 1 bước có thể tương đương hoặc thấp hơn chút, nhưng ở câu nhiều bước hay `open_page` thì lượng token đầu vào tăng gấp 4–6 lần.

## 4. Compiled wiki

- Dòng `CONFLICT:` tìm được (trích nguyên văn) và kết quả kiểm tra trên trang gốc:
  - Trong `data/wiki/export.md` (và gom tại `data/wiki/_lint.md`), wiki phát hiện nguyên văn dòng:
    `CONFLICT: PDF export is built in and requires no extra dependency, import, or script tag [graph-nexus-features-pdf-export] vs PDF export requires importing PDFKit, with SVG-to-PDFKit optional [graph-nexus-about-security].`
  - **Kiểm tra lại trên trang gốc (`data/raw/`):** Mâu thuẫn này là có thật. Trang `graph-nexus-features-pdf-export.md` (mục *Dependencies*) ghi rõ *"None. The PDF writer is built into Nexus, so there is nothing extra to install, import or load with a script tag"*, trong khi trang `graph-nexus-about-security.md` lại chú thích *"Using PDF chart export requires importing PDFKit and optionally SVG-to-PDFKit as third-party plugins"* (cùng nội dung với trang `graph-nexus-integrations-third-party-libraries.md`). Ngoài ra, quá trình biên dịch còn gom được tổng cộng 21 dòng đối chiếu mâu thuẫn tương tự vào `_lint.md` và lọc ra 16 cặp trang gần trùng giữa `timeline-js` và `timeline-react`.
- Chi phí index wiki (`out/index_costs.json`): **132** lời gọi LLM (110 lượt tóm tắt trang bằng model nhanh + 22 lượt biên dịch chủ đề bằng model mạnh), **197.826** token vào / **65.181** token ra (ước tính **$0.3749** theo bảng giá cấu hình).

## 5. Knowledge graph

Tổng cộng đồ thị đầy đủ có **901 node** và **2.877 cạnh** (trong đó node gồm `Symbol`: 266, `Feature`: 191, `Page`: 110, `Option`: 92, `Value`: 68, `Component`: 46, `Method`: 39, `Library`: 34, `Mode`: 17, `Event`: 16, `Section`: 11, `Object`: 11).

| Loại node / quan hệ | Số lượng | Lớp |
|---|---|---|
| `MENTIONS` (`Page -> Symbol`) | 434 | `deterministic` |
| `LINKS_TO` (`Page -> Page`) | 347 | `deterministic` |
| `MEMBER_OF` (`Symbol -> Object`) | 256 | `deterministic` |
| `IN_SECTION` (`Page -> Section`) | 110 | `deterministic` |
| `NEXT` (`Page -> Page`) | 95 | `deterministic` |
| `CONFIGURED_BY` | 209 | `llm` |
| `REQUIRES` | 108 | `llm` |
| `PART_OF` | 67 | `llm` |
| `DEFAULT_IS` | 56 | `llm` |
| `ALTERNATIVE_TO` | 26 | `llm` |
| `INCOMPATIBLE_WITH` | 13 | `llm` |
| `IGNORES` | 11 | `llm` |
| `REPLACED_BY` | 10 | `llm` |
| `MENTIONED_IN` (`Entity/Symbol -> Page`) | 751 | `derived` |
| `RELATED` (`Page <-> Page`, ≥ 2 thực thể chung) | 384 | `derived` |

- Tỉ lệ triple bị loại: sai ontology **0.0%** (0/500), sai evidence **0.0%** (0/500). Model `gpt-6-sol` tuân thủ chặt danh sách loại thực thể, quan hệ đóng và trích dẫn nguyên văn từ trang nên toàn bộ 500 triple trích được đều vượt qua bộ lọc.
- 3 triple hữu ích nhất:
  1. `PDF chart export -[REQUIRES]-> PDFKit` (`[graph-nexus-about-security]`, *"Using PDF chart export requires importing PDFKit and optionally SVG-to-PDFKit as third-party plugins."*) — giúp bắt trực tiếp mâu thuẫn về thư viện xuất PDF ở `q11`.
  2. `map mode -[IGNORES]-> extents` (`[graph-nexus-features-chart-export]`, *"The `extents` option is ignored and Nexus always generates the on-screen view of the chart."*) — nắm bắt chính xác tương tác chéo giữa chế độ bản đồ và tuỳ chọn export.
  3. `bind -[REPLACED_BY]-> on` (`[graph-nexus-basics-events-basics]`, *"It has been replaced with events system using `on()`"*) — tóm gọn thông tin nâng cấp/migration API chỉ trong một cạnh.
- 1 triple sai lọt qua bộ lọc, và vì sao lọt:
  - `direct transfers -[REQUIRES]-> selected account` (`[examples-centrality]`, *"Select an account to see its direct transfers here."*). Đây chỉ là thao tác bấm chọn của người dùng trên giao diện demo chứ không phải một sự phụ thuộc kỹ thuật của SDK. Tuy nhiên triple này vẫn lọt qua bộ lọc vì quan hệ `REQUIRES` và kiểu thực thể đều hợp lệ về mặt hình thức trong ontology, còn câu trích dẫn thì có thật nguyên văn trên trang nên `evidence_ok()` vẫn trả về `True` (bộ lọc không kiểm tra được việc gán nhầm ngữ nghĩa thao tác UI thành phụ thuộc API).

## 6. GraphRAG

- `q11`: trang nào lọt vào subgraph? So với top-6 của `flat`:
  - Subgraph (`HUB_DEGREE=40`) mở rộng được **132 node / 278 cạnh** và chạm tới **42 trang**, sau đó `textualize()` chọn top-6 trang gồm: `graph-nexus-features-pdf-export`, `graph-nexus-features-chart-export`, `graph-nexus-api`, `graph-nexus`, `graph-nexus-basics-architecture`, `graph-nexus-about-security`.
  - So với top-6 của `flat` (`third-party-libraries`, `about-security`, `basics-architecture`, `graph-nexus`, `chart-export`, `pdf-export`): `flat` đưa được cả **3/3 trang gold** vào top-6, còn `graph` thuần đưa được **2/3 trang gold** (sót `third-party-libraries` do bị `graph-nexus-api` chiếm chỗ; bật `--hybrid` thì gom đủ 3/3). Tuy vậy, ở `q11`, cả `graph` và `hybrid` lại bỏ sót mâu thuẫn giống `flat`: ontology chỉ trích được các cạnh khẳng định `REQUIRES PDFKit`, còn `textualize()` khi gắn mỗi trang 1 chunk lại chọn trúng đoạn `PDF Export > Introduction` thay vì đoạn `PDF Export > Dependencies` (*"None. The PDF writer is built into Nexus..."*).
- Bỏ hub cut-off thì sao (số node, chất lượng câu trả lời):
  - Khi bỏ giới hạn `HUB_DEGREE=40`, subgraph ở `q11` phình từ **132 node / 278 cạnh (42 trang)** lên **218 node / 473 cạnh (84 trang)** — tức lan qua gần 76% toàn bộ corpus thông qua các nút bậc cao như `Nexus` hay `graph-nexus-api`. Số node và cạnh tăng gần gấp đôi nhưng chất lượng câu trả lời không tốt hơn, trái lại còn làm loãng tập trang ứng viên bởi nhiều trang ít liên quan.

## 7. Benchmark

Dán bảng chính từ `out/benchmark.md`:

| system | accuracy | gold-page recall | latency (s) | LLM calls | tokens in / out | cost / q (USD) | errors |
|---|---|---|---|---|---|---|---|
| `closed_book` | 32% | 0% | 4.49 | 1.0 | 51 / 331 | 0.0034 | 0 |
| `flat` | 80% | 93% | 1.95 | 1.0 | 999 / 63 | 0.0026 | 0 |
| `agentic` | 88% | 92% | 4.02 | 2.2 | 1943 / 194 | 0.0024 | 0 |
| `wiki` | 66% | 68% | 1.75 | 1.0 | 1227 / 73 | 0.0032 | 0 |
| `graph` | 54% | 64% | 1.73 | 1.0 | 2602 / 61 | 0.0058 | 0 |
| `hybrid` | 88% | 98% | 1.92 | 1.0 | 2814 / 67 | 0.0063 | 0 |

Accuracy theo loại câu (`out/benchmark.md`): `single_hop` (`agentic` 92%, `hybrid` 88%, `flat` 85%) · `multi_hop` (`flat`/`agentic`/`wiki`/`hybrid` cùng 88%, `graph` 38%) · `cross_component` (`agentic`/`hybrid` 100%, `flat` 83%) · `aggregation` (`agentic` 100%, `flat`/`graph`/`hybrid` 75%, `wiki` 50%) · `conflict` (`wiki` 100%, các hệ khác 50%) · `unanswerable` (`wiki`/`graph`/`hybrid` 100%, `flat`/`agentic` 50%).

1. Hệ thống thắng ở từng loại câu, và vì sao (1–2 câu cụ thể làm dẫn chứng):
   - `agentic` dẫn đầu `single_hop` (92%) và `aggregation` (100%): nhờ bước `judge` gọi `open_page` đọc trọn trang khi chunk bị cắt thiếu (ví dụ ở `q07`, `flat` bỏ sót `betweenness` nên chỉ được 0.5, còn `agentic` đọc cả trang centrality và đạt 1.0).
   - `agentic` và `hybrid` cùng thắng `cross_component` (100%): ở `q09`, `flat` chỉ kéo được trang `map-mode` (0.5 điểm) còn `hybrid` và `agentic` nối thêm được trang `combos` để đạt 1.0.
   - `wiki` thắng tuyệt đối ở `conflict` (`q11`: 100%): nhờ quá trình biên dịch trước đã đặt fact từ nhiều trang cạnh nhau và sinh dòng `CONFLICT:`, trong khi `flat`, `agentic`, `graph` và `hybrid` đều chỉ báo một phía `PDFKit` (0.5 điểm).
   - `wiki`, `graph` và `hybrid` thắng `unanswerable` (100%): cả ba từ chối sạch ở `q25` (cài Nexus cho Svelte), còn `flat` và `agentic` kéo nhầm trang `timeline-js-getting-started` rồi tự suy ra `npm install graph-nexus` (0.0 điểm). Ở `single_hop` và `multi_hop`, `graph` thuần tụt sâu (46% và 38%) vì `textualize()` hay bỏ sót trang đích (như `q04`, `q05` đạt 0.0).
2. Recall có giải thích được accuracy không? Trường hợp recall cao mà vẫn sai:
   - Nhìn chung recall tương quan thuận với accuracy (`closed_book` 0% → 32%, `graph` 64% → 54%, `hybrid` 98% → 88%), nhưng **recall = 100% vẫn không đảm bảo đúng hoàn toàn**.
   - Nhiều ca đạt `recall = 1.0` nhưng chỉ được `0.5` hoặc `0.0`: ở `q12`, cả 5 hệ có retrieval đều lấy đúng trang `pdf-export` (`recall = 1.0`) nhưng chỉ đạt `0.5` vì thiếu chunk khuyên xuất SVG cho Unicode; ở `q11`, `flat` và `hybrid` có `recall = 1.0` nhưng chọn sai chunk hoặc bị nghiêng về `PDFKit` (`0.5`); đặc biệt ở `q21`, `wiki` có `recall = 1.0` (nhờ regex bắt `[slug]`) nhưng bị `0.0` vì bước tóm tắt wiki đã nén mất danh sách 17 ngôn ngữ không hỗ trợ.
3. Điểm hoà vốn của wiki / graph (cách tính và kết quả):
   - Chi phí index trả trước 1 lần: `wiki` = **$0.3749**, `graph` = **$0.9787**.
   - Chi phí mỗi câu hỏi: `flat` = **$0.0026**, `agentic` = **$0.0024**, trong khi `wiki` = **$0.0032** (đắt hơn `flat` `$0.0006/câu`), `graph` = **$0.0058** (đắt hơn `$0.0032/câu`), và `hybrid` = **$0.0063** (đắt hơn `$0.0037/câu`).
   - Vì lượng token đầu vào ở `wiki` (1227) và `graph`/`hybrid` (2602–2814) lớn hơn `flat` (999), **tiết kiệm chi phí mỗi câu là số âm nên `wiki` và `graph` không bao giờ hoà vốn** về tiền token so với `flat` hay `agentic` — chi phí index chỉ bù được bằng giá trị chất lượng ở ca `conflict` (`wiki`) hoặc `unanswerable`/`cross_component` (`hybrid`).
4. Kiểm tra tay 5 câu: đồng ý với judge **5/5**. (Đã kiểm tra `closed_book/q06`: 1.0, `flat/q11`: 0.5, `wiki/q11`: 1.0, `agentic/q25`: 0.0, `hybrid/q12`: 0.5). Thiên lệch có thể có khi judge cùng model (`gpt-6-sol`) với generator: judge có thể dễ tính hơn với cách diễn đạt quen thuộc của chính mình (như `closed_book/q06` đoán trúng theo kiến thức đồ thị chung vẫn được 1.0) hoặc ưu tiên câu trình bày mạch lạc dài hơn.
   - **Khoảng tin cậy 95% bằng bootstrap (1.000 lần lấy mẫu lại trên 25 câu):** `agentic - flat` = **+8.0%** (`[+2.0%, +16.0%]`, không chứa 0 → có ý nghĩa); `hybrid - flat` = **+8.0%** (`[-2.0%, +20.0%]`, chứa 0 → chưa đủ bằng chứng hơn `flat`); `wiki - flat` = **-14.0%** (`[-34.0%, +4.0%]`, chứa 0); `graph - flat` = **-26.0%** (`[-48.0%, -4.0%]`, kém hơn rõ rệt); `hybrid - graph` = **+34.0%** (`[+16.0%, +54.0%]`, không chứa 0).

Giới hạn của kết quả (cỡ mẫu, số lần chạy, giá token có thật hay placeholder): cỡ mẫu nhỏ (25 câu, đặc biệt `conflict` chỉ có `n=1`, `aggregation` `n=2`), mỗi câu chỉ chạy 1 lần, `judge` dùng cùng model với `generator`, và đơn giá USD trong `.env` là mức placeholder mặc định (`2/10` cho strong, `0.10/0.50` cho fast).

## 8. Khuyến nghị

> *"Với một bộ tài liệu SDK thật của công ty, tôi sẽ chọn **`flat` (heading + BM25) làm nền tảng mặc định, nâng lên `agentic` cho các luồng hỏi đáp cần độ chính xác cao, và chỉ chạy thêm job biên dịch `wiki` định kỳ nếu cần phát hiện tài liệu mâu thuẫn** vì với chi phí index bằng 0, `flat` đã đạt 80% accuracy (93% recall) ở mức $0.0026/câu và ~2 giây, còn `agentic` đẩy accuracy lên 88% (với CI 95% `[+2%, +16%]` so với `flat`) mà chi phí mỗi câu thậm chí thấp hơn ($0.0024/câu nhờ `k=4` và model `fast` rẻ). Trong khi đó, `graph` thuần chỉ đạt 54% và tốn tới $0.98 tiền index cộng thêm $0.0058/câu (không bao giờ hòa vốn), còn `hybrid` dù đạt 88% và phản hồi nhanh hơn `agentic` (1.92s vs 4.02s) lại đắt gấp 2.6 lần mỗi câu ($0.0063) và chưa cho thấy chênh lệch có ý nghĩa thống kê so với `flat`."*
