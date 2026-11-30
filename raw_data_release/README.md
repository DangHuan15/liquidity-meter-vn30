# Raw data package

Thư mục này chứa bản sao dữ liệu raw đã nén và chia nhỏ để tải lên GitHub. Ứng dụng không đọc trực tiếp các file này, vì vậy chúng không ảnh hưởng đến dữ liệu vận hành trong `backend/data/`.

## Ghép các phần trên Windows

Mở PowerShell trong thư mục này và chạy:

```powershell
$output = [System.IO.File]::Create("Liquidity_Meter_Raw.zip")
try {
    Get-ChildItem "Liquidity_Meter_Raw.zip.*" |
        Sort-Object Name |
        ForEach-Object {
            $input = [System.IO.File]::OpenRead($_.FullName)
            try { $input.CopyTo($output) } finally { $input.Dispose() }
        }
} finally {
    $output.Dispose()
}
```

Kiểm tra checksum:

```powershell
Get-FileHash .\Liquidity_Meter_Raw.zip -Algorithm SHA256
```

Giá trị phải trùng với `archive_sha256` trong `manifest.json`. Sau đó giải nén file ZIP; dữ liệu sẽ nằm trong `backend/data/`.

## Lưu ý

- Không chép đè raw vào hệ thống đang chạy collector.
- Không sửa riêng lẻ các phần `.001`, `.002`, ...
- `manifest.json` chứa kích thước và SHA-256 của archive, từng phần và từng file nguồn.
- Gói raw không chứa `.env`, API key, database hoặc danh mục cá nhân.
