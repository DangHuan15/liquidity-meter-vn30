"""Small, responsive HTML panels for the reference layouts."""
import base64
from collections import defaultdict
from html import escape
from statistics import mean

import numpy as np
import streamlit as st

LIME, GREEN, AMBER, ORANGE, RED = "#B8F55A", "#5E9E14", "#F5C95A", "#FF9A5C", "#FF6B6B"
COLORS = {"Rất cao": RED, "Cao": ORANGE, "Trung bình": AMBER, "Vừa": AMBER, "Thấp": LIME, "Dữ liệu": "#A6AEB8"}
NAMES = {"spread_score":"Spread", "depth_score":"Độ sâu mỏng", "absorption":"Hấp thụ khối lượng", "imbalance_score":"Mất cân bằng sổ lệnh"}


def e(value):
    return escape(str(value), quote=True)


def num(value, digits=0):
    if value is None:
        return "—"
    return f"{value:,.{digits}f}".translate(str.maketrans({",":".", ".":",", "-":"−"}))


def pct(value, digits=2):
    return "—" if value is None else num(value*100, digits)+"%"


def billion(value):
    return num(value/1e9, 1) if value is not None else "—"


def write(markup):
    st.markdown("".join(line.strip() for line in markup.splitlines()), unsafe_allow_html=True)


def title(name, sub=""):
    return f'<div class="lm-title">{e(name)}</div><div class="lm-sub">{e(sub)}</div>'


def panel(name, sub, content, variant=""):
    return f'<section class="lm-card {variant}">{title(name,sub)}{content}</section>'


def badge(text):
    color=COLORS.get(text, "#A6AEB8")
    return f'<span class="lm-badge" style="color:{chr(35)+'251010' if color==RED else color};background:{color if color==RED else color+'28'}">{e(text)}</span>'


def kpis(items):
    write('<div class="lm-kpis">'+''.join(f'<div class="lm-card"><label>{e(label)}</label><strong style="color:{color}">{e(value)}</strong><small>{e(sub)}</small></div>' for label,value,sub,color in items)+'</div>')


def empty(text):
    return f'<div class="lm-empty">{e(text)}</div>'


def table(headers, rows):
    # Callers escape arbitrary text before composing cells (badges/bars are HTML).
    return '<div class="lm-scroll"><table class="lm-table"><thead><tr>'+''.join(f'<th>{e(h)}</th>' for h in headers)+'</tr></thead><tbody>'+''.join('<tr>'+''.join(f'<td>{v}</td>' for v in row)+'</tr>' for row in rows)+'</tbody></table></div>'


def pairs(items):
    return ''.join(f'<div class="lm-pair"><span>{e(k)}</span><b>{e(v)}</b></div>' for k,v in items)


def ring(score, shade):
    return f'<div class="lm-ring" style="background:conic-gradient({shade} {score or 0}%,#34383D 0)"><b>{num(score)}</b></div>'


def reasons(row):
    total=sum(row["breakdown"].values())
    bars=''
    for i,(k,v) in enumerate(row["breakdown"].items()):
        part=v/total if total else 0
        bars+=f'<div class="lm-scoreline"><div>{e(NAMES.get(k,k))}<b>{pct(part,0)}</b></div><i style="width:{part*100:.1f}%;background:{[LIME,GREEN,AMBER,ORANGE][i]}"></i></div>'
    return '<div class="lm-scoreintro">'+ring(row["score"],COLORS.get(row["level"],GREEN))+f'<span>{e(row["reason"])}</span></div>'+(bars or empty("Chưa đủ 5 phiên quote tham chiếu để phân rã điểm."))


def graphic(svg, label):
    encoded=base64.b64encode(svg.encode()).decode()
    return f'<img class="lm-graphic" alt="{e(label)}" src="data:image/svg+xml;base64,{encoded}">'


def trend(points, reference, depth=False, five=False):
    if not points:
        return empty("Chưa có mẫu sổ lệnh hợp lệ trong khoảng đã chọn.")
    idx=2 if depth else 1
    factor=1e-9 if depth else 100
    vals=[p[idx]*factor for p in points]
    bounds=np.percentile([p[idx]*factor for p in reference],[25,75]) if reference else None
    cap=max(vals+([float(bounds[1])] if bounds is not None else [])+[.00001])*1.18
    x0, x1, y0, y1 = 42, 620, 13, 181
    y=lambda v:y1-(y1-y0)*v/cap
    t0,t1=points[0][0],points[-1][0]
    coords=[(x0+(x1-x0)*(p[0]-t0).total_seconds()/max((t1-t0).total_seconds(),1),y(v)) for p,v in zip(points,vals)]
    line=' '.join(f'{x:.2f},{yy:.2f}' for x,yy in coords)
    svg='<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 638 210" font-family="Segoe UI,Arial,sans-serif" font-size="11" fill="#A6AEB8"><defs><linearGradient id="area" x2="0" y2="1" gradientUnits="objectBoundingBox"><stop stop-color="#B8F55A" stop-opacity=".4"/><stop offset="1" stop-color="#B8F55A" stop-opacity="0"/></linearGradient></defs>'
    for f in [0,.33,.66,1]:
        yy=y(cap*f)
        svg+=f'<path d="M{x0} {yy}H{x1}" stroke="#34383F"/><text x="1" y="{yy+4}">{num(f*cap,1)}{" tỷ" if depth else "%"}</text>'
    if bounds is not None:
        svg+=f'<rect x="{x0}" y="{y(bounds[1])}" width="{x1-x0}" height="{max(1,y(bounds[0])-y(bounds[1]))}" fill="#A4AAB2" opacity=".15"/>'
    svg+=f'<polygon points="{x0},{y1} {line} {coords[-1][0]},{y1}" fill="url(#area)"/><polyline points="{line}" stroke="{LIME}" fill="none" stroke-width="2.8" stroke-linejoin="round"/>'
    for i,((x,yy),v) in enumerate(zip(coords,vals)):
        if len(vals)==1 or (bounds is not None and v>bounds[1] and (i==0 or vals[i-1]<=bounds[1] or i==len(vals)-1)):
            svg+=f'<circle cx="{x}" cy="{yy}" r="4" fill="{RED if bounds is not None else LIME}"/>'
    for i in sorted(set([0,len(points)//2,len(points)-1])):
        dt=points[i][0]
        svg+=f'<text x="{coords[i][0]}" y="205" text-anchor="{"start" if i==0 else "end" if i==len(points)-1 else "middle"}">{dt.strftime("%d/%m" if five else "%H:%M")}</text>'
    return graphic(svg+'</svg>',"Đường độ sâu mua" if depth else "Đường spread và dải phân vị lịch sử")


def book_chart(row):
    book=row['book'].get('quote',{})
    bids,asks=book.get('bids',[])[:3],book.get('asks',[])[:3]
    if not bids and not asks:
        return empty("Chưa có các mức giá mua và bán.")
    maxqty=max(q for _,q in bids+asks)
    body=""
    for i in range(max(len(bids),len(asks))):
        cells=[]
        for side,levels in [('bid',bids),('ask',asks)]:
            if i<len(levels):
                p,q=levels[i]
                cells.append(f'<div class="lm-side {side}"><span>{num(p)} <em>· {num(q)} cp</em></span><i style="width:{100*q/maxqty:.1f}%"></i></div>')
            else:
                cells.append('<div class="lm-side"></div>')
        body+='<div class="lm-bookrow">'+''.join(cells)+'</div>'
    return '<div class="lm-bookhead"><span>MUA · GIÁ / KL</span><span>BÁN · GIÁ / KL</span></div>'+body


def heat(points):
    days=sorted({p[0].date() for p in points})[-5:]
    if not days:
        return empty("Chưa có mẫu spread theo khung giờ.")
    slots=[540,600,660,780,840]
    labels=["09:00","10:00","11:00","13:00","14:00"]
    bins=defaultdict(list)
    for dt,spread,_ in points:
        minute=dt.hour*60+dt.minute
        if dt.date() in days and 540<=minute<870:
            bins[dt.date(),max(i for i,start in enumerate(slots) if start<=minute)].append(spread)
    values=[mean(v) for v in bins.values()]
    if not values:
        return empty("Chưa có mẫu trong giờ giao dịch.")
    lo,hi=min(values),max(values)
    markup='<div class="lm-heat"><i></i>'+''.join(f'<small>{label}</small>' for label in labels)
    for day in days:
        markup+=f'<small>{day.strftime("%d/%m")}</small>'
        for i in range(len(slots)):
            samples=bins.get((day,i))
            v=mean(samples) if samples else None
            color="#30343A"
            if v is not None:
                ratio=(v-lo)/max(hi-lo,1e-10)
                color=["#526838","#63833D","#86A348","#AB864F","#C7765E",RED][min(5,int(ratio*6))]
            markup+=f'<i title="{day} · {slots[i]//60:02}:{slots[i]%60:02} · {pct(v)}" style="background:{color}"></i>'
    return markup+'</div><small>Ô xám chỉ khung giờ chưa có mẫu.</small>'


def bars(items, formatter, color=GREEN, last=LIME):
    if not items:
        return empty("Chưa có quan sát trong khoảng đã chọn.")
    high=max(v for _,v in items) or 1
    return '<div class="lm-bars">'+''.join(f'<div><b>{e(formatter(v))}</b><i style="height:{max(2,100*v/high):.1f}px;background:{last if i==len(items)-1 else color}"></i><small>{e(k)}</small></div>' for i,(k,v) in enumerate(items))+'</div>'

