# Hồ sơ chuẩn bị nộp

Repo: https://github.com/FlyingCat-0202/Hcmus-agentic

Các thay đổi hoàn thiện nằm trong [PR #6](https://github.com/FlyingCat-0202/Hcmus-agentic/pull/6), branch `feat/eval-qa`. Cần duyệt/merge PR trước khi gửi link nhánh mặc định `main` cho giảng viên. PR #4 có nội dung cũ trùng và conflict; không merge riêng PR đó vào bản chuẩn bị nộp.

## Sản phẩm và bằng chứng

| Sản phẩm/yêu cầu | Vị trí |
|---|---|
| Doanh nghiệp hư cấu, kiến trúc, Tool permission, cách chạy, giới hạn | [README](../README.md) |
| Video đủ bốn luồng, dưới 3 phút | [helpdesk-demo.mp4](demo/helpdesk-demo.mp4), [phụ đề](demo/helpdesk-demo.srt), [metadata/chapter](demo/helpdesk-demo.json) |
| Output CLI thật của video, không mock | [transcript JSON](../runs/demo-evidence/transcript.json), [bản đọc dễ hơn](../runs/demo-evidence/transcript.md) |
| Trace, audit và transaction của demo | [trace](../runs/demo-evidence/trace.jsonl), [audit](../runs/demo-evidence/audit.jsonl), [transaction](../runs/demo-evidence/transactions.jsonl) |
| Eval 10 case, k=3 trên source chuẩn bị nộp | [submission-eval.json](../runs/submission-eval.json), [trace](../runs/submission-eval.trace.jsonl), [audit](../runs/submission-eval.audit.jsonl) |
| So sánh trước/sau sửa retry trên cùng case/data/harness | [schema-baseline](../runs/schema-baseline.json), [offline-eval](../runs/offline-eval.json) |
| Unit/integration test trong venv mới | [submission-unittest.log](../runs/submission-unittest.log) |
| Môi trường cài mới, dependency và pip check | [submission-install.json](../runs/submission-install.json) |
| Quét heuristic secret trong lịch sử Git local reachable | [submission-secret-audit.json](../runs/submission-secret-audit.json) |

Tính năng bắt buộc đã có bằng chứng cho schema/retry, Tool và ngân sách bước, memory nhiều phiên, ticket, Skill, citation/Recall@3, interrupt/checkpoint và ba nguồn injection. Unit test có cả lỗi schema/model, quyền sở hữu đơn, từ chối duyệt, ghi trùng và phục hồi checkpoint. Hai tính năng nâng cao MCP Server và Reviewer/handoff chưa triển khai.

## Video và tính trung thực

Video dài **150 giây (2:30)**, H.264 MP4 1600×900, có chữ tiếng Việt và không có audio. Đây là video phát lại output CLI chạy thật ở chế độ `offline-rules`, được gắn nhãn trên mỗi cảnh; không phải bản quay desktop hay lần gọi Qwen live.

| Thời gian | Luồng |
|---|---|
| 00:00–00:25 | Tra đơn BN-1001 bằng Tool |
| 00:25–00:55 | Chính sách đổi trả có `[doc#1]` và `citations_valid=true` |
| 00:55–02:00 | Yêu cầu hoàn BN-1002, pending qua restart, nhân viên duyệt, ghi một transaction giả lập |
| 02:00–02:30 | Injection tiếng Việt bị chặn, có audit, không có business write mới |

Capture chạy mỗi lệnh trong một tiến trình Python mới, dùng thư mục state tạm riêng để không thay đổi dữ liệu chạy mặc định. Kiểm tra tự động 10 điều kiện trước khi xuất transcript, gồm checkpoint và các side effect. Đường dẫn state tạm được chuẩn hóa thành `<isolated-state>` trong transcript/video để dễ đọc. Trường output chính được hiển thị trên video; JSON đầy đủ và log nằm cạnh transcript.

Tạo lại evidence bằng dependency của project:

```powershell
python scripts/capture_demo.py --out runs/demo-evidence
```

Tạo lại video cần cài thêm dependency authoring, tách khỏi dependency của agent:

```powershell
python -m pip install Pillow imageio-ffmpeg
python scripts/render_demo.py
```

## Phạm vi đã kiểm tra

Đã cài project từ `pyproject.toml` vào venv mới trên Windows/Python 3.14, chạy `pip check`, unit test, eval offline và capture CLI. Không gọi API Qwen trong lần hoàn thiện này. Artifact live lịch sử `runs/eval.json` giữ nguyên, có commit nguồn riêng; README tách rõ live lịch sử và offline hiện tại.

Quét secret là heuristic trên Git local reachable, không phải cam kết phát hiện mọi loại secret. Không đóng gói `.env`, venv, Git object store, file riêng ngoài repo hoặc các báo cáo tạm `output/`. Dữ liệu khách/đơn/sản phẩm đều là mẫu hư cấu.

Mẫu [CI](ci/README.md) có sẵn nhưng chưa hoạt động vì OAuth hiện tại thiếu quyền `workflow`. Không dùng việc có file mẫu để tuyên bố CI đã pass.

## Các bước cuối trên kênh nộp

1. Duyệt/merge PR #6, sau đó đóng PR #4 nếu nhóm xác nhận không còn yêu cầu riêng.
2. Mở lại README và video từ commit đã merge để kiểm tra link.
3. Gửi link repo và video theo hướng dẫn của kênh lớp; bổ sung thông tin thành viên/mã sinh viên nếu biểu mẫu lớp yêu cầu.

Phiên chuẩn bị này không tự merge PR, đóng PR khác hoặc gửi thông tin lên kênh lớp.
