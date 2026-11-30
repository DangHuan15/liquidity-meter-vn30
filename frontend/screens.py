"""Liquidity Meter's seven dark screens, shared by SSI and illustration views."""
from collections import Counter
from datetime import datetime

from statistics import mean, median

import pandas as pd
import streamlit as st

import settings
from backend import data, finance, portfolio
from frontend import screen_data as models
from frontend.screen_ui import (AMBER, COLORS, GREEN, LIME, ORANGE, RED, badge, bars, billion,
                               book_chart, e, empty, heat, kpis, num, pairs, panel, pct,
                               reasons, table, title, trend, write)

PAGES = {"overview":"Tổng quan", "risk_ranking":"Xếp hạng rủi ro", "ticker_detail":"Chi tiết mã",
         "simulation":"Mô phỏng bán/mua", "alerts":"Cảnh báo", "data_quality":"Chất lượng dữ liệu",
         "methodology":"Phương pháp"}
TYPES = {"spread":"Spread vượt mức bình thường","depth":"Độ sâu giảm mạnh","imbalance":"Sổ lệnh lệch một bên",
         "book":"Sổ lệnh khóa / thiếu một phía","data":"Mất dữ liệu"}


def go(page):
    st.session_state.nav_page=page
    st.query_params["page"]=page


def heading(model, name, sub, tag="", status_slot=None):
    s=model["status"]
    clock=model["now"].strftime("%H:%M:%S")
    online=False
    if model["demo"]:
        state="Dữ liệu minh họa"
    else:
        beat=data.parse_iso_time(s.get("heartbeat_at"))
        # Connection health must be compared with wall-clock time, not the market
        # snapshot cutoff. The collector status is read after the snapshot and its
        # heartbeat can legitimately be a second newer than model["now"].
        age=(datetime.now(settings.APP_TZ)-beat).total_seconds() if beat else None
        online=bool(beat and -5<=age<=30 and s.get("status") in ("streaming_active","stream_connected"))
        state="WebSocket đã kết nối" if online else {"stopped":"Collector đã dừng","error":"Lỗi kết nối SSI","authenticated":"REST đã xác thực"}.get(s.get("status"),"Chưa có tín hiệu WebSocket")
        clock=beat.strftime("%H:%M:%S") if beat else "—"
    pill=f'<span class="lm-status"><i style="background:{LIME if online or model["demo"] else AMBER}"></i>{e(state)} · {clock} (UTC+7)</span>'
    write(f'<header class="lm-header"><div><h1>{e(name)} {tag}</h1><p>{e(sub)}</p></div>{pill if status_slot is None else ""}</header>')
    if status_slot is not None:
        with status_slot: write(pill)


def choose(model, label, key, preferred, visibility="visible"):
    items=[r["symbol"] for r in model["rows"]]
    if not items:
        st.info("Danh sách theo dõi đang trống.")
        return None
    symbol=st.selectbox(label,items,index=items.index(preferred) if preferred in items else 0,key=key,label_visibility=visibility)
    return next(r for r in model["rows"] if r["symbol"]==symbol)


def sweep(row, side, quantity):
    if row["book"]["status"]!="valid":
        return {"status":"unavailable","reason":row["reason"]}
    return finance.simulate_order_sweep(row["symbol"],side,quantity,row["book"]["quote"])


def detail(m):
    head,a,b,status_slot=st.columns([1.65,.55,.86,1.28])
    with a: r=choose(m,"Mã chứng khoán","detail_symbol",st.session_state.get("focus_symbol","DIG"),"collapsed")
    with b: period=st.radio("Khoảng thời gian",["Hôm nay","5 phiên"],horizontal=True,label_visibility="collapsed")
    if not r: return
    with head:
        price_kind="Giá đóng cửa" if r["price_type"]=="close_previous" else "Giá gần nhất"
        heading(m,f'{r["symbol"]} · {r["board"]}',f'{price_kind} {num(r["price"])} VND · {(r["price_time"] or "Chưa có thời điểm giá")[:19].replace("T"," ")}',badge(r["level"]),status_slot)
    sim=sweep(r,"sell",100000)
    kpis([("Spread hiện tại",pct(r["spread"]),f'Bình thường {pct(r["normal_spread"])}',RED if r["level"]=="Rất cao" else LIME),
          ("Độ sâu mua / bán",billion(r["bid_depth"])+" / "+billion(r["ask_depth"])+" tỷ","Giá trị ở 3 mức tốt nhất","inherit"),
          ("Mất cân bằng sổ lệnh",pct(r["imbalance"],0),"Theo khối lượng mua / bán",ORANGE),
          ("Trượt giá bán 100.000 cp",pct(sim.get("slippage_pct",0)/100) if sim.get("vwap") else "—","So với giá giữa · phần được khớp","inherit")])
    samples=m["series"].get(r["symbol"],[])
    days=sorted({p[0].date() for p in samples})
    today=m["now"].date()
    selected=set(days[-5:] if period=="5 phiên" else [today])
    points=[p for p in samples if p[0].date() in selected]
    past=set([d for d in days if d<min(selected,default=today)][-5:])
    prior=[p for p in samples if p[0].date() in past]
    left,right=st.columns([1.55,1])
    with left,st.container(border=True):
        write(title("Diễn biến trong phiên","Dải xám thể hiện phân vị 25–75 của các phiên trước."))
        field=st.radio("Chỉ tiêu",["Spread","Độ sâu mua"],horizontal=True,label_visibility="collapsed")
        write(trend(points,prior,depth=field=="Độ sâu mua",five=period=="5 phiên"))
    with right: write(panel("Vì sao điểm cao?" if r["level"] in ("Cao","Rất cao") else "Giải thích điểm",r["level"],reasons(r),"lm-green"))
    left,right=st.columns([1,1.18])
    book_sub = "Độ dài thanh biểu thị khối lượng cổ phiếu." if r["book"]["status"]=="valid" else r["reason"]
    with left: write(panel("Sổ lệnh 3 mức giá",book_sub,book_chart(r)))
    with right: write(panel(f'Spread theo khung giờ · {r["symbol"]}',"Spread trung bình trong từng khoảng giao dịch.",heat(samples)))
    with st.container(border=True):
        write(title(f'So sánh 5 phiên · {r["symbol"]}',f'Đường cơ sở spread của mã · {pct(r["normal_spread"])}'))
        field=st.radio("Trung bình theo phiên",["Spread trung bình","Độ sâu mua trung bình"],horizontal=True,label_visibility="collapsed")
        idx=1 if field=="Spread trung bình" else 2
        values=[(d.strftime("%d/%m"),mean(p[idx] for p in samples if p[0].date()==d)) for d in days[-5:]]
        write(bars(values,pct if idx==1 else lambda v:billion(v)+" tỷ",GREEN,RED if idx==1 else LIME))
    st.caption("Chỉ quan sát 3 mức giá tốt nhất. Độ sâu ngoài phạm vi này chưa được ghi nhận.")


def simulation(m):
    heading(m,"Mô phỏng bán / mua","Một lệnh sẽ đi qua sổ lệnh thế nào? Ước tính khối lượng khớp và trượt giá trong 3 mức.")
    left,right=st.columns([.95,1.65])
    with left,st.container(border=True):
        write('<div class="lm-feature-marker"></div>'+title("Thiết lập mô phỏng"))
        r=choose(m,"Mã cổ phiếu","sim_symbol",st.session_state.get("sim_focus","PVD"))
        if not r: return
        side=st.radio("Chiều",["Bán","Mua"],horizontal=True)
        unit=st.radio("Kiểu nhập",["Khối lượng (cp)","Giá trị (VND)"],horizontal=True)
        qty=st.number_input("Số lượng" if unit.startswith("Khối") else "Giá trị mục tiêu (VND)",min_value=1,value=(150000 if m["demo"] else 100000) if unit.startswith("Khối") else 1000000000,step=100,key="quantity_"+unit)
        submitted=st.button("Chạy mô phỏng",type="primary",use_container_width=True)
        st.caption("Mô phỏng trên sổ lệnh, không gửi lệnh thật.")
    code="sell" if side=="Bán" else "buy"
    book=r["book"].get("quote",{})
    qty_cp=qty
    if unit.startswith("Giá"):
        mid=(book["bids"][0][0]+book["asks"][0][0])/2 if r["book"]["status"]=="valid" else None
        qty_cp=int(qty/mid) if mid else 0
        with left: st.caption(f'Quy đổi theo giá giữa · {num(qty_cp)} cp.')
    request=(m["demo"],r["symbol"],code,unit,qty)
    if submitted: st.session_state["sweep_request"]=request
    show=st.session_state.get("sweep_request")==request or (m["demo"] and "sweep_request" not in st.session_state and r["symbol"]=="PVD" and code=="sell" and unit.startswith("Khối") and qty==150000)
    res=sweep(r,code,qty_cp) if show else {}
    filled=res.get("vwap") is not None
    with right,st.container(border=True):
        write(title(f'{side} {num(qty_cp)} cp {r["symbol"]}',"Kết quả ước tính trên phần khối lượng được bao phủ"))
        slip=pct(res["slippage_pct"]/100) if filled else "—"
        write(f'<div class="lm-result"><strong>{slip}</strong><span>trượt giá ước tính<br>trên phần khớp được</span></div>')
        details=[("Giá khớp bình quân",num(res.get("vwap"))+" ₫"),("Tỷ lệ khớp trong 3 mức",pct(res["fill_rate_pct"]/100,0) if filled else "—"),("Chưa khớp",num(res.get("uncovered_qty"))+" cp" if filled else "—")]
        write('<div class="lm-minis">'+''.join(f'<div><small>{e(k)}</small><b>{e(v)}</b></div>' for k,v in details)+'</div>')
        if filled and res["uncovered_qty"]: st.warning(res["notice"])
        elif show and not filled: st.warning(res.get("reason","Chưa có sổ lệnh hợp lệ."))
        elif filled: st.caption("Khối lượng nằm trong độ sâu quan sát.")
        else: st.caption("Chọn tham số và nhấn Chạy mô phỏng.")
        if filled: st.caption(f'Phí giả định 0,15% · thuế bán 0,10% · giá trị ròng {num(res["net_notional"])} ₫.')
    left,right=st.columns([1.1,1])
    ladder=book.get("bids" if code=="sell" else "asks",[])[:3] if filled else []
    fills={f["price"]:f["qty"] for f in res.get("levels_filled",[])}
    with left:
        stripes=''.join(f'<i title="{num(p)} ₫ · {num(fills[p])} cp" style="flex:{fills[p]};background:{c}"></i>' for (p,_),c in zip(ladder,[LIME,"#89BD46",GREEN]) if p in fills)
        if filled and res["uncovered_qty"]: stripes+=f'<i class="lm-hatch" style="flex:{res["uncovered_qty"]}"></i>'
        write(panel("Lệnh đi qua sổ lệnh","Mỗi đoạn thể hiện tỷ trọng khối lượng tại một mức giá.",('<div class="lm-stack">'+stripes+'</div><small>● Phần khớp được　 ▧ Vượt độ sâu quan sát</small>') if filled else empty("Chờ kết quả mô phỏng.")))
    with right:
        rows=[[str(i),num(p),num(q),num(fills.get(p,0)),num(p*fills.get(p,0))] for i,(p,q) in enumerate(ladder,1)]
        write(panel("Chi tiết khớp theo mức giá","Giá và giá trị tính bằng VND.",table(["Mức","Giá","KL khả dụng","KL khớp","Giá trị"],rows) if filled else empty("Chưa có khối lượng được khớp.")))
    left,right=st.columns([1.1,1])
    with left:
        checks=[]
        if filled:
            for n in sorted({50000,100000,200000,qty_cp}):
                trial=sweep(r,code,n)
                if trial.get("vwap"): checks.append([num(n),pct(trial["slippage_pct"]/100),pct(trial["fill_rate_pct"]/100,0)])
        write(panel("So sánh nhanh các khối lượng",f'Cùng sổ lệnh {r["symbol"]} và chiều {side.lower()}.',table(["Khối lượng (cp)","Trượt giá","Tỷ lệ khớp"],checks) if checks else empty("Chạy mô phỏng để so sánh.")))
    with right:
        write(panel("Trạng thái đặc biệt","Các trường hợp ảnh hưởng đến ước tính.",''.join(f'<div class="lm-note"><b>{h}</b><small>{s}</small></div>' for h,s in [("Sổ lệnh trống một bên","Cần giá mua và giá bán để xác định giá giữa."),("Mã khóa trần / khóa sàn","Thiếu phía đối ứng có thể khiến lệnh chưa khớp."),("Mất kết nối hoặc dữ liệu cũ","Dừng mô phỏng khi sổ lệnh hết hạn.")])))




DEFAULT_RULES={"sigma":2., "loss":40, "imb":70, **{k:True for k in TYPES}}


def alerts(m):
    heading(m,"Cảnh báo","Mã nào cần chú ý và vì sao? Theo dõi các điều kiện thanh khoản đang xuất hiện.")
    scope="sample" if m["demo"] else "ssi"
    rulekey="alert_rules_"+scope
    rules=st.session_state.get(rulekey,DEFAULT_RULES).copy()
    def save_rule(name):
        current=st.session_state.get(rulekey,DEFAULT_RULES).copy()
        current[name]=st.session_state[scope+"_rule_"+name]
        st.session_state[rulekey]=current
    events=models.alert_conditions(m,rules)
    if m["demo"]:
        if rules["data"]:
            events += [("SSI","data","Dữ liệu","WebSocket gián đoạn 12 giây, đã đánh dấu khoảng thiếu.","2026-11-24T09:58:00+07:00")]
        times={"spread":"14:30","depth":"14:10","imbalance":"13:40"}
        events=[(s,k,p,t,("2026-11-24T"+times[k]+":00+07:00") if k in times else ts) for s,k,p,t,ts in events]
    events.sort(key=lambda a:a[4] or "", reverse=True)
    counts=Counter(ev[2] for ev in events)
    kpis([(p,str(counts[p]),sub,col) for p,sub,col in [("Cao","Cần xem ngay",RED),("Vừa","Theo dõi",AMBER),("Thấp","Mức nhẹ",LIME),("Dữ liệu","Sự kiện hệ thống","#C5CBD2")]])
    a,b,c=st.columns([1.15,1.5,1])
    with a: q=st.text_input("Tìm mã cổ phiếu",placeholder="Tìm mã cổ phiếu…",label_visibility="collapsed").strip().upper()
    with b: status=st.radio("Tình trạng",["Tất cả","Chưa xử lý","Đã xử lý"],horizontal=True,label_visibility="collapsed")
    with c: kind=st.selectbox("Loại cảnh báo",["Tất cả loại",*TYPES.values()],label_visibility="collapsed")
    handled=st.session_state.setdefault("alert_ack_"+scope,set())
    left,right=st.columns([2.55,1])
    with left,st.container(border=True):
        write(title("Cảnh báo hôm nay" if m["demo"] else "Điều kiện tại snapshot","Trạng thái xử lý được giữ trong phiên làm việc."))
        seen=0
        for s,k,p,message,ts in events:
            identity=(s,k,ts,message)
            done=identity in handled
            if q not in s or kind not in ("Tất cả loại",TYPES[k]) or (status=="Đã xử lý" and not done) or (status=="Chưa xử lý" and done): continue
            seen+=1
            desc,action=st.columns([4.1,1])
            with desc:
                write(f'<div class="lm-event"><i>◈</i><div><b>{e(s)} <span>· {e(TYPES[k])}</span></b><small>{e(message)}</small></div><time>{e(ts[11:16]) if ts else "—"}</time>{badge(p)}</div>')
            with action:
                if st.button("Mở lại" if done else "Đã xử lý ✓",key=f"ack_{scope}_{s}_{k}_{ts}",help="Mở lại cảnh báo" if done else "Đánh dấu đã xử lý"):
                    if done: handled.discard(identity)
                    else: handled.add(identity)
                    st.rerun()
        if not seen: write(empty("Không có cảnh báo khớp bộ lọc."))
    with right,st.container(border=True):
        write('<div class="lm-feature-marker"></div>'+title("Quy tắc cảnh báo","Áp dụng cho phiên làm việc này."))
        for k,v in TYPES.items():
            st.toggle(v,value=rules[k],key=scope+"_rule_"+k,on_change=save_rule,args=(k,))
        with st.expander("Điều chỉnh ngưỡng"):
            for k,label,start,end,step in [("sigma","Z-score spread",.5,6.,.1),("loss","Độ sâu giảm (%)",1,99,1),("imb","Lệch sổ lệnh (%)",1,99,1)]:
                st.number_input(label,min_value=start,max_value=end,value=rules[k],step=step,key=scope+"_rule_"+k,on_change=save_rule,args=(k,))
        st.caption("Spread và độ sâu so với đường cơ sở 5 phiên quote. Sổ lệnh thiếu một phía chưa xác nhận mã khóa trần/sàn.")
    left,_=st.columns([2.55,1])
    with left:
        hours=Counter(ev[4][11:13]+":00" for ev in events if ev[4] and ev[4][:10]==m["now"].date().isoformat())
        write(panel("Số cảnh báo theo giờ","Theo giờ của các cảnh báo đang hiển thị trong ngày." if m["demo"] else "Theo thời điểm quote của các điều kiện hiện tại.",bars(sorted(hours.items()),num,LIME,ORANGE)))


def quality(m):
    heading(m,"Chất lượng dữ liệu","Có thể tin số liệu trên màn hình đến đâu?")
    ex=m["demo"]
    stats=m["stats"]
    collection_rows=m.get("collection_rows",m["rows"])
    days=len({p[0].date() for points in m["series"].values() for p in points})
    kpis([("Số phiên đã thu thập","5 / 5" if ex else f"{min(days,5)} / 5","Ngày có quote trong cửa sổ tham chiếu","inherit"),
          ("Dữ liệu đầy đủ","99,2%" if ex else "—","Khung 1 giây có dữ liệu" if ex else "Chưa có phép đo độ đầy đủ",LIME),
          ("Bản ghi trùng đã loại",num(m["duplicates"]),"Trong tập đọc · giữ nguyên log gốc","inherit"),
          ("Tốc độ gọi API","3,2 / 5" if ex else "—","Yêu cầu mỗi giây" if ex else "Chưa ghi nhận tần suất API","inherit")])
    a,b=st.columns([1.55,1])
    with a:
        timeline='<div class="lm-timeline"><b>09:58 · mất 12 giây</b><i></i></div><div class="lm-ticks"><span>09:00</span><span>10:00</span><span>11:00</span><span>13:00</span><span>14:30</span></div>' if ex else empty("Chưa có nhật ký kết nối liên tục để xác định thời gian gián đoạn.")
        write(panel("Kết nối WebSocket hôm nay","09:00–14:30 · khoảng thiếu được đánh dấu trên trục thời gian." if ex else "Theo dõi trạng thái và khoảng thiếu dữ liệu.",timeline))
    with b:
        heartbeat=m["status"].get("heartbeat_at")
        sync=m.get("universe_sync") or {}
        valid_sync=m.get("universe_valid_sync") or {}
        valid_at=data.parse_iso_time(valid_sync.get("synced_at")) if not ex else None
        age_seconds=max(0,(m["now"]-valid_at).total_seconds()) if valid_at and m.get("now") else None
        age_label=(f"{age_seconds/3600:.1f} giờ" if age_seconds is not None and age_seconds < 172800
                   else f"{age_seconds/86400:.1f} ngày" if age_seconds is not None else "—")
        write(panel("Trạng thái hệ thống","",pairs([("Cập nhật gần nhất","14:30:00" if ex else (heartbeat or "—")[:19]),("Múi giờ","Asia/Ho_Chi_Minh (UTC+7)"),("Nguồn","Bộ mẫu minh họa" if ex else "SSI FastConnect"),("Phạm vi thu","VN30" if not ex else "Mẫu"),("Danh sách VN30 hợp lệ",(valid_sync.get("synced_at") or "—")[:19] if not ex else "14:30:00"),("Tuổi danh sách",age_label if not ex else "0 giờ"),("Lần thử gần nhất",f'{(sync.get("synced_at") or "—")[:19]} · {sync.get("status") or "—"}' if not ex else "14:30:00 · success"),("Nơi lưu","Trong bộ nhớ" if ex else "SQLite + JSONL xoay theo ngày")]),"lm-green"))
    if not ex:
        universe_table=[]
        for row in collection_rows:
            universe_table.append([e(row["symbol"]),"Có" if row.get("quote_time") else "Chưa có",
                                   str(row.get("baseline_sessions",0)),e(row.get("reason") or "Sẵn sàng")])
        write(panel("Phạm vi thu thập VN30",f'{len(collection_rows)} mã trong collection_universe; danh mục chỉ điều khiển hiển thị.',
                    table(["Mã","Quote gần nhất","Phiên tham chiếu","Trạng thái"],universe_table)
                    if universe_table else empty("Chưa có cache VN30 hợp lệ; collector sẽ không tự bịa danh sách.")))
    rows=[["10:12","Dữ liệu đến muộn","HAG","3 thông điệp trễ hơn 2 giây","Giữ thời điểm gốc"],["09:58","Mất kết nối","Hệ thống","WebSocket gián đoạn 12 giây","Đánh dấu khoảng thiếu"],["09:47","Thông điệp bất thường","PVD","Giá mua mức 1 bằng 0","Bỏ mức giá không hợp lệ"],["09:33","Lỗi kiểu dữ liệu","DIG","Khối lượng ở dạng chuỗi","Chuẩn hóa kiểu dữ liệu"],["09:00","Bản ghi trùng","Hệ thống","148 bản ghi trùng","Giữ bản đầu tiên"]] if ex else []
    if not ex:
        for event in sorted(m["events"],key=lambda ev:ev["received_at"],reverse=True)[:8]:
            rows.append([e(event["received_at"][11:19]),e(event["kind"]),e(event.get("symbol","—")),"Sự kiện thị trường SSI","Đã lưu JSONL"])
    write(panel("Nhật ký sự kiện dữ liệu","Các sự kiện minh họa trong ngày." if ex else f'{num(stats.get("total_bars",0))} nến ngày · {num(len(m["events"]))} sự kiện đã ghi nhận.',table(["Giờ","Loại","Mã","Chi tiết","Cách xử lý"],rows) if rows else empty("Chưa có sự kiện SSI trong nhật ký.")))
    dictionary=[("bids[][0]","Giá mua mức 1–3","VND/cp","Bỏ mức thiếu giá"),("bids[][1]","Khối lượng chờ mua","Cổ phiếu","Bỏ mức thiếu khối lượng"),("asks[][0]","Giá bán mức 1–3","VND/cp","Bỏ mức thiếu giá"),("asks[][1]","Khối lượng chờ bán","Cổ phiếu","Không ước lượng"),("price_vnd","Giá khớp gần nhất","VND/cp","Hiển thị nguồn và thời điểm giá"),("event_time","Thời điểm sự kiện","UTC+7","Không dùng quote thiếu thời điểm"),("received_at","Thời điểm nhận","UTC+7","Lọc theo thời điểm snapshot")]
    write(panel("Từ điển dữ liệu","Các trường trong mô hình dữ liệu của ứng dụng.",table(["Tên trường","Ý nghĩa","Đơn vị","Nguồn","Khi thiếu dữ liệu"],[[f'<code>{e(k)}</code>',v,u,"SSI",missing] for k,v,u,missing in dictionary])))


def methodology(m):
    heading(m,"Phương pháp và giới hạn","Các chỉ số trên màn hình được tính như thế nào và nên đọc ra sao?")
    sections=["Mục tiêu và phạm vi","Công thức đo","Điểm rủi ro 0–100","Ngưỡng cảnh báo","Xử lý dữ liệu","Giới hạn","Sử dụng có trách nhiệm"]
    formula=[("Spread (%)","Mid = (ask₁ + bid₁) / 2","Spread = (ask₁ − bid₁) / Mid × 100"),
             ("Độ sâu","Giá trị = Σ (giáᵢ × KLᵢ)","Tính riêng từng phía, tối đa 3 mức"),
             ("Trượt giá / Hấp thụ","Trượt giá = (VWAP − Mid) / Mid","Tỷ lệ khớp = KL khớp / KL yêu cầu"),
             ("Mất cân bằng sổ lệnh","(KL mua − KL bán) / (KL mua + KL bán)","Dùng tổng khối lượng trong 3 mức")]
    texts=[
        "Đo rủi ro thanh khoản cổ phiếu từ 3 mức giá mua và bán tốt nhất của SSI. Theo dõi spread, độ sâu và khả năng hấp thụ khối lượng trong phiên giao dịch liên tục.",
        '<div class="lm-formulas">'+''.join(f'<div><b>{h}</b><code>{l1}<br>{l2}</code></div>' for h,l1,l2 in formula)+'</div>',
        'Trong chế độ SSI, điểm là tổng ba đóng góp: spread (tối đa 35), độ sâu mua (35) và mất cân bằng (30). Cần sổ lệnh hợp lệ và ít nhất 5 phiên quote đã hoàn tất. Hấp thụ khối lượng được đo ở trang mô phỏng. Bộ điểm minh họa dùng bốn đóng góp theo mẫu thiết kế.'+
        '<div class="lm-levels">'+''.join(f'<div>{badge(l)}<b>{v}</b></div>' for l,v in [("Thấp","Dưới 30"),("Trung bình","30–49"),("Cao","50–74"),("Rất cao","Từ 75")])+'</div>',
        "Mặc định cảnh báo khi z-score spread đạt 2σ, độ sâu mua giảm từ 40% so với trung vị tham chiếu hoặc độ lệch tuyệt đối đạt 70%. Có thể đổi ngưỡng trong trang Cảnh báo.",
        "Chỉ sử dụng sự kiện SSI đã nhận tại thời điểm snapshot. Nhận diện bản trùng theo mã, loại, thời gian, số thứ tự và nội dung. Giữ log gốc để đối chiếu. Quote quá 180 giây hoặc thiếu phía đối ứng sẽ dừng mô phỏng.",
        "Chỉ nhìn 3 mức giá tốt nhất. Cửa sổ 5 phiên là tham chiếu ngắn hạn. Phần khối lượng vượt độ sâu quan sát không có giá khớp ước tính. Điểm số mang tính tham khảo.",
        "Công cụ phục vụ học tập và phân tích, không phải khuyến nghị đầu tư. Mô phỏng không gửi lệnh thật. Khóa truy cập SSI chỉ được xử lý phía máy chủ."]
    main,aside=st.columns([2.85,1])
    with main:
        for i,(name,body) in enumerate(zip(sections,texts),1):
            write(f'<section id="method-{i}" class="lm-card lm-method {"lm-limit" if i==6 else ""}">{title(f"{i}. {name}")}<div class="lm-copy">{body}</div></section>')
            if i==3:
                with st.expander("Xem công thức chấm điểm SSI"):
                    st.markdown("Gọi **r** là tỷ lệ spread hiện tại / spread tham chiếu, **d** là độ sâu mua hiện tại / độ sâu tham chiếu, **i** là trị tuyệt đối của độ lệch. Spread đóng góp min(35, max(2, 10r)). Độ sâu đóng góp 3 khi d ≥ 3, 15 − 6(d − 1) khi 1 ≤ d < 3, và min(35, 15 + 26(1 − d)) khi d < 1. Độ lệch đóng góp min(30, max(2, 40i)). Tổng được làm tròn về số nguyên.")
    with aside:
        write(panel("Mục lục","",'<nav class="lm-toc">'+''.join(f'<a href="#method-{i}" target="_self">{i}. {s}</a>' for i,s in enumerate(sections,1))+'</nav>',"lm-contents"))




def ranked(rows, compact=False):
    headers=["Mã","Điểm","Mức","Spread","Độ sâu mua"] if compact else ["Mã","Điểm","Mức","Spread","Mua / bán (tỷ)","Lệch KL"]
    records=[]
    for r in rows:
        tone=COLORS.get(r["level"],"#8F96A0")
        meter=f'<span class="lm-rankscore">{num(r["score"])}<i><b style="width:{r["score"] or 0}%;background:{tone}"></b></i></span>'
        cells=[f'<b>{e(r["symbol"])}</b> <small>{e(r["board"])}</small>',meter,badge(r["level"]),pct(r["spread"])]
        if compact: cells += [billion(r["bid_depth"])+" tỷ"]
        else: cells += [billion(r["bid_depth"])+" / "+billion(r["ask_depth"]),pct(r["imbalance"],0)]
        records.append(cells)
    return table(headers,records) if records else empty("Không có mã phù hợp.")


def focus(symbol,page):
    key="focus_symbol" if page=="ticker_detail" else "sim_focus"
    st.session_state[key]=symbol
    st.session_state.pop("detail_symbol" if page=="ticker_detail" else "sim_symbol",None)
    go(page)


def ranking(m):
    heading(m,"Xếp hạng rủi ro thanh khoản","Mã nào đang khó thoát hàng nhất? Điểm 0–100, càng cao càng rủi ro.")
    counts=Counter(r["level"] for r in m["rows"])
    kpis([(l,str(counts[l]),hint,COLORS[l]) for l,hint in zip(models.LEVELS,["Mã cần xem ngay","Mã theo dõi sát","Mã đang theo dõi","Mã rủi ro thấp"])])
    a,b,c=st.columns([1.1,2.3,1])
    with a: q=st.text_input("Tìm kiếm mã hoặc tên công ty",placeholder="Tìm mã cổ phiếu…",label_visibility="collapsed").strip().casefold()
    with b: level=st.radio("Mức",["Tất cả",*models.LEVELS],horizontal=True,label_visibility="collapsed")
    with c: sort=st.selectbox("Sắp xếp",["Điểm giảm dần","Điểm tăng dần","Spread lớn nhất","Độ sâu mua thấp nhất"],label_visibility="collapsed")
    rows=[r for r in m["rows"] if (q in r["symbol"].casefold() or q in r["name"].casefold()) and (level=="Tất cả" or r["level"]==level)]
    key={"Spread lớn nhất":"spread","Độ sâu mua thấp nhất":"bid_depth"}.get(sort,"score")
    direction=1 if sort in ("Điểm tăng dần","Độ sâu mua thấp nhất") else -1
    rows.sort(key=lambda r:(r[key] is None,direction*(r[key] or 0)))
    left,right=st.columns([2.2,1])
    with left,st.container(border=True):
        write('<div class="lm-ranking-marker"></div>'+ranked(rows))
        st.caption(f'Hiển thị {len(rows)} / {len(m["rows"])} mã theo dõi.')
        df=pd.DataFrame([{k:r[k] for k in ["symbol","score","level","spread","bid_depth","ask_depth","imbalance"]} for r in rows])
        st.download_button("Xuất CSV",df.to_csv(index=False).encode("utf-8-sig"),"xep-hang-minh-hoa.csv" if m["demo"] else "xep-hang-ssi.csv","text/csv")
    with right,st.container(border=True):
        write('<div class="lm-feature-marker"></div>'+title("Vì sao điểm cao?"))
        if rows:
            s=st.selectbox("Chọn mã để đối chiếu",[r["symbol"] for r in rows])
            r=next(r for r in rows if r["symbol"]==s)
            write(reasons(r)+pairs([("Spread hiện tại",pct(r["spread"])),("Bình thường",pct(r["normal_spread"])),("Độ sâu mua",billion(r["bid_depth"])+" tỷ")]))
            st.button("Xem chi tiết mã",type="primary",use_container_width=True,on_click=focus,args=(s,"ticker_detail"))
        else: write(empty("Chọn bộ lọc khác để xem chi tiết."))


def portfolio_controls(pf):
    """Keep the portfolio entry point visible beside the SSI dashboard."""
    from frontend.dashboard import clear_analysis

    message = st.session_state.pop("portfolio_added_message", None)
    if message:
        st.success(message)
    positions = pf.get("positions", [])
    label, edit = st.columns([3, 1])
    with label:
        st.caption(f'{pf["name"]} · {len(positions)} mã trong danh mục')
    with edit:
        st.button("Chỉnh sửa danh mục", on_click=go, args=("portfolio",), use_container_width=True)
    with st.expander("＋ Thêm mã cổ phiếu vào danh mục", expanded=not positions):
        securities = data.get_all_securities(limit=0)
        vn30_symbols = set(data.get_active_universe_symbols(settings.COLLECTION_UNIVERSE))
        choices = {
            f'{s["symbol"]} · {s.get("symbol_name_vi") or s.get("symbol_name_en") or s["symbol"]}': s["symbol"]
            for s in securities
            if s["symbol"] in vn30_symbols and str(s.get("stock_type", "")).casefold() == "stock"
        }
        with st.form("quick_add_stock", clear_on_submit=False):
            stock, amount, cost = st.columns([2, 1, 1])
            with stock:
                selected = st.selectbox("Tìm mã hoặc tên doanh nghiệp", list(choices), index=None,
                                        placeholder="Chọn mã trong VN30…", disabled=not choices)
                symbol = choices.get(selected, "")
            with amount:
                quantity = st.number_input("Số lượng đang nắm giữ (cp)", min_value=0, value=0, step=100)
            with cost:
                average_cost = st.number_input("Giá vốn (VND/cp)", min_value=0.0, value=0.0, step=100.0)
            st.caption("Chỉ hỗ trợ cổ phiếu thuộc rổ VN30. Có thể để số lượng và giá vốn bằng 0 nếu chỉ muốn theo dõi.")
            submitted = st.form_submit_button("Thêm vào danh mục", type="primary", use_container_width=True)
        if submitted:
            if not str(symbol).strip():
                st.warning("Hãy chọn mã cổ phiếu trước khi thêm.")
                return
            if str(symbol).strip().upper() not in vn30_symbols:
                st.warning("Chỉ có thể thêm cổ phiếu thuộc rổ VN30.")
                return
            try:
                updated = portfolio.add_position(pf["id"], symbol, quantity, average_cost or None)
            except ValueError as exc:
                st.warning(str(exc))
            except Exception:
                st.error("Chưa lưu được danh mục. Kiểm tra quyền ghi dữ liệu rồi thử lại.")
            else:
                st.session_state["current_portfolio"] = updated
                clear_analysis()
                st.session_state["portfolio_recent_symbol"] = str(symbol).strip().upper()
                st.session_state["portfolio_added_message"] = f'Đã lưu {str(symbol).strip().upper()} vào danh mục.'
                st.rerun()


def overview(m,pf):
    heading(m,"Bộ đo thanh khoản cổ phiếu","Có bao nhiêu mã đang khó thoát hàng? Theo dõi từ sổ lệnh và lịch sử thanh khoản.")
    if not m["demo"]:
        portfolio_controls(pf)
    s1,s2=st.columns([2,1])
    scope=s1.selectbox("Nhóm mã",["Danh mục VN30","Toàn bộ VN30"] if not m["demo"] else ["Danh sách minh họa","Cao và rất cao"])
    limit=s2.selectbox("Số mã trong bảng",[6,10,20])
    rows=m["rows"]
    if scope=="Danh mục VN30": rows=[r for r in rows if r["symbol"] in {p["symbol"] for p in pf["positions"]}]
    if scope=="Cao và rất cao": rows=[r for r in rows if r["level"] in ("Cao","Rất cao")]
    if not m["demo"] and rows and not any(r["spread"] is not None for r in rows):
        st.info("Các mã đã được lưu trong danh mục. Chưa nhận được sổ lệnh SSI hợp lệ nên spread, độ sâu và điểm rủi ro đang để trống.")
    valid=[r for r in rows if r["spread"] is not None]
    scored=[r for r in rows if r["score"] is not None]
    lowest=min(valid,key=lambda r:r["bid_depth"]) if valid else None
    high=sum(r["level"] in ("Cao","Rất cao") for r in scored)
    kpis([("Mã mức Cao / Rất cao",f'{high} / {len(scored)}' if scored else "—","Trong các mã đủ điểm",ORANGE),
          ("Spread trung bình",pct(mean(r["spread"] for r in valid)) if valid else "—","Trên các sổ lệnh hợp lệ","inherit"),
          ("Điểm rủi ro trung vị",num(median(r["score"] for r in scored)) if scored else "—","Thang điểm 0–100","inherit"),
          ("Mã có độ sâu thấp nhất",lowest["symbol"] if lowest else "—",billion(lowest["bid_depth"])+" tỷ ở 3 mức mua" if lowest else "Chưa có sổ lệnh hợp lệ","inherit")])
    wide,mid,rail=st.columns([1.4,1.12,.82])
    with wide:
        counts=Counter(r["level"] for r in scored)
        segments=[]
        start=0
        legend=''
        for level in reversed(models.LEVELS):
            end=start+100*counts[level]/max(len(scored),1)
            segments.append(f'{COLORS[level]} {start:.2f}% {end:.2f}%')
            start=end
            legend+=f'<div class="lm-pair"><span style="color:{COLORS[level]}">●　{e(level)}</span><b>{counts[level]} mã</b></div>'
        donut=f'<div class="lm-donut" style="background:conic-gradient({",".join(segments) if scored else "#34383F 0% 100%"})"><b>{len(scored)}<small>mã</small></b></div>'
        write(panel("Phân bố mức rủi ro","Mã đủ dữ liệu chấm điểm.",'<div class="lm-distribution">'+donut+'<div>'+legend+'</div></div>'))
        ordered = sorted(rows, key=lambda r: (r["score"] if r["score"] is not None else -1,
                                             r["symbol"] == st.session_state.get("portfolio_recent_symbol")), reverse=True)
        write(panel("Xếp hạng rủi ro thanh khoản","Điểm cao xếp trước.",ranked(ordered[:limit],True)))
    with mid:
        simulation_rows=m.get("collection_rows") or m["rows"]
        if simulation_rows:
            with st.container(border=True):
                write('<div class="lm-feature-marker"></div>'+title("Mô phỏng bán một khối lượng"))
                symbols=[r["symbol"] for r in simulation_rows]
                s=st.selectbox("Mã mô phỏng",symbols,index=symbols.index("PVD") if "PVD" in symbols else 0)
                r=next(r for r in simulation_rows if r["symbol"]==s)
                result=sweep(r,"sell",150000)
                slip=pct(result["slippage_pct"]/100) if result.get("vwap") else "—"
                write(f'<div class="lm-result small"><strong>{slip}</strong></div>'+pairs([("Khối lượng bán","150.000 cp"),("Giá khớp bình quân",num(result.get("vwap"))+" ₫")]))
                st.button("Chạy mô phỏng",type="primary",on_click=focus,args=(s,"simulation"))
            write(panel(f"{s} · Spread trong phiên","Dữ liệu theo thời điểm quote.",trend([p for p in m["series"].get(s,[]) if p[0].date()==m["now"].date()],[])))
            write(panel("Độ sâu 3 mức giá","Khối lượng mua và bán.",book_chart(r)))
        else: write(panel("Mô phỏng bán / mua","",empty("Danh sách hiện tại đang trống.")))
    with rail:
        conditions=models.alert_conditions({**m,"rows":m.get("collection_rows") or m["rows"]},DEFAULT_RULES)
        write(panel("Cảnh báo","",''.join(f'<div class="lm-note"><b>{e(s)}</b><small>{e(msg)}</small></div>' for s,_,_,msg,_ in conditions[:3]) or empty("Chưa phát hiện điều kiện cảnh báo.")))
        write(panel("Chất lượng dữ liệu","",pairs([("Sổ lệnh hợp lệ",str(len(valid))),("Đủ lịch sử",str(len(scored))),("Nguồn","Minh họa" if m["demo"] else "SSI")])))
        write(panel("Mã cần chú ý","",''.join(f'<div class="lm-pair"><b>{e(r["symbol"])}</b>{badge(r["level"])}</div>' for r in sorted(scored,key=lambda r:-r["score"])[:3]) or empty("Chưa có điểm.")))

