# Liquidity Meter

Liquidity Meter là ứng dụng Streamlit theo dõi và phân tích rủi ro thanh khoản của các cổ phiếu thuộc rổ VN30. Ứng dụng sử dụng dữ liệu thị trường SSI FastConnect, hỗ trợ xem lịch sử đã thu thập và mô phỏng giao dịch trên ba mức giá tốt nhất của sổ lệnh.

Ứng dụng phục vụ mục đích học tập và nghiên cứu, không gửi lệnh giao dịch thật và không phải khuyến nghị đầu tư.

## Chức năng

- Theo dõi các mã thuộc phạm vi VN30.
- Quản lý danh mục cổ phiếu cần quan sát.
- Xếp hạng rủi ro thanh khoản theo thang điểm 0–100.
- Hiển thị spread, độ sâu mua/bán và mất cân bằng sổ lệnh.
- Hiển thị spread theo thời gian, khung giờ và các phiên đã thu thập.
- Mô phỏng mua hoặc bán trên ba mức giá tốt nhất.
- Hiển thị cảnh báo thanh khoản và trạng thái dữ liệu.
- Theo dõi kết nối collector và chất lượng dữ liệu.
- Tự động rút gọn dữ liệu của phiên đã hoàn tất.
- Hỗ trợ dữ liệu minh họa và dữ liệu lịch sử thật đi kèm.

## Cấu trúc thư mục

```text
Liquidity_Meter/
├── API/
│   ├── collector.py          Tiến trình thu thập dữ liệu nền
│   ├── ssi.py                Kết nối REST và WebSocket SSI
│   ├── sync_securities.py    Đồng bộ danh sách mã và nến ngày
│   └── check_connection.py   Kiểm tra kết nối SSI
│
├── backend/
│   ├── data.py               SQLite, snapshot và JSONL runtime
│   ├── history.py            Rút gọn và quản lý lịch sử quote
│   ├── universe.py           Quản lý phạm vi VN30
│   ├── watchlist.py          Baseline và phân tích thanh khoản
│   ├── finance.py            Công thức tài chính và mô phỏng
│   └── portfolio.py          Quản lý danh mục người dùng
│
├── frontend/
│   ├── screens.py            Các màn hình Liquidity Meter
│   ├── screen_data.py        Chuẩn bị dữ liệu cho giao diện
│   ├── screen_ui.py          Thành phần giao diện dùng chung
│   ├── charts.py             Biểu đồ
│   ├── dashboard.py          Điều hướng và chức năng bổ sung
│   ├── theme.py              Cấu hình giao diện
│   ├── styles.css            CSS giao diện tối
│   └── fonts/                Phông chữ cục bộ
│
├── data_sample/
│   ├── historical_quotes.jsonl          Dữ liệu quote lịch sử rút gọn
│   ├── historical_quotes.manifest.json  Thông tin và checksum dữ liệu
│   ├── vn30.json                        Danh sách 30 mã VN30
│   └── README.md                        Mô tả bộ dữ liệu
│
├── raw_data_release/
│   ├── Liquidity_Meter_Raw.zip.001      Archive raw phần 1
│   ├── Liquidity_Meter_Raw.zip.002      Archive raw phần 2
│   ├── Liquidity_Meter_Raw.zip.003      Archive raw phần 3
│   ├── manifest.json                    Kích thước và SHA-256
│   └── README.md                        Hướng dẫn ghép và kiểm tra
│
├── backtest/                Backtest, replay và kiểm thử
├── tools/                   Công cụ kiểm tra và xử lý dữ liệu
├── app.py                   Điểm khởi chạy Streamlit
├── settings.py              Cấu hình ứng dụng
├── run.ps1                  Trình khởi chạy trên Windows
├── requirements.txt         Danh sách thư viện Python
├── .env.example             Mẫu cấu hình SSI
└── README.md                Hướng dẫn sử dụng dự án
```

Các thư mục chính được phân chia theo trách nhiệm:

- `API`: giao tiếp với nguồn dữ liệu SSI.
- `backend`: lưu trữ, xử lý và tính toán nghiệp vụ.
- `frontend`: hiển thị giao diện và biểu đồ.
- `data_sample`: dữ liệu lịch sử rút gọn dùng khi chạy bản nộp.
- `raw_data_release`: bản sao raw đã nén và chia nhỏ để lưu trên GitHub; ứng dụng không đọc trực tiếp thư mục này.
- `backtest`: backtest, replay và kiểm thử.
- `tools`: các tiện ích kiểm tra và bảo trì dữ liệu.

## Yêu cầu hệ thống

- Windows 10 hoặc Windows 11.
- Python 3.10 trở lên; khuyến nghị Python 3.11 hoặc 3.12.
- PowerShell.
- Kết nối Internet nếu sử dụng SSI FastConnect.
- Tài khoản SSI FastConnect Market Data API V3 nếu muốn thu dữ liệu trực tiếp.

## Cài đặt

Giải nén dự án, mở PowerShell tại thư mục chứa `app.py` và tạo môi trường Python:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Nếu máy không có lệnh `py`, sử dụng:

```powershell
python -m venv .venv
```

## Chạy bằng dữ liệu đi kèm

Chế độ này không cần tài khoản SSI. Ứng dụng đọc lịch sử thật đã rút gọn trong `data_sample/`.

```powershell
.\.venv\Scripts\python.exe -m streamlit run app.py
```

Mở trình duyệt tại `http://localhost:8501/`.

Khi không kết nối SSI:

- Các biểu đồ lịch sử vẫn sử dụng dữ liệu trong `data_sample/`.
- Giá hiện tại và sổ lệnh live có thể để trống.
- Có thể bật **Dữ liệu minh họa** để xem đầy đủ các màn hình.

## Chạy với SSI FastConnect

### Bước 1: Tạo file cấu hình

```powershell
Copy-Item .env.example .env
```

Mở `.env` và điền thông tin tài khoản SSI:

```dotenv
APP_MODE=ssi
SSI_API_KEY=YOUR_API_KEY
SSI_API_SECRET=YOUR_API_SECRET
COLLECTION_UNIVERSE=VN30
```

### Bước 2: Chạy ứng dụng

```powershell
.\run.ps1
```

Lệnh trên chạy đồng thời collector SSI và giao diện Streamlit.

Ngoài giờ giao dịch, collector có thể kết nối nhưng không nhận được quote mới.


## Lưu ý dữ liệu

- `data_sample/` được đóng gói cùng dự án để người đọc có thể chạy và xem lịch sử ngay.
- `raw_data_release/` chứa bản sao raw chia thành các phần dưới 25 MiB. Hướng dẫn ghép file và checksum nằm trong `raw_data_release/README.md`. Thư mục này dùng để đối chiếu dữ liệu gốc đã thu thập trước đó vì file raw chứa dữ liệu lớn không up lên được. Khi pull code về chạy thì vẫn tiến hành thu thập dữ liệu realtime từ thời điểm chạy.
- Việc thêm hoặc tải các phần raw không thay đổi dữ liệu vận hành trong `backend/data/`.
- Một số chỉ số cần tối thiểu năm phiên lịch sử và một quote hiện tại hợp lệ mới có thể tính điểm.

## Nguồn dữ liệu

- SSI FastConnect Market Data API V3: <https://developers.ssi.com.vn/>
