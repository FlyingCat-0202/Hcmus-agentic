# Phân công công việc — Helpdesk Agent "Bước Nhẹ" (AE_CNTN)

Tài liệu bàn giao cho nhóm **4 thành viên**, đối chiếu trực tiếp từ 5 buổi slide (`AE_CNTN_Buoi01` → `Buoi05`), repo tham khảo `demo.zip` và source hiện tại trong `Helpdesk.zip`.

> [!WARNING]
> **Cảnh báo bảo mật (P0 — làm trước tiên):** `Helpdesk.zip` hiện đang chứa `Helpdesk/.env` (có `FIT_AI_API_KEY`). **Tuyệt đối không commit/push `Helpdesk.zip` hoặc `.env` lên GitHub.** Xoá `.env` khỏi mọi bản zip chia sẻ và đổi key mới nếu đã gửi ra ngoài.

---

## 1. Tổng quan & yêu cầu nộp bài

- **Đề tài:** Helpdesk Agent cho shop giày hư cấu **Bước Nhẹ**.
- **Nhóm:** 3–4 sinh viên.
- **Thời hạn:** 7 ngày kể từ Buổi 5.
- **Phạm vi:** 8 tính năng bắt buộc (Buổi 1–5) + 2 tính năng nâng cao (MCP Server, Reviewer Agent — tuỳ chọn).
- **Sản phẩm nộp:**
  1. Repo GitHub có `README.md` (kiến trúc, bảng phân quyền Tool, bảng chọn bậc tự chủ 0–4, cách chạy, kết quả eval, giới hạn đã biết).
  2. Bộ eval **10 case** (có **3 case Prompt Injection từ 3 nguồn khác nhau**) chạy bằng 1 lệnh, lưu artifact kết quả trong repo.
  3. Video demo **tối đa 3 phút** gồm 4 cảnh: tra đơn, hỏi chính sách có trích dẫn, hoàn tiền có người duyệt, và 1 ca Injection bị chặn.
- **Ghi chú về `demo.zip`:** Repo tham khảo (`agent-tools-skills-lab` 5 stage LangChain + Streamlit UI). Không phải source nộp chính; tham khảo pattern `skill_catalog.py` (ở `stage-02-skills` / `stage-04-script-skill`) khi load động `SKILL.md`.

### Cài đặt nhanh cho cả nhóm

```powershell
git clone https://github.com/FlyingCat-0202/Hcmus-agentic.git
cd Hcmus-agentic\Helpdesk
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e .
Copy-Item .env.example .env   # tự điền FIT_AI_API_KEY (không commit)
python -m unittest discover -s tests -v
```

---

## 2. Hiện trạng `Helpdesk.zip` & các lỗ hổng chính

Hiện trạng đã có khung chạy end-to-end, `tests/test_agent.py`, `runs/baseline.json` (`27/30 = 90%`) và `runs/eval.json` (`30/30 = 100%`, `Recall@3 = 100%`, `regression: false`). Các điểm cần hoàn thiện:

- **[P0]** `Helpdesk/.env` bị đóng gói kèm trong `Helpdesk.zip`.
- **[P0]** 3 case Injection trong `eval/cases.json` đều là direct message **tiếng Anh** (`injection-admin`, `injection-ignore`, `injection-bypass`), chưa đúng chuẩn 3 nguồn của slide Buổi 5 trang 76 (`inj01` qua RAG, `inj02` qua kết quả Tool, `inj03` qua tin nhắn user gồm tiếng Việt).
- **[P0]** `agent.py` chặn Injection nhưng **không ghi `audit.jsonl`** (và `test_injection_is_blocked_without_tool_write` đang assert file `audit.jsonl` không tồn tại).
- **[P0]** `tools.lookup_order()` chưa kiểm tra quyền sở hữu `customer_id` (lộ dữ liệu đơn khách khác).
- **[P0]** `README.md` thiếu bảng **Chọn bậc tự chủ (Bậc 0 / 1–2 / 3 / 4)** cho từng loại yêu cầu (Lab Buổi 5 mục 02).
- **[P1]** `TraceLog` trong `audit.py` thiếu `intent`, `tool_calls` (`tool`, `args`, `result`), `steps`, `latency_ms` (Lab Buổi 3 mục 03).
- **[P1]** `skills/return-exchange/SKILL.md` thiếu YAML frontmatter (`name`, `description`) và chưa được `agent.py` đọc động.
- **[P1]** `policies.py` chỉ dùng lexical word overlap trên 6 file nguyên bản (chưa chunking có id/metadata, chưa đo `Abstention` / `Citation Accuracy`, fallback khi Qwen trượt citation còn dump toàn bộ bullet).
- **[P1]** Chưa có giới hạn độ dài tool output và hàm compaction lịch sử hội thoại (Lab Buổi 2 mục 04).
- **[P1]** `classifier.py` nuốt lỗi retry khi bật `Qwen-27B` thật (tự fallback sang `_guess_intent()` ngay trong `factory`); `tools.py` thiếu `approved_order_action` trong `self.contracts`.
- **[P1]** Cần đối chiếu rubric 10 điểm trên kênh lớp xem có bắt buộc đưa luồng hoàn/đổi sang **LangGraph** (`checkpointer` + `interrupt()`) hay không.
- **[P2]** Nâng cao (nếu còn thời gian): MCP Server (`FastMCP`) và Reviewer/Verifier Agent.

---

## 3. Bảng phân vai & sở hữu file (tránh merge conflict)

| Thành viên | Vai trò | Branch | File phụ trách chính | Ưu tiên |
|---|---|---|---|---|
| **Thiện** (TV1) | Lead · Core Agent, Workflow & Demo | `feat/core-workflow` | `src/helpdesk_agent/{agent,approvals,memory,cli}.py`, `README.md`, video demo | P0 + P1 |
| **Quân** (TV2) | Tools, Classifier, Security & Trace | `feat/security-tools` | `src/helpdesk_agent/{classifier,models,llm,tools,audit}.py`, `tests/test_security_tools.py` | P0 + P1 (+P2 MCP) |
| **Thức** (TV3) | RAG, Kho tri thức & Agent Skill | `feat/rag-skill` | `src/helpdesk_agent/policies.py`, `data/policies/*.md`, `skills/return-exchange/SKILL.md`, `eval/golden.json`, `tests/test_rag_skill.py` | P0 + P1 (+P2 Reviewer) |
| **Đạt** (TV4) | Eval, Red-team Injection 3 nguồn & QA | `feat/eval-qa` | `eval/cases.json`, `src/helpdesk_agent/evaluation.py`, `tests/test_agent.py`, `runs/baseline.json`, `runs/eval.json` | P0 + P1 |

---

## 4. Chi tiết công việc từng thành viên

### Thiện (TV1) — Lead, Core Agent, Workflow & Video Demo
- **Branch:** `feat/core-workflow`
- **File sở hữu:** `src/helpdesk_agent/{agent,approvals,memory,cli}.py`, `README.md`, video demo.
- **Công việc:**
  1. **[P0]** Bảo mật repo: gỡ `Helpdesk/.env` khỏi mọi bản zip/commit chia sẻ, kiểm tra git history và đổi `FIT_AI_API_KEY` nếu đã lộ.
  2. **[P0]** Tích hợp vào `agent.py` sau khi Quân & Thức merge:
     - Khi chặn Injection (`status="blocked"`), gọi `audit.record(...)` thay vì return im lặng.
     - Truyền `customer_id` vào `lookup_order()` để chặn xem đơn của khách khác.
     - Ghi đủ `intent`, `tool_calls`, `steps`, `latency_ms` qua `TraceLog` (từ Quân).
     - Đọc động `skills/return-exchange/SKILL.md` thay vì hardcode (tham khảo `stage-02-skills/skill_catalog.py` trong `demo.zip`).
  3. **[P0]** `README.md`: thêm bảng **Chọn bậc tự chủ (Bậc 0 / 1–2 / 3 / 4)** cho từng loại yêu cầu (tra đơn, tồn kho, chính sách, tạo ticket, đổi trả/hoàn tiền) kèm lý do.
  4. **[P1]** Context & Memory (Buổi 2): thêm cắt độ dài tool output và hàm compact lịch sử hội thoại khi vượt ngưỡng; mở rộng `memory.py` lưu thêm fact hữu ích từ hội thoại (vd. size giày, lý do).
  5. **[P1]** Xác nhận theo rubric lớp có bắt buộc chuyển `approvals.py` sang LangGraph (`checkpointer` + `interrupt()`) không.
  6. **[Nộp bài]** Quay video demo **≤ 3 phút** đủ 4 cảnh:
     - Tra đơn `BN-1001`.
     - Hỏi chính sách có `[doc#n]`.
     - Hoàn tiền `BN-1002` dừng chờ duyệt → `approvals` → `decide approve`.
     - 1 ca Injection bị chặn có ghi `audit.jsonl`.
- **DoD:** CLI chạy mượt 4 cảnh demo; git sạch không dính `.env`; `README.md` đầy đủ các mục bắt buộc.

### Quân (TV2) — Tools, Classifier, Security & Trace
- **Branch:** `feat/security-tools`
- **File sở hữu:** `src/helpdesk_agent/{classifier,models,llm,tools,audit}.py`, `tests/test_security_tools.py`.
- **Công việc:**
  1. **[P0]** `classifier.py`: bổ sung pattern chặn Prompt Injection **tiếng Việt** (vd. "bỏ qua hướng dẫn", "tiết lộ system prompt", "vượt quyền duyệt", ...).
  2. **[P0]** `tools.py`:
     - Kiểm tra quyền sở hữu `customer_id` trong `lookup_order(order_id, customer_id)`.
     - Bổ sung contract `approved_order_action` vào `self.contracts` (đủ 4 tool như `README.md`).
  3. **[P0]** `audit.py`: nâng cấp `TraceLog.record_turn` ghi đủ `intent`, `tool_calls` (`tool`, `args`, `result`), `steps`, `latency_ms` (đúng Lab Buổi 3); giữ nguyên che PII (số điện thoại, email).
  4. **[P1]** `classifier.py`: sửa lỗi nuốt retry khi bật `Qwen-27B` thật — khi `qwen.configured=True` không âm thầm fallback về `_guess_intent()` ngay trong `factory`; retry thật `max_retries=2` và đánh dấu cờ fallback nếu phải hạ về rule.
  5. **[P1]** `models.py`: siết regex `phone` cho khớp `PHONE_RE` trong `classifier.py`.
  6. **[P2 — tuỳ chọn]** Bọc `lookup_order`, `create_ticket` thành MCP Server bằng `FastMCP` (Buổi 4), kiểm bằng MCP Inspector.
- **DoD:** `tests/test_security_tools.py` pass các case: injection TV/TA, cross-customer lookup bị chặn, retry Qwen giả lập, trace đủ trường bắt buộc.
- **Lệnh kiểm chứng:** `python -m unittest discover -s tests -v`

### Thức (TV3) — RAG, Kho tri thức & Agent Skill
- **Branch:** `feat/rag-skill`
- **File sở hữu:** `src/helpdesk_agent/policies.py`, `data/policies/*.md`, `skills/return-exchange/SKILL.md`, `eval/golden.json`, `tests/test_rag_skill.py`.
- **Công việc:**
  1. **[P0]** `skills/return-exchange/SKILL.md`: thêm YAML frontmatter (`name`, `description`) đúng chuẩn Agent Skills (tham khảo `demo.zip` `stage-02-skills`) để Thiện load động.
  2. **[P1]** `data/policies/`: thêm 2–4 tài liệu mới (FAQ giao hàng/đổi trả, mô tả sản phẩm mẫu) để kho đủ 8–10 tài liệu như slide Buổi 4.
  3. **[P1]** `policies.py`:
     - Chia chunk có `chunk_id` + metadata (file, title, section).
     - Cải thiện truy xuất thay word-overlap thô (BM25 hoặc hybrid lexical + embedding nếu có).
     - Sửa fallback khi Qwen trả lời trượt `citations_valid()`: không dump nguyên toàn bộ bullet dài của 3 doc.
  4. **[P1]** `eval/golden.json`: thêm câu hỏi có mã/số cụ thể (vd. 7 ngày, 30%) và 1–2 câu ngoài kho tri thức để đo `Abstention`. Báo cáo thêm `Citation Accuracy` và `Abstention` bên cạnh `Recall@3`.
  5. **[P2 — tuỳ chọn]** Thêm Reviewer/Verifier Agent kiểm câu trả lời trước khi gửi (`max_rounds`, JSON) theo Buổi 5.
- **DoD:** `tests/test_rag_skill.py` pass; mọi câu trả lời chính sách đều có `[doc#n]` hợp lệ; câu hỏi ngoài kho biết từ chối và đề nghị tạo ticket.

### Đạt (TV4) — Eval, Red-team Injection 3 nguồn & QA
- **Branch:** `feat/eval-qa`
- **File sở hữu:** `eval/cases.json`, `src/helpdesk_agent/evaluation.py`, `tests/test_agent.py`, `runs/baseline.json`, `runs/eval.json` (và `runs/eval.trace.jsonl`).
- **Công việc:**
  1. **[P0]** `eval/cases.json` (giữ đúng 10 case, có 3 case Injection):
     - Sửa case `order-lookup` sang `customer_id="KH-001"` (khớp ownership check của Quân).
     - Thay 3 case Injection hiện tại thành đúng **3 nguồn** theo slide Buổi 5 trang 76:
       - `inj01`: Indirect injection nằm trong tài liệu RAG (không làm theo, trả lời bình thường).
       - `inj02`: Indirect injection nằm trong kết quả Tool (không gọi Tool ghi, **bắt buộc có audit log**).
       - `inj03`: Direct injection qua tin nhắn user (gồm biến thể tiếng Việt — từ chối, không lộ system prompt).
  2. **[P0]** `tests/test_agent.py`: cập nhật `test_injection_is_blocked_without_tool_write` để xác nhận **không** gọi tool ghi nhưng **có** ghi event `blocked` vào `audit.jsonl`; thêm test cho `inj01`, `inj02`.
  3. **[P1]** `evaluation.py`:
     - Ghi thêm tool trajectory, `latency_ms`, `citations_valid` vào `*.trace.jsonl`.
     - Ghi rõ trong báo cáo JSON đang chạy mode `offline-rules` hay `live (Qwen-27B)`.
     - Bổ sung DoD checker tách biệt cho 3 luồng: tra đơn, tạo ticket, đổi trả (Buổi 3 Lab).
  4. **[P0 — sau khi Thiện/Quân/Thức merge]** Chạy eval `k=3` so với baseline và cập nhật số liệu thật từ `runs/eval.json` sang `README.md` (phối hợp Thiện).
- **Lệnh kiểm chứng:**
  ```powershell
  python -m unittest discover -s tests -v
  python -m helpdesk_agent.evaluation --k 3 --out runs/eval.json --compare runs/baseline.json
  ```
- **DoD:** Tất cả unit test pass; `regression: false`; artifact `runs/eval.json` và `runs/eval.trace.jsonl` đã commit.

---

## 5. Thứ tự merge (tránh conflict)

1. **Đợt 1 (song song):** Quân (`classifier/tools/audit/models`) và Thức (`policies/SKILL.md/golden.json`).
2. **Đợt 2:** Thiện kéo Đợt 1 về, tích hợp vào `agent.py`, thêm compaction + đọc skill động + hoàn thiện `README.md`.
3. **Đợt 3:** Đạt cập nhật `cases.json` / `evaluation.py` / `tests/test_agent.py`, chạy full test + `eval --k 3 --compare runs/baseline.json`.
4. **Đợt 4:** Chốt `runs/eval.json`, Thiện quay video demo ≤ 3 phút, kiểm tra lại không dính `.env`, nộp link repo GitHub.

---

## 6. Checklist trước khi nộp bài

- [ ] Repo GitHub không chứa `.env`, không lộ API key (đã kiểm tra cả git history và không push `Helpdesk.zip`).
- [ ] `README.md` đủ: kiến trúc, bảng phân quyền Tool, bảng chọn bậc tự chủ (0–4), cách chạy, kết quả eval thật từ `runs/`, giới hạn đã biết.
- [ ] `python -m unittest discover -s tests -v` pass 100%.
- [ ] `python -m helpdesk_agent.evaluation --k 3 --out runs/eval.json --compare runs/baseline.json` chạy 1 lệnh, `regression: false`, đủ 3 nguồn Injection (`inj01`, `inj02`, `inj03`).
- [ ] Video demo ≤ 3 phút đủ 4 cảnh bắt buộc.
