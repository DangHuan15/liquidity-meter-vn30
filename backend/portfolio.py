"""Portfolio validation, CSV parsing, and management logic."""
from __future__ import annotations

import csv
import io
import math
import json
import re
from typing import Any
from backend import data


def add_position(portfolio_id, symbol, quantity=0, average_cost_vnd=None, db_path=None):
    """Append one validated position atomically, preserving the latest saved portfolio."""
    symbol = str(symbol or "").strip().upper()
    if not re.fullmatch(r"[A-Z0-9]{3,12}", symbol):
        raise ValueError("Mã chứng khoán phải gồm 3–12 chữ cái hoặc chữ số.")
    position = {"symbol": symbol, "quantity": quantity, "average_cost_vnd": average_cost_vnd}
    errors = validate_portfolio_dict({"id": portfolio_id, "cash_vnd": 0, "positions": [position]})
    if errors:
        raise ValueError("\n".join(errors))
    position["quantity"] = int(quantity)
    position["average_cost_vnd"] = float(average_cost_vnd) if average_cost_vnd not in (None, "") else None
    conn = data.get_connection(db_path)
    try:
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM portfolios WHERE id = ?", (portfolio_id,)).fetchone()
            if row is None:
                raise ValueError("Danh mục không còn tồn tại. Hãy tải lại trang.")
            positions = json.loads(row["positions_json"])
            if any(str(p["symbol"]).strip().upper() == symbol for p in positions):
                raise ValueError(f"Mã {symbol} đã có trong danh mục.")
            positions.append(position)
            updated_at = data.get_current_iso_time()
            conn.execute(
                "UPDATE portfolios SET positions_json = ?, updated_at = ? WHERE id = ?",
                (json.dumps(positions, ensure_ascii=False), updated_at, portfolio_id),
            )
            return {"id": row["id"], "name": row["name"], "cash_vnd": row["cash_vnd"],
                    "positions": positions, "updated_at": updated_at}
    finally:
        conn.close()


def validate_portfolio_dict(portfolio: dict[str, Any]) -> list[str]:
    """Validate full portfolio object.

    Rules:
    - Cash must be finite and non-negative (>= 0).
    - Symbols uppercase and stripped.
    - Quantity must be integer >= 0.
    - Average cost must be positive (> 0) or None.
    - Duplicate symbols are strictly rejected.
    """
    errors: list[str] = []

    p_id = portfolio.get("id")
    if not p_id or not str(p_id).strip():
        errors.append("Mã danh mục (ID) không được để trống.")

    cash = portfolio.get("cash_vnd")
    if cash is None:
        errors.append("Tiền mặt không được để trống.")
    else:
        try:
            cash_val = float(cash)
            if not math.isfinite(cash_val) or cash_val < 0:
                errors.append(f"Tiền mặt phải là số hữu hạn không âm (nhận được: {cash}).")
        except (ValueError, TypeError, OverflowError):
            errors.append(f"Tiền mặt không hợp lệ: {cash}.")

    positions = portfolio.get("positions", [])
    if not isinstance(positions, list):
        errors.append("Danh sách vị thế phải là danh sách (list).")
        return errors

    seen_symbols = set()
    for idx, pos in enumerate(positions, start=1):
        if not isinstance(pos, dict):
            errors.append(f"Dòng vị thế {idx} phải là dictionary.")
            continue

        raw_sym = pos.get("symbol")
        if not raw_sym or not str(raw_sym).strip():
            errors.append(f"Dòng vị thế {idx}: Mã cổ phiếu không được để trống.")
            continue

        sym = str(raw_sym).strip().upper()
        if sym in seen_symbols:
            errors.append(f"Dòng vị thế {idx}: Mã '{sym}' bị trùng lặp. Vui lòng gộp hoặc sửa dòng trùng.")
        seen_symbols.add(sym)

        # Quantity
        qty = pos.get("quantity")
        if qty is None:
            errors.append(f"Mã '{sym}': Số lượng không được để trống.")
        else:
            try:
                qty_number = float(qty)
                if isinstance(qty, bool) or not math.isfinite(qty_number) or not qty_number.is_integer():
                    raise ValueError("Quantity must be a finite integer")
                qty_val = int(qty_number)
                if qty_val < 0:
                    errors.append(f"Mã '{sym}': Số lượng phải là số nguyên không âm (nhận được: {qty_val}).")
            except (ValueError, TypeError, OverflowError):
                errors.append(f"Mã '{sym}': Số lượng không phải số nguyên hợp lệ: {qty}.")

        # Average cost
        cost = pos.get("average_cost_vnd")
        if cost is not None and cost != "":
            try:
                cost_val = float(cost)
                if not math.isfinite(cost_val) or cost_val <= 0:
                    errors.append(f"Mã '{sym}': Giá vốn phải là số dương lớn hơn 0 (nhận được: {cost_val}).")
            except (ValueError, TypeError, OverflowError):
                errors.append(f"Mã '{sym}': Giá vốn không hợp lệ: {cost}.")

    return errors


def parse_portfolio_csv(csv_content: str) -> tuple[list[dict[str, Any]] | None, list[dict[str, Any]]]:
    """Parse CSV string into positions list.

    CSV header expected: symbol,quantity,average_cost_vnd
    Returns (positions, errors):
    - If errors exist, positions is None and errors contains row, column, reason.
    """
    errors: list[dict[str, Any]] = []
    positions: list[dict[str, Any]] = []

    f = io.StringIO(csv_content.strip())
    reader = csv.reader(f)

    try:
        header = next(reader, None)
    except Exception as e:
        return None, [{"row": 1, "column": "header", "reason": f"Không thể đọc CSV: {str(e)}"}]

    if not header:
        return None, [{"row": 1, "column": "header", "reason": "Tệp CSV rỗng."}]

    header_clean = [h.strip().lower() for h in header]
    if "symbol" not in header_clean or "quantity" not in header_clean:
        return None, [
            {
                "row": 1,
                "column": "header",
                "reason": "Header CSV phải chứa tối thiểu các cột 'symbol' và 'quantity' (tùy chọn 'average_cost_vnd').",
            }
        ]

    sym_idx = header_clean.index("symbol")
    qty_idx = header_clean.index("quantity")
    cost_idx = header_clean.index("average_cost_vnd") if "average_cost_vnd" in header_clean else None

    seen_symbols = set()

    for row_num, row in enumerate(reader, start=2):
        if not row or all(c.strip() == "" for c in row):
            continue

        if len(row) <= max(sym_idx, qty_idx):
            errors.append({
                "row": row_num,
                "column": "all",
                "reason": f"Thiếu cột dữ liệu tại dòng {row_num}.",
            })
            continue

        raw_sym = row[sym_idx].strip().upper()
        if not raw_sym:
            errors.append({"row": row_num, "column": "symbol", "reason": "Mã cổ phiếu bị trống."})
            continue

        if raw_sym in seen_symbols:
            errors.append({
                "row": row_num,
                "column": "symbol",
                "reason": f"Mã '{raw_sym}' bị lặp lại tại dòng {row_num}. Yêu cầu sửa.",
            })
        seen_symbols.add(raw_sym)

        # Quantity
        raw_qty = row[qty_idx].strip()
        try:
            qty_val = int(raw_qty)
            if qty_val < 0:
                errors.append({
                    "row": row_num,
                    "column": "quantity",
                    "reason": f"Số lượng không được âm ({qty_val}).",
                })
        except ValueError:
            errors.append({
                "row": row_num,
                "column": "quantity",
                "reason": f"Số lượng không phải số nguyên hợp lệ ('{raw_qty}').",
            })
            qty_val = 0

        # Cost
        cost_val = None
        if cost_idx is not None and len(row) > cost_idx:
            raw_cost = row[cost_idx].strip()
            if raw_cost != "":
                try:
                    c_val = float(raw_cost)
                    if not math.isfinite(c_val) or c_val <= 0:
                        errors.append({
                            "row": row_num,
                            "column": "average_cost_vnd",
                            "reason": f"Giá vốn phải là số dương lớn hơn 0 ({c_val}).",
                        })
                    else:
                        cost_val = c_val
                except ValueError:
                    errors.append({
                        "row": row_num,
                        "column": "average_cost_vnd",
                        "reason": f"Giá vốn không hợp lệ ('{raw_cost}').",
                    })

        positions.append({
            "symbol": raw_sym,
            "quantity": qty_val,
            "average_cost_vnd": cost_val,
        })

    if errors:
        return None, errors

    return positions, []


def export_portfolio_csv(portfolio: dict[str, Any]) -> str:
    """Generate standard CSV text from a portfolio object."""
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["symbol", "quantity", "average_cost_vnd"])
    for pos in portfolio.get("positions", []):
        cost = pos.get("average_cost_vnd")
        writer.writerow([
            pos.get("symbol", "").upper(),
            pos.get("quantity", 0),
            f"{float(cost):.2f}" if cost is not None else "",
        ])
    return output.getvalue()
