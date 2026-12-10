#!/usr/bin/env python3
"""
update_prices.py — خط لوله داده آنلاین Irochand (آهن‌چند)
============================================================
۱) خواندن قیمت‌های روز از منابع وب (ahan100.com — جدول‌های بازار/آهن صد)
۲) ادغام با داده قبلی (data/prices.json) برای ساخت ستون «دیروز»
۳) اقلام بدون منبع روزانه از scripts/seed.json (تحقیق ۱۹ آذر ۱۴۰۵) با تاریخ دقیق
۴) تولید web/board.html (تابلوی آنلاین) + data/prices.json

این اسکریپت در GitHub Actions با cron هر ۳ ساعت و به‌صورت دستی اجرا می‌شود.
در صورت شکست همه منابع، داده قبلی حفظ می‌شود و خروجی موفق می‌ماند.
"""
import json
import gzip
import io
import re
import sys
import ssl
import urllib.request
from datetime import datetime, timedelta, timezone

BASE = "https://ahan100.com"
SOURCES = [
    ("rebar",      f"{BASE}/rebar/ribbed-rebar/"),
    ("beam",       f"{BASE}/beam/"),
    ("honeycomb",  f"{BASE}/beam/honeycomb-beam/"),
    ("black",      f"{BASE}/steel-sheet/black-sheet/"),
    ("galv",       f"{BASE}/steel-sheet/galvanized-sheet/"),
    ("oil",        f"{BASE}/steel-sheet/oiled-sheet/"),
    ("corner",     f"{BASE}/corner/"),
    ("stud",       f"{BASE}/stud/"),
    ("profile",    f"{BASE}/profile/"),
]
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")
TZ_IR = timezone(timedelta(hours=3, minutes=30))
FA_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")

# ---------------- تاریخ جلالی ( لنگر: ۱ فروردین ۱۴۰۵ = ۲۰۲۶/۰۳/۲۱ ) ----------------
# اعتبارسنجی: ۱۴۰۳/۱/۱=2024-03-20، ۱۴۰۴/۱/۱=2025-03-2۱، ۱۴۰۵/۱/۱=2026-03-21،
# ۱۴۰۵/۹/۱۹=2026-12-10 (منابع novinpars/radman همین را چاپ می‌کنند)
J_MONTHS = ["فروردین", "Ordibehesht".replace("Ordibehesht", "اردیبهشت"), "خرداد",
            "تیر", "مرداد", "شهریور", "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند"]
ANCHOR_G = datetime(2026, 3, 21).date()
ANCHOR_J = (1405, 1, 1)


def _jleap(y: int) -> bool:
    return y % 4 == 3


def _jmlen(y: int, m: int) -> int:
    # ماه‌های ۱ تا ۶ = ۳۱ روز (تیر/مرداد/شهریور ۳۱ روزه‌اند، نه ۳۰!)
    if m <= 6:
        return 31
    if m <= 11:
        return 30
    return 30 if _jleap(y) else 29


def g2j(gd) -> tuple:
    """convert datetime.date -> (jy, jm, jd)"""
    delta = (gd - ANCHOR_G).days
    jy, jm, jd = ANCHOR_J
    if delta >= 0:
        while True:
            ylen = 366 if _jleap(jy) else 365
            if delta < ylen:
                break
            delta -= ylen
            jy += 1
        m = 1
        while True:
            ml = _jmlen(jy, m)
            if delta < ml:
                break
            delta -= ml
            m += 1
        return jy, m, delta + 1
    # backward (نادر، برای تاریخ‌های قبل از لنگر)
    while True:
        jy -= 1
        ylen = 366 if _jleap(jy) else 365
        if delta + ylen >= 0:
            delta += ylen
            break
        delta += ylen
    m = 1
    while True:
        ml = _jmlen(jy, m)
        if delta < ml:
            break
        delta -= ml
        m += 1
    return jy, m, delta + 1


def jalali_str(gd) -> str:
    jy, jm, jd = g2j(gd)
    return f"{jd} {J_MONTHS[jm - 1]} {jy}"


def fm(n) -> str:
    """int -> متن با جداکننده هزارگان فارسی"""
    if n is None:
        return "—"
    return f"{int(n):,}".replace(",", "\u066c")


# ---------------- دریافت و پارس جدول ----------------
def fetch(url: str) -> str:
    ctx = ssl.create_default_context()
    last = None
    for _ in range(2):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": UA,
                "Accept": "text/html,application/xhtml+xml",
                "Accept-Encoding": "gzip",
                "Accept-Language": "fa,en;q=0.8",
            })
            with urllib.request.urlopen(req, timeout=25, context=ctx) as r:
                raw = r.read()
                if r.headers.get("Content-Encoding") == "gzip":
                    raw = gzip.GzipFile(fileobj=io.BytesIO(raw)).read()
                return raw.decode("utf-8", errors="ignore")
        except Exception as e:  # noqa: BLE001
            last = e
    raise last


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def parse_int(s):
    if s is None:
        return None
    s = s.translate(FA_DIGITS)
    s = s.replace("\u066c", "").replace(",", "").replace(" ", "")
    return int(s) if re.fullmatch(r"\d+", s) else None


def parse_float(s):
    if s is None:
        return None
    s = s.translate(FA_DIGITS).replace(" ", "")
    try:
        return float(s)
    except ValueError:
        return None


def parse_tables(html: str):
    """-> list of (header_list, rows_list_of_cell_lists)"""
    out = []
    for t in re.findall(r"<table[^>]*>.*?</table>", html, re.S):
        rows = []
        for r in re.findall(r"<tr[^>]*>(.*?)</tr>", t, re.S):
            cells = re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", r, re.S)
            vals = [norm(re.sub(r"<[^>]+>", " ", c).replace("\xa0", " ")) for c in cells]
            rows.append(vals)
        if rows:
            out.append(rows)
    return out


def price_tables(html: str):
    """فقط جدول‌هایی که ستون «قیمت بازار» دارند"""
    result = []
    for rows in parse_tables(html):
        header_i = None
        m_idx = a_idx = w_idx = None
        for i, r in enumerate(rows[:3]):
            joined = " ".join(r)
            if "نام محصول" in joined and "قیمت بازار" in joined:
                header_i = i
                for j, c in enumerate(r):
                    if "قیمت بازار" in c:
                        m_idx = j
                    if "قیمت آهن صد" in c:
                        a_idx = j
                    if "وزن" in c:
                        w_idx = j
                break
        if header_i is None or m_idx is None:
            continue
        if a_idx is None:
            a_idx = m_idx + 1
        body = rows[header_i + 1:]
        result.append((body, m_idx, a_idx, w_idx))
    return result


def items_from(html: str):
    """-> list of dict(name, market, ahansad, weight)"""
    items = []
    for body, m_idx, a_idx, w_idx in price_tables(html):
        for r in body:
            if not r or not r[0]:
                continue
            name = r[0]
            if "نام محصول" in name or "قیمت" == name:
                continue
            market = parse_int(r[m_idx]) if m_idx < len(r) else None
            ahansad = parse_int(r[a_idx]) if a_idx < len(r) else None
            weight = parse_float(r[w_idx]) if (w_idx is not None and w_idx < len(r)) else None
            items.append({"name": name, "market": market, "ahansad": ahansad, "weight": weight})
    return items


# ---------------- ساخت بلوک‌ها ----------------
def yesterday_for(prev_map, bid, rid, today, t):
    p = prev_map.get((bid, rid))
    if not p:
        return None
    if p.get("d") != today:
        return p.get("t")
    return p.get("y")


def make_row(rid, cells, t, y, d, stale=False):
    r = {"id": rid, "c": cells, "t": t, "y": y, "d": d}
    if stale:
        r["stale"] = True
    return r


def build_rebar_avg(items, prev_map, today):
    by_size = {}
    for it in items:
        m = re.match(r"میلگرد\s+(\d+)", it["name"])
        if not m or it["market"] is None:
            continue
        by_size.setdefault(int(m.group(1)), []).append(it["market"])
    rows = []
    for size in sorted(by_size):
        vals = by_size[size]
        avg = round(sum(vals) / len(vals) / 100) * 100
        y = yesterday_for(prev_map, "rebar_avg", f"rb.{size}", today, avg)
        rows.append(make_row(f"rb.{size}",
                             [str(size), fm(min(vals)), fm(max(vals)), fm(avg), fm(y)],
                             avg, y, today))
    if not rows:
        return None
    return {"id": "rebar_avg", "title": "میلگرد آجدار — بازار (تومان/کیلو)",
            "cols": ["سایز", "کمترین", "بیشترین", "امروز (میانگین)", "دیروز"],
            "rows": rows,
            "footer": f"میانگین از {sum(len(v) for v in by_size.values())} نرخ بازار در {len(by_size)} سایز — منبع: ahan100.com — دریافت: {today}"}


def build_rebar_matrix(items, today):
    sizes_wanted = [14, 16, 18]
    grid = {}
    factories = set()
    for it in items:
        m = re.match(r"میلگرد\s+(\d+)\s+(.+)$", it["name"])
        if not m or it["market"] is None:
            continue
        size, fac = int(m.group(1)), m.group(2).strip()
        fac = re.sub(r"\s*A[23]\s*$", "", fac)
        if size in sizes_wanted:
            grid[(fac, size)] = it["market"]
            factories.add(fac)
    if not grid:
        return None
    rows = []
    for fac in sorted(factories):
        cells = [fac]
        ok = False
        for s in sizes_wanted:
            v = grid.get((fac, s))
            if v is not None:
                ok = True
            cells.append(fm(v))
        if ok:
            rows.append(make_row(f"rbm.{fac}", cells, None, None, today))
    if not rows:
        return None
    return {"id": "rebar_matrix", "title": "میلگرد — نرخ کارخانه‌ها (تومان/کیلو، امروز)",
            "cols": ["کارخانه", "امروز ۱۴", "امروز ۱۶", "امروز ۱۸"],
            "rows": rows,
            "footer": f"قیمت‌های روز کارخانه‌ها — منبع: ahan100.com — دریافت: {today}"}


def parse_ipe(name, market):
    unit = "kg" if "کیلویی" in name else ("branch" if "شاخه" in name else None)
    m = re.search(r"IPE\s*(\d+)", name)
    if m:
        size = int(m.group(1))
        rest = re.sub(r"تیرآهن\s*IPE\s*\d+\s*", "", name)
    else:
        m = re.search(r"تیرآهن\s+(\d+)\s+(.+?)\s*\(IPE\)", name)
        if not m:
            return None
        size = int(m.group(1))
        rest = m.group(2)
    rest = re.sub(r"[（(]\s*(کیلویی|شاخه‌ای|شاخه)\s*[)）]", "", rest).strip()
    if unit is None:
        unit = "branch" if (market or 0) > 1_000_000 else "kg"
    return size, rest, unit


def build_ipe(items, prev_map, today):
    kg_rows, br_rows = [], []
    for it in items:
        p = parse_ipe(it["name"], it["market"])
        if not p or it["market"] is None:
            continue
        size, fac, unit = p
        fac = fac.strip(" -–—|")
        if unit == "kg":
            rid = f"ipe.{size}.{fac}"
            y = yesterday_for(prev_map, "ipe_kg", rid, today, it["market"])
            kg_rows.append(make_row(rid, [str(size), fac, fm(it["market"]), fm(y)],
                                    it["market"], y, today))
        else:
            rid = f"ipeb.{size}.{fac}"
            y = yesterday_for(prev_map, "ipe_branch", rid, today, it["market"])
            w = fm(it["weight"]) if it["weight"] else "—"
            br_rows.append(make_row(rid, [str(size), fac, w, fm(it["market"]), fm(y)],
                                    it["market"], y, today))
    kg_rows.sort(key=lambda r: (int(r["c"][0]), r["c"][1]))
    br_rows.sort(key=lambda r: (int(r["c"][0]), r["c"][1]))
    out = []
    if kg_rows:
        out.append({"id": "ipe_kg", "title": "تیرآهن IPE — کارخانه‌ها (تومان/کیلو)",
                    "cols": ["سایز", "کارخانه", "امروز", "دیروز"], "rows": kg_rows,
                    "footer": f"منبع: ahan100.com — دریافت: {today}"})
    if br_rows:
        out.append({"id": "ipe_branch", "title": "تیرآهن IPE — قیمت هر شاخه (تومان)",
                    "cols": ["سایز", "کارخانه", "وزن شاخه (kg)", "امروز", "دیروز"], "rows": br_rows,
                    "footer": f"منبع: ahan100.com — دریافت: {today}"})
    return out


def build_ha(items, kind, prev_map, today, bid, title):
    seen, rows = set(), []
    for it in items:
        m = re.search(rf"هاش\s+{kind}\s+سایز\s+(\d+)", it["name"])
        if not m or it["market"] is None:
            continue
        size = int(m.group(1))
        if size in seen:
            continue
        seen.add(size)
        y = yesterday_for(prev_map, bid, f"{kind.lower()}.{size}", today, it["market"])
        w = fm(it["weight"]) if it["weight"] else "—"
        rows.append(make_row(f"{kind.lower()}.{size}", [str(size), w, fm(it["market"]), fm(y)],
                             it["market"], y, today))
    if not rows:
        return None
    rows.sort(key=lambda r: int(r["c"][0]))
    return {"id": bid, "title": title, "cols": ["سایز (سانتی)", "وزن شاخه (kg)", "امروز", "دیروز"],
            "rows": rows, "footer": f"منبع: ahan100.com — دریافت: {today}"}


def build_honeycomb(items, prev_map, today):
    rows = []
    for it in items:
        if "لانه زنبوری" not in it["name"] or it["market"] is None:
            continue
        m = re.search(r"تیرآهن\s+(\d+)", it["name"])
        if not m:
            continue
        size = int(m.group(1))
        y = yesterday_for(prev_map, "honeycomb", f"hc.{size}", today, it["market"])
        w = fm(it["weight"]) if it["weight"] else "—"
        rows.append(make_row(f"hc.{size}", [str(size), w, fm(it["market"]), fm(y)],
                             it["market"], y, today))
    if not rows:
        return None
    rows.sort(key=lambda r: int(r["c"][0]))
    return {"id": "honeycomb", "title": "تیرآهن لانه‌زنبوری (تومان/هر شاخه ۱۲ م)",
            "cols": ["سایز", "وزن شاخه (kg)", "امروز", "دیروز"], "rows": rows,
            "footer": f"منبع: ahan100.com — دریافت: {today}"}


def factory_of(name: str) -> str:
    for f in ["فولاد مبارکه", "مبارکه", "اکسین", "کاویان", "تاراز", "هفت الماس",
              "فولاد غرب", "روی اندود", "ناب تبریز", "شکفته", "اسپیرال", "آریان",
              "کاشان", "غرب"]:
        if f in name:
            return {"مبارکه": "مبارکه", "غرب": "فولاد غرب"}.get(f, f)
    return "—"


def build_sheet(items, prev_map, today, bid, title, thick_re, cols, footer_extra=""):
    rows, seen = [], set()
    parsed = []
    for it in items:
        m = re.search(thick_re, it["name"])
        if not m:
            continue
        thick = m.group(1)
        fac = factory_of(it["name"])
        w = re.search(r"عرض\s+(\d+)", it["name"])
        label = f"{fac} / عرض {w.group(1)}" if (w and fac != "—") else fac
        key = (thick, label, it["market"])
        if key in seen:
            continue
        seen.add(key)
        try:
            sortk = float(thick)
        except ValueError:
            continue
        parsed.append((sortk, thick, label, it))
    parsed.sort(key=lambda x: (x[0], x[1]))
    for _, thick, label, it in parsed:
        rid = f"{bid}.{thick}.{label}"
        if it["market"] is None:
            rows.append(make_row(rid, [thick, label, "استعلام", "—"], None, None, today))
            continue
        y = yesterday_for(prev_map, bid, rid, today, it["market"])
        rows.append(make_row(rid, [thick, label, fm(it["market"]), fm(y)],
                             it["market"], y, today))
    if not rows:
        return None
    return {"id": bid, "title": title, "cols": cols, "rows": rows,
            "footer": f"{footer_extra}منبع: ahan100.com — دریافت: {today}".strip()}


def build_corner(items, prev_map, today):
    by_t = {}
    for it in items:
        m = re.search(r"ضخامت\s+([\d.]+)", it["name"])
        if not m or it["market"] is None:
            continue
        t = m.group(1)
        by_t.setdefault(t, []).append(it["market"])
    rows = []
    for t in sorted(by_t, key=float):
        vals = by_t[t]
        avg = round(sum(vals) / len(vals) / 100) * 100
        y = yesterday_for(prev_map, "corner", f"cr.{t}", today, avg)
        rows.append(make_row(f"cr.{t}", [t, fm(min(vals)), fm(max(vals)), fm(avg), fm(y)],
                             avg, y, today))
    if not rows:
        return None
    return {"id": "corner", "title": "نبشی — بازار (تومان/کیلو)",
            "cols": ["ضخامت (mm)", "کمترین", "بیشترین", "امروز (میانگین)", "دیروز"],
            "rows": rows,
            "footer": f"میانگین از {sum(len(v) for v in by_t.values())} نرخ — منبع: ahan100.com — دریافت: {today}"}


def build_naodani(items, prev_map, today):
    picked = {}
    order = []
    for it in items:
        if "ناودانی" not in it["name"]:
            continue
        rid = "nd." + re.sub(r"\s+", "_", it["name"])
        # نرخ دار نسبت به «استعلام» اولویت دارد
        if rid not in picked:
            order.append(rid)
            picked[rid] = it
        elif picked[rid]["market"] is None and it["market"] is not None:
            picked[rid] = it
    rows = []
    for rid in order:
        it = picked[rid]
        label = it["name"].replace("ناودانی", "", 1).strip(" ،,-–—") or it["name"]
        wtxt = fm(it["weight"]) if it["weight"] else "—"
        if it["market"] is None:
            rows.append(make_row(rid, [label, wtxt, "استعلام", "—"], None, None, today))
            continue
        y = yesterday_for(prev_map, "naodani", rid, today, it["market"])
        rows.append(make_row(rid, [label, wtxt, fm(it["market"]), fm(y)],
                             it["market"], y, today))
    if not rows:
        return None
    return {"id": "naodani", "title": "ناودانی (تومان/کیلو)",
            "cols": ["سایز / نوع", "وزن (kg)", "امروز", "دیروز"], "rows": rows,
            "footer": f"منبع: ahan100.com — دریافت: {today}"}


def build_profile(items, prev_map, today):
    rows, seen = [], set()
    for it in items:
        m = re.match(r"پروفیل\s+(\d+\*\d+)\s+ضخامت\s+([\d.]+)", it["name"])
        if not m:
            continue
        size, t = m.group(1), m.group(2)
        rid = f"pf.{size}.{t}"
        if rid in seen:
            continue
        seen.add(rid)
        w = fm(it["weight"]) if it["weight"] else "—"
        if it["market"] is None:
            rows.append(make_row(rid, [f"{size} ضخامت {t}", w, "استعلام", "—"], None, None, today))
            continue
        y = yesterday_for(prev_map, "profile", rid, today, it["market"])
        rows.append(make_row(rid, [f"{size} ضخامت {t}", w, fm(it["market"]), fm(y)],
                             it["market"], y, today))
    if not rows:
        return None
    return {"id": "profile", "title": "پروفیل (قوطی) — تومان/کیلو",
            "cols": ["سایز (mm)", "وزن شاخه ۶ م (kg)", "امروز", "دیروز"], "rows": rows,
            "footer": f"منبع: ahan100.com — دریافت: {today}"}


def build_latchki(black_items, prev_map, today):
    base_by_t = {}
    all_6_15 = []
    for it in black_items:
        m = re.search(r"ضخامت\s+([\d.]+)", it["name"])
        if not m or it["market"] is None:
            continue
        t = float(m.group(1))
        if "مبارکه" in it["name"]:
            base_by_t.setdefault(t, []).append(it["market"])
        if 6 <= t <= 15:
            all_6_15.append((t, it["market"]))
    if not base_by_t and all_6_15:
        for t, v in all_6_15:
            base_by_t.setdefault(t, []).append(v)
    rows = []
    for t in [6.0, 8.0, 10.0, 12.0, 15.0]:
        if t not in base_by_t:
            continue
        base = round(sum(base_by_t[t]) / len(base_by_t[t]))
        est = round(base * 1.15 / 100) * 100
        key = ("%g" % t)
        y = yesterday_for(prev_map, "latchki", f"lch.{key}", today, est)
        rows.append(make_row(f"lch.{key}", [key, fm(base), fm(est), fm(y)], est, y, today))
    if not rows:
        return None
    return {"id": "latchki", "title": "لچکی (ورق اتصال ST37) — تومان/کیلو",
            "cols": ["ضخامت (میل)", "ورق پایه (امروز)", "لچکی تخمینی", "دیروز"],
            "rows": rows,
            "footer": "فرمول بازار: قیمت ورق سیاه + ~۱۵٪ اجرت برش و پانچ (تخمین). قطعات سوراخ‌دار سفارشی: استعلام. منبع ورق: ahan100.com — دریافت: " + today}


# ---------------- رندر HTML ----------------
def render_html(data: dict) -> str:
    blocks_html = []
    for b in data["blocks"]:
        if not b.get("rows"):
            continue
        cols = b["cols"]
        head = "".join(f"<th>{c}</th>" for c in cols)
        body = []
        for i, r in enumerate(b["rows"]):
            tds = []
            for j, cell in enumerate(r["c"]):
                col = cols[j] if j < len(cols) else ""
                cls = ""
                if "امروز" in col:
                    cls = ' class="today"'
                elif "دیروز" in col:
                    cls = ' class="yday"'
                elif "تاریخ" in col or "منبع" in col:
                    cls = ' class="note"'
                val = cell if cell is not None else "—"
                tds.append(f"<td{cls}>{val}</td>")
            alt = ' class="alt"' if i % 2 else ""
            rid = r.get("id") or ""
            rid_attr = f' data-rid="{rid}"' if rid else ""
            body.append(f"<tr{alt}{rid_attr}>{''.join(tds)}</tr>")
        note = f'<div class="blocknote">{b["footer"]}</div>' if b.get("footer") else ""
        wide = ' style="grid-column:1 / -1"' if b.get("wide") else ""
        blocks_html.append(
            f'<div class="block"{wide}><h2>{b["title"]}</h2>'
            f'<div class="tw"><table><tr>{head}</tr>{"".join(body)}</table></div>{note}</div>')

    sources = " • ".join(
        f'{s["key"]}: {s["status"]}' + (f' ({s.get("error")})' if s.get("error") else "")
        for s in data.get("sources", []))
    gen_j = data["generated_at"]
    gen_i = data.get("generated_at_iso", "")
    btitle = data.get("title", "تابلوی قیمت روز آهن‌آلات — نسخه آنلاین")
    bsub = data.get("subtitle", "Irochand (آهن‌چند) — داده زنده، دریافت خودکار هر ۳ ساعت")
    ftitle = data.get("html_title", btitle)
    fextra = data.get("footer_extra", "")

    return f"""<!DOCTYPE html>
<html lang="fa" dir="rtl">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta name="generated-at" content="{gen_i}">
<title>{ftitle}</title>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{ font-family: Tahoma, "B Nazanin", sans-serif; background: #efe9dc; color: #111; padding: 12px; font-size: 14px; -webkit-text-size-adjust: 100%; }}
  .board {{ max-width: 1440px; margin: 0 auto; background: #fbf8f1; border: 4px solid #111; padding: 12px; }}
  .banner {{ background: #0b3d91; color: #fff; border: 3px solid #111; text-align: center; padding: 12px 8px; margin-bottom: 8px; }}
  .banner h1 {{ font-size: 26px; }}
  .banner .sub {{ font-size: 14px; margin-top: 4px; color: #ffd34d; font-weight: bold; }}
  .datebar {{ border: 3px solid #111; background: #111; color: #fff; text-align: center; font-size: 15px; font-weight: bold; padding: 6px; margin-bottom: 10px; }}
  .datebar .red {{ color: #ff5252; }}
  .grid {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; align-items: start; }}
  @media (max-width: 1080px) {{ .grid {{ grid-template-columns: repeat(2, 1fr); }} }}
  @media (max-width: 700px) {{ .grid {{ grid-template-columns: 1fr; }} }}
  .block {{ border: 3px solid #111; background: #fff; min-width: 0; overflow: hidden; }}
  .block > h2 {{ color: #c00000; border-bottom: 3px solid #111; text-align: center; font-size: 17px; padding: 5px 6px; line-height: 1.6; overflow-wrap: anywhere; }}
  .tw {{ overflow-x: auto; -webkit-overflow-scrolling: touch; }}
  table {{ width: 100%; border-collapse: collapse; }}
  th, td {{ border: 1px solid #444; padding: 4px 5px; text-align: center; font-size: 13px;
            word-break: break-word; overflow-wrap: anywhere; line-height: 1.8; }}
  th {{ background: #e8e2d4; overflow-wrap: anywhere; }}
  td.today {{ color: #c00000; font-weight: bold; background: #fff6f6; }}
  td.yday {{ color: #111; }}
  td.note {{ font-size: 12px; color: #333; background: #f7f7f2; }}
  tr.alt td {{ background: #fafafa; }}
  .blocknote {{ font-size: 11.5px; color: #444; background: #f3f0e7; border-top: 1px solid #999; padding: 5px 7px; line-height: 1.9; text-align: justify; overflow-wrap: anywhere; }}
  @media (max-width: 700px) {{
    body {{ font-size: 13px; padding: 6px; }}
    th, td {{ padding: 3px 3px; font-size: 12px; line-height: 1.7; }}
    .block > h2 {{ font-size: 15px; }}
    .banner h1 {{ font-size: 19px; }}
    .datebar {{ font-size: 13px; }}
  }}
  .footer {{ margin-top: 12px; border: 3px solid #111; background: #fbf8f1; padding: 10px; font-size: 12px; line-height: 2; }}
  .footer b {{ color: #c00000; }}
</style>
</head>
<body>
<div class="board">
  <div class="banner">
    <h1>{btitle}</h1>
    <div class="sub">{bsub}</div>
  </div>
  <div class="datebar">
    آخرین به‌روزرسانی داده: <span class="red">{gen_j}</span> &nbsp;|&nbsp; {gen_i}
  </div>
  <div class="grid">
    {"".join(blocks_html)}
  </div>
  <div class="footer">
    <b>منابع این نوبت:</b> {sources}<br>
    <b>راهنما:</b> قرمز = قیمت امروز • مشکی = دیروز • † = نرخ قدیمی‌تر یا تخمین (تاریخ در ستون/پاورقی) • «استعلام» = قیمت لحظه‌ای تلفنی.<br>
    <b>تذکر:</b> قیمت‌ها از جدول‌های عمومی بازار خوانده می‌شود و جنبه اطلاع‌رسانی دارد؛ قبل از معامله استعلام لحظه‌ای بگیرید.
    مالیات بر ارزش افزوده، حمل و بارگیری جداگانه محاسبه می‌شود. اقلام بدون منبع روزانه (سپری، گلمیخ، وال‌پست، تیرچه، INP) با تاریخ آخرین نرخ ثبت‌شده نمایش داده می‌شوند.
    <br><b>تولید:</b> scripts/update_prices.py — اکشن «Update online prices» (هر ۳ ساعت + دستی).
    {fextra}
  </div>
</div>
<script>
  (function w(n){{n.childNodes.forEach(function(c){{if(c.nodeType===3){{c.data=c.data.replace(/[0-9]/g,function(d){{return '۰۱۲۳۴۵۶۷۸۹'[+d];}});}}else if(c.nodeType===1&&c.tagName!=='SCRIPT'){{w(c);}}}});}})(document.body);
</script>
</body>
</html>"""


# ---------------- main ----------------
def main():
    now = datetime.now(TZ_IR)
    today = jalali_str(now.date())
    gen_iso = now.isoformat(timespec="minutes")

    # داده قبلی
    prev = {}
    prev_blocks = {}
    try:
        with open("data/prices.json", encoding="utf-8") as f:
            prev = json.load(f)
        prev_blocks = {b["id"]: b for b in prev.get("blocks", [])}
    except Exception:  # noqa: BLE001
        pass
    prev_map = {}
    for b in prev_blocks.values():
        for r in b.get("rows", []):
            prev_map[(b["id"], r.get("id"))] = r

    # seed
    with open("scripts/seed.json", encoding="utf-8") as f:
        seed = json.load(f)

    # دریافت منابع
    fetched = {}
    sources_meta = []
    for key, url in SOURCES:
        try:
            html = fetch(url)
            its = items_from(html)
            fetched[key] = its
            sources_meta.append({"key": key, "url": url, "status": "ok", "rows": len(its)})
            print(f"[ok] {key}: {len(its)} items")
        except Exception as e:  # noqa: BLE001
            sources_meta.append({"key": key, "url": url, "status": "failed",
                                 "error": str(e)[:120]})
            print(f"[fail] {key}: {e}", file=sys.stderr)

    blocks = []

    def keep_or_none(b):
        """اگر بلوک تازه ساخته نشد، بلوک قبلی را نگه دار"""
        return b

    # ۱ میلگرد
    if "rebar" in fetched:
        b = build_rebar_avg(fetched["rebar"], prev_map, today)
        if b:
            blocks.append(b)
        b = build_rebar_matrix(fetched["rebar"], today)
        if b:
            blocks.append(b)
    else:
        for bid in ("rebar_avg", "rebar_matrix"):
            if bid in prev_blocks:
                blocks.append(prev_blocks[bid])

    # ۲ تیرآهن
    if "beam" in fetched:
        blocks.extend(build_ipe(fetched["beam"], prev_map, today))
        b = build_ha(fetched["beam"], "HEA", prev_map, today, "hea", "تیرآهن هاش HEA (تومان/کیلو)")
        if b:
            blocks.append(b)
        b = build_ha(fetched["beam"], "HEB", prev_map, today, "heb", "تیرآهن هاش HEB (تومان/کیلو)")
        if b:
            blocks.append(b)
    else:
        for bid in ("ipe_kg", "ipe_branch", "hea", "heb"):
            if bid in prev_blocks:
                blocks.append(prev_blocks[bid])

    if "honeycomb" in fetched:
        b = build_honeycomb(fetched["honeycomb"], prev_map, today)
        if b:
            blocks.append(b)
    elif "honeycomb" in prev_blocks:
        blocks.append(prev_blocks["honeycomb"])

    seed_by_id0 = {b["id"]: b for b in seed["blocks"]}
    if "inp" in seed_by_id0:
        blocks.append(seed_by_id0["inp"])
    elif "inp" in prev_blocks:
        blocks.append(prev_blocks["inp"])

    # ۳ ورق‌ها
    if "black" in fetched:
        b = build_sheet(fetched["black"], prev_map, today, "sheet_black",
                        "ورق سیاه (ST37/ST52) — تومان/کیلو",
                        r"ضخامت\s+([\d.]+)",
                        ["ضخامت (میل)", "کارخانه", "امروز", "دیروز"])
        if b:
            blocks.append(b)
    elif "sheet_black" in prev_blocks:
        blocks.append(prev_blocks["sheet_black"])

    if "galv" in fetched:
        b = build_sheet(fetched["galv"], prev_map, today, "sheet_galv",
                        "ورق گالوانیزه — تومان/کیلو",
                        r"(\d+\.\d+|\d+)\s*(?:میل)?",
                        ["ضخامت (میل)", "کارخانه / نوع", "امروز", "دیروز"])
        if b:
            blocks.append(b)
    elif "sheet_galv" in prev_blocks:
        blocks.append(prev_blocks["sheet_galv"])

    if "oil" in fetched:
        b = build_sheet(fetched["oil"], prev_map, today, "sheet_oil",
                        "ورق روغنی (ST12) — تومان/کیلو",
                        r"ضخامت\s+([\d.]+)",
                        ["ضخامت (میل)", "کارخانه", "امروز", "دیروز"])
        if b:
            blocks.append(b)
    elif "sheet_oil" in prev_blocks:
        blocks.append(prev_blocks["sheet_oil"])

    # لچکی (از ورق سیاه محاسبه)
    if "black" in fetched:
        b = build_latchki(fetched["black"], prev_map, today)
        if b:
            blocks.append(b)
        elif "latchki" in prev_blocks:
            blocks.append(prev_blocks["latchki"])

    # ۴ نبشی / ناودانی / پروفیل
    if "corner" in fetched:
        b = build_corner(fetched["corner"], prev_map, today)
        if b:
            blocks.append(b)
    elif "corner" in prev_blocks:
        blocks.append(prev_blocks["corner"])

    if "stud" in fetched:
        b = build_naodani(fetched["stud"], prev_map, today)
        if b:
            blocks.append(b)
    elif "naodani" in prev_blocks:
        blocks.append(prev_blocks["naodani"])

    if "profile" in fetched:
        b = build_profile(fetched["profile"], prev_map, today)
        if b:
            blocks.append(b)
    elif "profile" in prev_blocks:
        blocks.append(prev_blocks["profile"])

    # ۵ اقلام static از seed (اگر قبلاً بود از seed تازه‌تر است)
    seed_by_id = {b["id"]: b for b in seed["blocks"]}
    static_ids = ["sepori", "ghalamikh", "walpost", "tirche", "costs"]
    for sid in static_ids:
        if sid in seed_by_id:
            blocks.append(seed_by_id[sid])
        elif sid in prev_blocks:
            blocks.append(prev_blocks[sid])

    data = {
        "schema": 2,
        "generated_at": today,
        "generated_at_iso": gen_iso,
        "sources": sources_meta,
        "blocks": blocks,
    }

    import os
    os.makedirs("data", exist_ok=True)
    os.makedirs("web", exist_ok=True)
    with open("data/prices.json", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    with open("web/board.html", "w", encoding="utf-8") as f:
        f.write(render_html(data))

    ok = sum(1 for s in sources_meta if s["status"] == "ok")
    print(f"[done] {len(blocks)} blocks | sources ok {ok}/{len(sources_meta)} | {today}")
    # اگر هیچ منبعی نبود و داده‌ای هم نداشتیم، خطا بده
    if ok == 0 and not blocks:
        sys.exit(1)


if __name__ == "__main__":
    main()
