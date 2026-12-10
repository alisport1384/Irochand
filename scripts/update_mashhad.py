#!/usr/bin/env python3
"""
update_mashhad.py — تابلوی قیمت مشهد (فقط فروشنده‌های شهر مشهد)
====================================================================
منابع (همه مستقر در مشهد):
  1. novinpars.com   — بازرگانی نوین پارس (خین عرب / انبار مشهد): میلگرد، سیم مفتول، میلگرد بستر
  2. radmanahan.ir   — رادمان آهن (انبار مشهد): میلگرد، تیرآهن، نبشی، ناودانی، ورق/وال‌پست
  3. mashhadfoolad.com — مشهد فولاد توس: قوطی/پروفیل، ورق سیاه
  + بلوک‌های ثابت: هزینه‌ها (کپی از seed.json)، اطلاعات بازار مشهد، اقلام استعلامی

خروجی: web/board-mashhad.html + data/prices_mashhad.json
دریافت: مستقیم ← پروکسی allorigins ← در صورت شکست کامل: داده قبلی حفظ می‌شود.

تست محلی: MASHHAD_PROBE_DIR=<پوشه> فایل‌های محلی را جایگزین دریافت می‌کند؛
          MASHHAD_SKIP_DIRECT=1 تلاش مستقیم را رد می‌کند.
"""
import copy
import json
import os
import re
import sys
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from update_prices import (  # noqa: E402
    FA_DIGITS, J_MONTHS, TZ_IR, fetch, fm, jalali_str, make_row, norm,
    render_html, yesterday_for,
)
from datetime import datetime  # noqa: E402

RADMAN = {
    "rad_milgerd": "https://radmanahan.ir/product-category/milgerd/",
    "rad_tirahan": "https://radmanahan.ir/product-category/tirahan/",
    "rad_nabshi": "https://radmanahan.ir/product-category/nabshi/",
    "rad_navdani": "https://radmanahan.ir/product-category/navdani/",
    "rad_varagh": "https://radmanahan.ir/product-category/varagh/",
}
NOVINPARS = {
    "np_rebar": "https://novinpars.com/product-category/mashhad-rebar/",
    "np_wire": "https://novinpars.com/product-category/wire/",
    "np_bed": "https://novinpars.com/product-category/bed-rebar/",
}
MF = {
    "mf_profile": "https://mashhadfoolad.com/%d9%82%d9%88%d8%b7%db%8c-%d9%88-%d9%be%d8%b1%d9%88%d9%81%db%8c%d9%84-%d8%b3%db%8c%d8%a7%d9%87/",
    "mf_sheet": "https://mashhadfoolad.com/%d9%82%db%8c%d9%85%d8%aa-%d9%88%d8%b1%d9%82-%d8%a2%d9%87%d9%86-%d8%b3%db%8c%d8%a7%d9%87/",
}
PROBE_MAP = {u: f"{k}.html" for k, u in {**RADMAN, **NOVINPARS, **MF}.items()}

KG_LO, KG_HI = 50_000, 2_000_000          # تومان/کیلو — بازه معقول مقاطع
BR_LO, BR_HI = 5_000_000, 500_000_000     # تومان/شاخه — بازه معقول تیرآهن

PROBE_DIR = os.environ.get("MASHHAD_PROBE_DIR", "")
SKIP_DIRECT = os.environ.get("MASHHAD_SKIP_DIRECT") == "1"


# ---------------- دریافت با زنجیره جایگزین ----------------
def fetch_mh(url: str):
    """-> (html, via) ؛ مستقیم، سپس پروکسی allorigins (با تلاش مجدد)"""
    fn = PROBE_MAP.get(url)
    if PROBE_DIR and fn:
        p = os.path.join(PROBE_DIR, fn)
        if os.path.exists(p) and os.path.getsize(p) > 10_000:
            with open(p, encoding="utf-8") as f:
                return f.read(), "probe"
    if not SKIP_DIRECT:
        try:
            return fetch(url), "direct"
        except Exception:  # noqa: BLE001
            pass
    if os.environ.get("MASHHAD_NO_PROXY") == "1":
        raise RuntimeError("direct/proxy skipped (local init)")
    prox = "https://api.allorigins.win/raw?url=" + urllib.parse.quote(url, safe="")
    last = None
    for _ in range(3):
        try:
            return fetch(prox), "proxy"
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(5)
    raise RuntimeError(str(last))


def td_text(s: str) -> str:
    s = re.sub(r"<[^>]+>", " ", s)
    return norm(s.replace("\xa0", " "))


def fa(s: str) -> str:
    return s.translate(FA_DIGITS)


def num_of(text: str):
    """«132,000 تومان» یا «۱,۲۵۰,۹۱۰» یا «118,450» -> int (خام، بدون تبدیل واحد)"""
    if not text or "استعلام" in text:
        return None
    m = re.search(r"(\d{1,3}(?:,\d{3})+|\d{4,})", fa(text))
    if not m:
        return None
    try:
        return int(m.group(1).replace(",", ""))
    except ValueError:
        return None


def jdate_from_iso(s: str):
    """«1405-09-11» -> «۱۱ آذر ۱۴۰۵»"""
    m = re.match(r"(\d{4})-(\d{1,2})-(\d{1,2})", s or "")
    if not m:
        return None
    jy, jm, jd = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if not 1 <= jm <= 12:
        return None
    return f"{jd} {J_MONTHS[jm - 1]} {jy}"


# ---------------- پارس رادمان (steel-table) ----------------
def parse_radman(html: str):
    """-> (rows, sec_date) ; rows: [{'name','size','price','unit'}]"""
    dm = re.search(r"بروزرسانی\s*(\d{1,2}:\d{2})\s*(\d{4})/(\d{1,2})/(\d{1,2})", fa(html))
    sec_date = None
    if dm:
        sec_date = f"{int(dm.group(4))} {J_MONTHS[int(dm.group(3)) - 1]} {dm.group(2)}"
    out = []
    for t in re.findall(r"<table[^>]*>.*?</table>", html, re.S):
        ths = [td_text(x) for x in re.findall(r"<th[^>]*>(.*?)</th>", t, re.S)]
        if "عنوان" not in ths:
            continue
        try:
            i_title = ths.index("عنوان")
        except ValueError:
            continue
        i_main = next((i for i, h in enumerate(ths) if h.startswith("قیمت")), None)
        if i_main is None:
            continue
        i_last = next((i for i, h in enumerate(ths) if h.startswith("آخرین قیمت")), None)
        i_size = next((i for i, h in enumerate(ths) if h == "سایز"), None)
        unit = "branch" if "شاخه" in ths[i_main] else "kg"
        lo, hi = (BR_LO, BR_HI) if unit == "branch" else (KG_LO, KG_HI)
        for r in re.findall(r"<tr[^>]*>.*?</tr>", t, re.S):
            if "<th" in r:
                continue
            td = [td_text(x) for x in re.findall(r"<td[^>]*>(.*?)</td>", r, re.S)]
            if len(td) <= i_title:
                continue
            name = td[i_title]
            if not name or name == "—":
                continue
            price = None
            for idx in (i_main, i_last):
                if idx is not None and idx < len(td):
                    n = num_of(td[idx])
                    if n is not None and lo <= n <= hi:
                        price = n
                        break
            out.append({
                "name": name,
                "size": td[i_size] if i_size is not None and i_size < len(td) else "",
                "price": price,
                "unit": unit,
            })
    return out, sec_date


# ---------------- پارس نوین پارس (factory-table، واحد ریال) ----------------
def parse_novinpars(html: str):
    """-> rows: [{'name','price','nov','date'}] ; price تومان (ریال÷10)"""
    out = []
    for t in re.findall(r"<table[^>]*>.*?</table>", html, re.S):
        ths = [td_text(x) for x in re.findall(r"<th[^>]*>(.*?)</th>", t, re.S)]
        if not ths:
            continue
        i_price = next((i for i, h in enumerate(ths) if "قیمت" in h and "نمودار" not in h), None)
        if i_price is None:
            continue
        i_name = next((i for i, h in enumerate(ths) if "نام محصول" in h or h == "محصول"), 0)
        i_date = next((i for i, h in enumerate(ths) if "تاریخ" in h or "بروزرسانی" in h), None)
        i_nov = next((i for i, h in enumerate(ths) if "نوسان" in h or "تغییرات" in h), None)
        i_loc = next((i for i, h in enumerate(ths) if "محل بارگیری" in h), None)
        for r in re.findall(r"<tr[^>]*>.*?</tr>", t, re.S):
            if "<th" in r:
                continue
            td = [td_text(x) for x in re.findall(r"<td[^>]*>(.*?)</td>", r, re.S)]
            if len(td) <= max(i_price, i_name):
                continue
            name = td[i_name]
            if not name:
                continue
            if i_loc is not None and i_loc < len(td) and "مشهد" not in td[i_loc]:
                continue
            raw = td[i_price]
            n = None
            if "استعلام" not in raw:
                digits = fa(raw)
                digits = digits.replace("\u066c", "").replace(",", "")
                if re.fullmatch(r"\d{5,}", digits.strip()):
                    v = int(digits.strip()) // 10  # ریال -> تومان
                    if KG_LO <= v <= KG_HI:
                        n = v
            date = None
            if i_date is not None and i_date < len(td):
                m = re.match(r"(\d{4}-\d{1,2}-\d{1,2})", fa(td[i_date]))
                if m:
                    date = jdate_from_iso(m.group(1))
            nov = td[i_nov] if i_nov is not None and i_nov < len(td) else ""
            out.append({"name": name, "price": n, "nov": nov, "date": date})
    return out


# ---------------- پارس مشهد فولاد توس (قیمت تومان بدون پسوند) ----------------
def parse_mf(html: str):
    """-> (rows, date_str) ; rows: [{'name','size','price'}]"""
    # live markup: «آخرین تغییرات </span><span class="date"> ۱۳:۴۸ - ۱۴۰۵/۹/۱۹»
    dm = re.search(r"آخرین تغییرات.*?(\d{1,2}:\d{2})\s*-\s*(\d{4})/(\d{1,2})/(\d{1,2})",
                   fa(html), re.S)
    date = None
    if dm:
        date = f"{int(dm.group(4))} {J_MONTHS[int(dm.group(3)) - 1]} {dm.group(2)}"
    out = []
    for t in re.findall(r"<table[^>]*>.*?</table>", html, re.S):
        ths = [td_text(x) for x in re.findall(r"<th[^>]*>(.*?)</th>", t, re.S)]
        if not ths:
            continue
        i_price = next((i for i, h in enumerate(ths) if h.startswith("قیمت")), None)
        if i_price is None:
            continue
        i_name = next((i for i, h in enumerate(ths) if h in ("مشخصات", "نام محصول", "محصول")), 0)
        i_size = next((i for i, h in enumerate(ths) if h in ("سایز", "ضخامت")), None)
        for r in re.findall(r"<tr[^>]*>.*?</tr>", t, re.S):
            if "<th" in r:
                continue
            td = [td_text(x) for x in re.findall(r"<td[^>]*>(.*?)</td>", r, re.S)]
            if len(td) <= max(i_price, i_name):
                continue
            name = td[i_name]
            if not name or name in ("مشاهده", "—"):
                # «مشخصات» holds a «مشاهده» link; the real title sits in the next cell
                if i_name + 1 < len(td) and td[i_name + 1] not in ("مشاهده", "—", ""):
                    name = td[i_name + 1]
                else:
                    continue
            n = num_of(td[i_price])
            if n is not None and not (KG_LO <= n <= KG_HI):
                n = None
            size = td[i_size] if i_size is not None and i_size < len(td) else ""
            if size == name and i_size is not None and i_size + 1 < len(td):
                # header labels are swapped vs content: thickness/factory sits next cell
                nxt = td[i_size + 1]
                if nxt not in ("مشاهده", "—", ""):
                    size = nxt
            out.append({"name": name, "size": size, "price": n})
    return out, date


# ---------------- ساخت بلوک‌ها ----------------
def rows_from_prev(prev_map, bid):
    return {(rid): r for (b, rid), r in prev_map.items() if b == bid}


def build():
    now = datetime.now(TZ_IR)
    today = jalali_str(now.date())
    gen_i = now.isoformat(timespec="minutes")

    prev = {}
    prev_path = "data/prices_mashhad.json"
    if os.path.exists(prev_path):
        try:
            with open(prev_path, encoding="utf-8") as f:
                prev = json.load(f)
        except Exception:  # noqa: BLE001
            prev = {}
    prev_map = {}
    for b in prev.get("blocks", []):
        for r in b.get("rows", []):
            prev_map[(b["id"], r.get("id"))] = r

    sources, blocks, cache = [], [], {}

    def grab(key, url):
        if key in cache:
            return cache[key]
        try:
            html, via = fetch_mh(url)
            cache[key] = (html, via, None)
        except Exception as e:  # noqa: BLE001
            cache[key] = (None, None, str(e))
        return cache[key]

    def add_source(key, ok, n=None, err=None):
        s = {"key": key, "status": "ok" if ok else "err"}
        if n is not None:
            s["rows"] = n
        if err:
            s["error"] = err[:120]
        sources.append(s)

    used_ids = {}

    def rid_for(bid, name):
        used = used_ids.setdefault(bid, set())
        base = re.sub(r"\s+", ".", norm(name))[:60] or "row"
        rid, i = base, 2
        while rid in used:
            rid = f"{base}#{i}"
            i += 1
        used.add(rid)
        return rid

    def ycell(bid, rid, t):
        y = yesterday_for(prev_map, bid, rid, today, t)
        return fm(y) if isinstance(y, (int, float)) else (y or "—")

    def push(bid, title, cols, rows, footer):
        if rows:
            blocks.append({"id": bid, "title": title, "cols": cols,
                           "rows": rows, "footer": footer})

    # ---- ۱) نوین پارس: میلگرد ----
    html, via, err = grab("np_rebar", NOVINPARS["np_rebar"])
    if html:
        np_rows = parse_novinpars(html)
        rows = []
        for it in np_rows:
            rid = rid_for("m_rebar_np", it["name"])
            t = fm(it["price"]) if it["price"] else "استعلام"
            rows.append(make_row(
                rid,
                [it["name"], t, ycell("m_rebar_np", rid, t), it["nov"] or "—", it["date"] or "—"],
                t, None, it["date"] or "—"))
        push("m_rebar_np", "میلگرد — نوین پارس (انبار مشهد)",
             ["نام محصول", "امروز (تومان/کیلو)", "دیروز", "نوسان", "تاریخ"],
             rows,
             f"منبع: novinpars.com (نوین پارس، مشهد — خین عرب) — دریافت: {today} — قیمت‌ها به ریال اعلام و به تومان تبدیل شده؛ محل بارگیری: انبار مشهد.")
        add_source("np_rebar", True, len(rows))
    else:
        add_source("np_rebar", False, err=err)

    # ---- ۲) رادمان: میلگرد / تیرآهن / نبشی / ناودانی ----
    rad_specs = [
        ("rad_milgerd", "m_rebar_rad", "میلگرد — رادمان آهن (انبار مشهد، با ۱۰٪ ارزش افزوده)",
         ["نام محصول", "سایز", "امروز (تومان/کیلو)", "دیروز", "تاریخ بروزرسانی"]),
        ("rad_tirahan", "m_beam", "تیرآهن — رادمان آهن (قیمت هر شاخه، با ۱۰٪ ارزش افزوده)",
         ["نام محصول", "سایز", "امروز (تومان/شاخه)", "دیروز", "تاریخ بروزرسانی"]),
        ("rad_nabshi", "m_corner", "نبشی — رادمان آهن (تومان/کیلو، با ۱۰٪ ارزش افزوده)",
         ["نام محصول", "سایز", "امروز (تومان/کیلو)", "دیروز", "تاریخ بروزرسانی"]),
        ("rad_navdani", "m_stud", "ناودانی — رادمان آهن (تومان/کیلو، با ۱۰٪ ارزش افزوده)",
         ["نام محصول", "سایز", "امروز (تومان/کیلو)", "دیروز", "تاریخ بروزرسانی"]),
    ]
    rad_varagh_rows = []
    for key, bid, title, cols in rad_specs:
        html, via, err = grab(key, RADMAN[key])
        if not html:
            add_source(key, False, err=err)
            continue
        parsed, sec_date = parse_radman(html)
        rows = []
        for it in parsed:
            if bid == "m_rebar_rad" and "وال پست" in it["name"]:
                rad_varagh_rows.append(it)
                continue
            rid = rid_for(bid, it["name"])
            t = fm(it["price"]) if it["price"] else "استعلام"
            rows.append(make_row(
                rid,
                [it["name"], it["size"] or "—", t, ycell(bid, rid, t), sec_date or "—"],
                t, None, sec_date or "—"))
        push(bid, title, cols, rows,
             f"منبع: radmanahan.ir (رادمان آهن، مشهد) — بروزرسانی: {sec_date or '—'} — دریافت: {today} — قیمت‌ها با ۱۰٪ ارزش افزوده و تحویل انبار مشهد.")
        add_source(key, True, len(rows))

    # ---- ۳) رادمان: ورق + وال‌پست ----
    html, via, err = grab("rad_varagh", RADMAN["rad_varagh"])
    if html:
        parsed, sec_date = parse_radman(html)
        sheet_rows, wal_rows = [], []
        for it in parsed:
            bid = "m_walpost" if "وال پست" in it["name"] or "وال‌پست" in it["name"] else "m_sheet_rad"
            rid = rid_for(bid, it["name"])
            t = fm(it["price"]) if it["price"] else "استعلام"
            row = make_row(
                rid,
                [it["name"], it["size"] or "—", t, ycell(bid, rid, t), sec_date or "—"],
                t, None, sec_date or "—")
            (wal_rows if bid == "m_walpost" else sheet_rows).append(row)
        push("m_sheet_rad", "ورق — رادمان آهن (تومان/کیلو، با ۱۰٪ ارزش افزوده)",
             ["نام محصول", "سایز", "امروز (تومان/کیلو)", "دیروز", "تاریخ بروزرسانی"],
             sheet_rows,
             f"منبع: radmanahan.ir — بروزرسانی: {sec_date or '—'} — دریافت: {today} — اقلام بدون قیمت: استعلام لحظه‌ای.")
        push("m_walpost", "وال‌پست — رادمان آهن (تومان/کیلو)",
             ["نام محصول", "سایز", "امروز (تومان/کیلو)", "دیروز", "تاریخ بروزرسانی"],
             wal_rows,
             f"منبع: radmanahan.ir — بروزرسانی: {sec_date or '—'} — دریافت: {today}")
        add_source("rad_varagh", True, len(sheet_rows) + len(wal_rows))
    else:
        add_source("rad_varagh", False, err=err)

    # ---- ۴) نوین پارس: سیم مفتول + میلگرد بستر ----
    wire_rows = []
    for key, bid in (("np_wire", "m_wire"), ("np_bed", "m_wire")):
        html, via, err = grab(key, NOVINPARS[key])
        if not html:
            add_source(key, False, err=err)
            continue
        for it in parse_novinpars(html):
            rid = rid_for(bid, it["name"])
            t = fm(it["price"]) if it["price"] else "استعلام"
            wire_rows.append(make_row(
                rid,
                [it["name"], t, ycell(bid, rid, t), it["nov"] or "—", it["date"] or "—"],
                t, None, it["date"] or "—"))
        add_source(key, True, None)
    push("m_wire", "سیم مفتول و میلگرد بستر — نوین پارس (انبار مشهد)",
         ["نام محصول", "امروز (تومان/کیلو)", "دیروز", "نوسان", "تاریخ"],
         wire_rows,
         f"منبع: novinpars.com — دریافت: {today} — قیمت‌ها به ریال اعلام و به تومان تبدیل شده.")

    # ---- ۵) مشهد فولاد توس: پروفیل/قوطی + ورق ----
    for key, bid, title in (
        ("mf_profile", "m_profile", "قوطی و پروفیل — مشهد فولاد توس (تومان/کیلو، با ۱۰٪ مالیات)"),
        ("mf_sheet", "m_sheet_mf", "ورق سیاه — مشهد فولاد توس (تومان/کیلو، با ۱۰٪ مالیات)"),
    ):
        html, via, err = grab(key, MF[key])
        if not html:
            add_source(key, False, err=err)
            continue
        parsed, date = parse_mf(html)
        rows = []
        for it in parsed:
            rid = rid_for(bid, it["name"])
            t = fm(it["price"]) if it["price"] else "استعلام"
            rows.append(make_row(
                rid,
                [it["name"], it["size"] or "—", t, ycell(bid, rid, t), date or "—"],
                t, None, date or "—"))
        push(bid, title,
             ["نام محصول", "سایز/ضخامت", "امروز (تومان/کیلو)", "دیروز", "تاریخ"],
             rows,
             f"منبع: mashhadfoolad.com (مشهد فولاد توس) — آخرین تغییرات: {date or '—'} — دریافت: {today}.")
        add_source(key, True, len(rows))

    # ---- ۵/۲) fail-soft: منبع ناموفق ← بلوک قبلی حفظ می‌شود (مثل update_prices) ----
    prev_blocks_map = {b["id"]: b for b in prev.get("blocks", [])}
    required = {
        "m_rebar_np": ("np_rebar",), "m_rebar_rad": ("rad_milgerd",),
        "m_beam": ("rad_tirahan",), "m_corner": ("rad_nabshi",),
        "m_stud": ("rad_navdani",), "m_sheet_rad": ("rad_varagh",),
        "m_walpost": ("rad_varagh",), "m_wire": ("np_wire", "np_bed"),
        "m_profile": ("mf_profile",), "m_sheet_mf": ("mf_sheet",),
    }
    failed = {s["key"] for s in sources if s["status"] != "ok"}

    def _stale_note(b):
        b["footer"] = ((b.get("footer") or "") +
                       " — آخرین دادهٔ موفق (منبع این بلوک موقتاً در دسترس نبود).")
        return b

    # بلوک ناقص (یکی از منابعش شکسته، مثل m_wire با np_bed خراب) ← نسخه کامل قبلی
    for i, b in enumerate(blocks):
        req = required.get(b["id"])
        if req and any(k in failed for k in req) and b["id"] in prev_blocks_map:
            blocks[i] = _stale_note(copy.deepcopy(prev_blocks_map[b["id"]]))
    # بلوک غایب ← از نسخه قبلی برگردد
    have = {b["id"] for b in blocks}
    for bid, req in required.items():
        if bid not in have and bid in prev_blocks_map and any(k in failed for k in req):
            blocks.append(_stale_note(copy.deepcopy(prev_blocks_map[bid])))
    # هیچ منبع قیمتی موفق نشد و نسخه قبلی هم نیست ← خطا تا داده خراب کامیت نشود
    if not any(b["id"] in required for b in blocks):
        raise RuntimeError("no price source succeeded and no previous board — refusing to write")

    # ---- ۶) بلوک ثابت: هزینه‌ها (کپی از seed) ----
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "seed.json"),
                  encoding="utf-8") as f:
            seed = json.load(f)
        costs = next((b for b in seed["blocks"] if b["id"] == "costs"), None)
        if costs:
            blocks.append(copy.deepcopy(costs))
    except Exception:  # noqa: BLE001
        pass

    # ---- ۷) بلوک ثابت: اطلاعات بازار مشهد ----
    market_rows = [
        make_row("mk.khin", ["بازار آهن خین عرب (طرحچی)", "بورس تخصصی آهن‌آلات شرق کشور — بین خیابان‌های یاس ۲ و ۴، نبش طرحچی ۶، شمال شرق مشهد"], "—", None, "—"),
        make_row("mk.hours", ["ساعت کاری بازار", "شنبه تا چهارشنبه ۰۷:۳۰ تا ۱۷:۳۰ — پنجشنبه ۰۷:۳۰ تا ۱۴:۰۰"], "—", None, "—"),
        make_row("mk.np", ["نوین پارس", "مشهد، محدوده خین عرب — ۰۵۱۹۱۰۰۲۰۰۲ — novinpars.com"], "—", None, "—"),
        make_row("mk.rad", ["رادمان آهن", "مشهد، بین توس ۳ و ۵ — ۰۵۱۳۷۶۵۱۴۷۸ — radmanahan.ir — انبار: طرحچی ۲۸"], "—", None, "—"),
        make_row("mk.mf", ["مشهد فولاد توس", "فروش پروفیل/قوطی/ورق — mashhadfoolad.com"], "—", None, "—"),
    ]
    blocks.append({
        "id": "m_market", "title": "بازار آهن مشهد — فروشنده‌ها و منابع",
        "cols": ["مورد", "جزئیات"], "rows": market_rows,
        "footer": "تمام قیمت‌های این تابلو فقط از فروشندگان/انبارهای شهر مشهد خوانده می‌شود — هیچ نرخ تهران یا ملی در این تب نیست.",
    })

    # ---- ۸) بلوک ثابت: اقلام بدون منبع روزانه مشهد ----
    pend = ["سپری ساختمانی", "لچکی (گاست‌پلیت)", "گلمیخ جوشی", "تیرچه فلزی",
            "تیرآهن INP نرمال", "میلگرد بستر (سایر فروشندگان)"]
    pend_rows = [make_row(f"pd.{i}", [name, "استعلام در مشهد"], "استعلام", None, "—")
                 for i, name in enumerate(pend)]
    blocks.append({
        "id": "m_pending", "title": "اقلام بدون منبع روزانه در مشهد (استعلام)",
        "cols": ["نام محصول", "وضعیت"], "rows": pend_rows,
        "footer": "برای این اقلام جدول روزانه قابل اتکا در منابع آنلاین مشهد پیدا نشد — از فروشندگان بالا استعلام بگیرید.",
    })

    data = {
        "generated_at": today,
        "generated_at_iso": gen_i,
        "title": "تابلوی قیمت آهن مشهد — فقط فروشنده‌های مشهد",
        "subtitle": "Irochand (آهن‌چند) — تب مشهد · novinpars + radmanahan + mashhadfoolad · دریافت خودکار هر ۳ ساعت",
        "html_title": "تابلوی قیمت آهن مشهد — نسخه آنلاین",
        "footer_extra": ("این تب نسخه اختصاصی مشهد است: قیمت‌ها فقط از فروشنده‌ها و انبارهای شهر مشهد "
                         "(نوین پارس، رادمان آهن، مشهد فولاد توس) خوانده می‌شود. برای مالیات x درصد، "
                         "درصد را بالای اپ عوض کنید — زیر هر نرخ قیمت «با مالیات» نوشته می‌شود."),
        "sources": sources,
        "blocks": blocks,
    }

    os.makedirs("web", exist_ok=True)
    os.makedirs("data", exist_ok=True)
    with open(prev_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    with open("web/board-mashhad.html", "w", encoding="utf-8") as f:
        f.write(render_html(data))

    ok = sum(1 for s in sources if s["status"] == "ok")
    n_rows = sum(len(b["rows"]) for b in blocks)
    print(f"[done] mashhad: {len(blocks)} blocks, {n_rows} rows | sources ok {ok}/{len(sources)} | {today}")
    for s in sources:
        mark = "ok " if s["status"] == "ok" else "ERR"
        print(f"  [{mark}] {s['key']}" + (f" ({s.get('error')})" if s.get("error") else ""))


if __name__ == "__main__":
    build()
