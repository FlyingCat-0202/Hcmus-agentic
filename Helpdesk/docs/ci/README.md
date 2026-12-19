# Mẫu GitHub Actions

`helpdesk.yml` kiểm tra cài editable, `pip check`, unit test, eval offline k=3 và bốn luồng demo trên Python 3.11/3.12. Mẫu dùng các action theo hướng dẫn chính thức: [checkout](https://github.com/actions/checkout), [setup-python](https://github.com/actions/setup-python), [upload-artifact](https://github.com/actions/upload-artifact).

**Trạng thái: chưa kích hoạt.** GitHub đã từ chối push file vào `.github/workflows/` vì OAuth App hiện tại thiếu scope `workflow`. Đã chuyển mẫu vào thư mục tài liệu và push thành công phần source/demo; chưa có kết quả CI từ mẫu này.

Để kích hoạt, người có quyền workflow trên repo sao chép file thành `.github/workflows/helpdesk.yml`, commit/push, rồi xem tab Actions. Không cần API key trong job: tất cả kiểm tra đều chạy offline. CI là phần hỗ trợ bổ sung; bằng chứng kiểm tra local được lưu trong `runs/submission-*`.
