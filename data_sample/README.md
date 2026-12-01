# Dữ liệu lịch sử rút gọn

`historical_quotes.jsonl` là dữ liệu SSI thật đã được lấy mẫu: giữ quote cuối cùng
của từng mã VN30 trong mỗi phút. File không chứa khóa API, tài khoản, danh mục cá
nhân hoặc payload WebSocket thô.

`vn30.json` chứa danh sách mã và tên doanh nghiệp tối thiểu để một database mới
có thể hiển thị, tìm kiếm và chọn mã trước lần đồng bộ SSI đầu tiên.

Dữ liệu này được ứng dụng tự động đọc khi chạy từ một bản clone sạch, nhờ đó các
ngày lịch sử, heatmap spread và baseline chấm điểm vẫn hiển thị mà không cần đưa
các file raw hàng trăm MB lên GitHub.

Tạo lại file sau phiên giao dịch:

```powershell
python tools\compact_history.py --publish-sample
```

Collector tự tổng hợp phiên đã hoàn tất trước khi kết nối luồng của ngày mới.
Archive raw chỉ bị xóa sau khi file compact được ghi nguyên tử và xác minh rằng
toàn bộ khóa `mã + ngày + phút` đã được bảo toàn.

Phạm vi của bản hiện tại được ghi trong `historical_quotes.manifest.json`:
25/11 là phiên thu một phần (10 mã), còn 26/11, 27/11, 30/11 và 01/12 có đủ 30 mã.
Đây là dữ liệu thật, không tự bổ sung mẫu thiếu; vì vậy mã chưa đủ năm phiên vẫn
hiển thị lịch sử nhưng chưa có điểm rủi ro cho tới khi thu đủ baseline.
