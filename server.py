import http.server
import json
import os
import re
import socketserver
import urllib.parse
from datetime import datetime

import requests
from bs4 import BeautifulSoup

try:
    import yfinance as yf
except ImportError:
    yf = None

PORT = int(os.environ.get("PORT", 5050))
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Accept-Language": "en-US,en;q=0.9",
}


def parse_num(text):
    if text is None:
        return None
    s = str(text).replace("−", "-").replace(",", "")
    m = re.search(r"-?\d+(?:\.\d+)?", s)
    if not m:
        return None
    try:
        return float(m.group(0))
    except ValueError:
        return None


def to_fy_quarter(label):
    m = re.search(r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s*['’]?\s*(\d{2,4})", label, re.I)
    if not m:
        return label
    mon = m.group(1)[:3].lower()
    yr = int(m.group(2))
    if yr < 100:
        yr += 2000
    fy = (yr % 100) if mon in ("jan", "feb", "mar") else ((yr + 1) % 100)
    if mon in ("apr", "may", "jun"):
        q = "Q1"
    elif mon in ("jul", "aug", "sep"):
        q = "Q2"
    elif mon in ("oct", "nov", "dec"):
        q = "Q3"
    else:
        q = "Q4"
    return f"{q} FY{fy:02d}"


def short_q(label):
    m = re.search(r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s*['’]?\s*(\d{2,4})", label, re.I)
    if not m:
        return label
    return f"{m.group(1)[:3].capitalize()}'{str(m.group(2))[-2:]}"


def pct_change(curr, prev):
    if prev is None or prev == 0 or curr is None:
        return None
    return ((curr - prev) / abs(prev)) * 100.0


def compute_pead_score(table, range_pct):
    rev_yoy = pct_change(table["revenue"]["curr"], table["revenue"]["prevY"]) or 0
    pat_yoy = pct_change(table["netProfit"]["curr"], table["netProfit"]["prevY"]) or 0
    pat_qoq = pct_change(table["netProfit"]["curr"], table["netProfit"]["prevQ"]) or 0
    ebitda_diff = (table["ebitdaPct"]["curr"] or 0) - (table["ebitdaPct"]["prevY"] or 0)
    clamp = lambda v, lo, hi: max(lo, min(hi, v))
    score = (
        clamp(50 + rev_yoy * 0.8, 0, 100) * 0.25
        + clamp(50 + pat_yoy * 0.6, 0, 100) * 0.30
        + clamp(50 + pat_qoq * 0.6, 0, 100) * 0.20
        + clamp(50 + ebitda_diff * 5.0, 0, 100) * 0.15
        + clamp(range_pct if range_pct is not None else 50, 0, 100) * 0.10
    )
    return round(score, 1)


def fetch_yahoo_3y(nse_code, bse_code):
    symbols = []
    if nse_code:
        symbols.append(f"{nse_code}.NS")
    if bse_code:
        symbols.append(f"{bse_code}.BO")
    for sym in symbols:
        if yf is not None:
            try:
                hist = yf.Ticker(sym).history(period="3y", interval="1d")
                if hist is not None and not hist.empty and len(hist) >= 5:
                    closes = hist["Close"].dropna()
                    dates = [d.strftime("%Y-%m-%d") for d in closes.index]
                    vals = [round(float(v), 2) for v in closes.values]
                    return sym, dates, vals
            except Exception:
                pass
        # Fallback to Yahoo v8 chart JSON
        try:
            url = f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(sym)}?range=3y&interval=1d"
            r = requests.get(url, headers=HEADERS, timeout=12)
            if r.status_code == 200:
                j = r.json()
                res = j.get("chart", {}).get("result", [])
                if res:
                    ts = res[0].get("timestamp", [])
                    qs = res[0].get("indicators", {}).get("quote", [{}])[0].get("close", [])
                    pairs = [(datetime.fromtimestamp(t).strftime("%Y-%m-%d"), round(float(v), 2)) for t, v in zip(ts, qs) if v is not None]
                    if len(pairs) >= 5:
                        return sym, [p[0] for p in pairs], [p[1] for p in pairs]
        except Exception:
            pass
    return None, [], []


def scrape_screener_company(company_url):
    full_url = company_url if company_url.startswith("http") else f"https://www.screener.in{company_url}"
    r = requests.get(full_url, headers=HEADERS, timeout=15)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")

    name_el = soup.find("h1")
    company_name = name_el.get_text(" ", strip=True).upper() if name_el else "UNKNOWN COMPANY"

    # Extract BSE / NSE codes from links
    nse_code, bse_code = None, None
    for a in soup.find_all("a", href=True):
        href = a["href"]
        txt = a.get_text(" ", strip=True)
        if "nseindia.com" in href or txt.startswith("NSE:"):
            m = re.search(r"NSE:\s*([A-Z0-9&-]+)", txt, re.I)
            if m:
                nse_code = m.group(1).upper()
        if "bseindia.com" in href or txt.startswith("BSE:"):
            m = re.search(r"BSE:\s*(\d{5,6})", txt, re.I)
            if m:
                bse_code = m.group(1)

    exchange_parts = []
    if nse_code:
        exchange_parts.append(f"NSE: {nse_code}")
    if bse_code:
        exchange_parts.append(f"BSE {bse_code}")
    exchange = " · ".join(exchange_parts) or "NSE / BSE"

    # Top ratios
    ratios = {}
    for li in soup.select("#top-ratios li"):
        k_el = li.select_one(".name")
        v_el = li.select_one(".value")
        if k_el and v_el:
            ratios[k_el.get_text(" ", strip=True).lower()] = v_el.get_text(" ", strip=True)

    mcap_cr = parse_num(ratios.get("market cap", "0")) or 0
    curr_price = parse_num(ratios.get("current price", "0")) or 0
    stock_pe = parse_num(ratios.get("stock p/e", ""))

    hl_str = ratios.get("high / low", "")
    hl_nums = re.findall(r"[\d,]+(?:\.\d+)?", hl_str)
    high52 = parse_num(hl_nums[0]) if len(hl_nums) >= 1 else None
    low52 = parse_num(hl_nums[1]) if len(hl_nums) >= 2 else None

    statement = "Consolidated" if "/consolidated/" in full_url else "Standalone"

    # Quarterly results table
    q_sec = soup.find("section", id="quarters")
    if not q_sec:
        raise ValueError("Quarterly results section not found on Screener.in page.")
    q_table = q_sec.find("table")
    headers = [th.get_text(" ", strip=True) for th in q_table.select("thead th")][1:]
    rows = {}
    for tr in q_table.select("tbody tr"):
        tds = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
        if len(tds) > 1:
            row_key = re.sub(r"\s*\+\s*$", "", tds[0]).strip().lower()
            rows[row_key] = [parse_num(x) for x in tds[1:]]

    sales = rows.get("sales") or rows.get("revenue")
    opm = rows.get("opm %") or rows.get("financing margin %")
    op_prof = rows.get("operating profit") or rows.get("financing profit")
    pbt = rows.get("profit before tax")
    pat = rows.get("net profit")
    eps = rows.get("eps in rs")

    if not sales or not pat:
        raise ValueError("Could not parse Sales / Net Profit rows from Screener.in.")

    n = min(len(headers), len(sales), len(pat))
    last_i = n - 1
    prev_q = max(0, last_i - 1)
    prev_y = last_i - 4 if last_i >= 4 else 0

    def g(arr, i):
        return arr[i] if (arr and i < len(arr) and arr[i] is not None) else 0.0

    def g_opm(i):
        if opm and i < len(opm) and opm[i] is not None:
            return opm[i]
        s_val = g(sales, i)
        o_val = g(op_prof, i)
        return round((o_val / s_val) * 100, 1) if s_val else 0.0

    table = {
        "revenue": {"curr": g(sales, last_i), "prevQ": g(sales, prev_q), "prevY": g(sales, prev_y)},
        "ebitdaPct": {"curr": g_opm(last_i), "prevQ": g_opm(prev_q), "prevY": g_opm(prev_y)},
        "pbt": {"curr": g(pbt, last_i), "prevQ": g(pbt, prev_q), "prevY": g(pbt, prev_y)},
        "netProfit": {"curr": g(pat, last_i), "prevQ": g(pat, prev_q), "prevY": g(pat, prev_y)},
        "eps": {"curr": g(eps, last_i), "prevQ": g(eps, prev_q), "prevY": g(eps, prev_y)},
    }

    start_bar = max(0, n - 5)
    bar_labels = [short_q(h) for h in headers[start_bar:n]]
    bars = {
        "labels": bar_labels,
        "revenue": [g(sales, i) for i in range(start_bar, n)],
        "pat": [g(pat, i) for i in range(start_bar, n)],
        "eps": [g(eps, i) for i in range(start_bar, n)],
    }

    # Fetch 3Y price history from Yahoo Finance
    yf_sym, dates, vals = fetch_yahoo_3y(nse_code, bse_code)
    returns = []
    if vals:
        curr_price = vals[-1]
        low3y, high3y = min(vals), max(vals)
        range_pct = round(((curr_price - low3y) / (high3y - low3y)) * 100) if high3y > low3y else 50
        r1d = pct_change(vals[-1], vals[-2]) if len(vals) >= 2 else None
        r1y = pct_change(vals[-1], vals[max(0, len(vals) - 252)]) if len(vals) >= 200 else None
        r3y = pct_change(vals[-1], vals[0]) if len(vals) >= 20 else None
        for lbl, rv in [("1D", r1d), ("1Y", r1y), ("3Y", r3y)]:
            if rv is not None:
                returns.append({"label": lbl, "value": f"{'+' if rv >= 0 else ''}{rv:.1f}%", "positive": rv >= 0})
        # Downsample cleanly to ~120 points for smooth chart
        step = max(1, len(vals) // 360)
        sampled_labels = [dates[i][:4] if (i == 0 or dates[i][:4] != dates[max(0, i - step)][:4]) else "" for i in range(0, len(vals), step)]
        sampled_vals = [vals[i] for i in range(0, len(vals), step)]
        if sampled_vals[-1] != vals[-1]:
            sampled_labels.append("")
            sampled_vals.append(vals[-1])
        price_obj = {
            "title": "PRICE — 3 YEARS",
            "current": curr_price,
            "returns": returns,
            "rangeText": f"3Y range {low3y:,.0f} - {high3y:,.0f} · now {range_pct}% of range",
            "minY": round(low3y * 0.95, 2),
            "maxY": round(high3y * 1.05, 2),
            "labels": sampled_labels,
            "values": sampled_vals,
        }
    else:
        lo = low52 or (curr_price * 0.85 if curr_price else 0)
        hi = high52 or (curr_price * 1.15 if curr_price else 100)
        range_pct = round(((curr_price - lo) / (hi - lo)) * 100) if hi > lo and curr_price else 50
        price_obj = {
            "title": "PRICE — 52W SNAPSHOT",
            "current": curr_price,
            "returns": [],
            "rangeText": f"52W range {lo:,.0f} - {hi:,.0f} · now {range_pct}% of range",
            "minY": round(lo * 0.95, 2),
            "maxY": round(hi * 1.05, 2),
            "labels": ["52W Low", "Mid", "52W High", "Current"],
            "values": [lo, round((lo + hi) / 2, 2), hi, curr_price],
        }

    # Exact FinanciallyFree PEAD Forward PE formula: MCap / (Latest Q Net Profit * 4)
    # Fallback to Price / (Latest Q EPS * 4), then Stock TTM P/E
    if mcap_cr > 0 and table["netProfit"]["curr"] > 0:
        fwd_pe = round(mcap_cr / (table["netProfit"]["curr"] * 4.0), 1)
        pe_label = "FWD PE"
    elif curr_price > 0 and table["eps"]["curr"] > 0:
        fwd_pe = round(curr_price / (table["eps"]["curr"] * 4.0), 1)
        pe_label = "FWD PE"
    else:
        fwd_pe = stock_pe or 0
        pe_label = "TTM PE"
    cap_type = "Large Cap" if mcap_cr >= 20000 else ("Mid Cap" if mcap_cr >= 5000 else "Small Cap")

    return {
        "id": nse_code or bse_code or re.sub(r"[^A-Z0-9]", "", company_name)[:12],
        "ticker": nse_code or bse_code or company_name[:10],
        "bseCode": bse_code or "",
        "name": company_name,
        "exchange": exchange,
        "quarter": to_fy_quarter(headers[last_i]),
        "prevQLabel": to_fy_quarter(headers[prev_q]),
        "prevYLabel": to_fy_quarter(headers[prev_y]),
        "statement": statement,
        "mcapCr": mcap_cr,
        "capType": cap_type,
        "peadScore": compute_pead_score(table, range_pct),
        "peLabel": pe_label,
        "fwdPe": fwd_pe,
        "sourceNote": f"Live: Screener.in + Yahoo Finance ({yf_sym or '52W'})",
        "table": table,
        "bars": bars,
        "price": price_obj,
    }



def fetch_bse_forthcoming():
    """Fetches live upcoming quarterly results from bseindia.com/corporates/forth_results API."""
    sess = requests.Session()
    bse_headers = {
        "User-Agent": HEADERS["User-Agent"],
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "en-US,en;q=0.9",
        "Referer": "https://www.bseindia.com/corporates/forth_results",
        "Origin": "https://www.bseindia.com",
    }
    try:
        # Warm up session cookies
        sess.get("https://www.bseindia.com/corporates/forth_results", headers=bse_headers, timeout=10)
    except Exception:
        pass
    api_url = "https://api.bseindia.com/BseIndiaAPI/api/Corpforthresults/w"
    r = sess.get(api_url, headers=bse_headers, timeout=15)
    r.raise_for_status()
    raw = r.json()
    rows = raw if isinstance(raw, list) else (raw.get("Table") or raw.get("data") or [])
    out = []
    for item in rows:
        code = str(item.get("scrip_Code") or item.get("SCRIP_CD") or item.get("scripcode") or "").strip()
        name = str(item.get("Long_Name") or item.get("short_name") or item.get("SLONGNAME") or "").strip()
        date_str = str(item.get("meeting_date") or item.get("MEETING_DATE") or item.get("result_date") or "").strip()
        if code or name:
            out.append({
                "code": code,
                "name": name,
                "short_name": str(item.get("short_name") or "").strip(),
                "date": date_str,
            })
    return out


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=BASE_DIR, **kwargs)

    def send_json(self, obj, status=200):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(parsed.query)

        if parsed.path == "/health":
            return self.send_json({"status": "ok"})

        if parsed.path == "/api/search":
            q = qs.get("q", [""])[0].strip()
            if not q:
                return self.send_json([])
            try:
                r = requests.get(
                    f"https://www.screener.in/api/company/search/?q={urllib.parse.quote(q)}",
                    headers=HEADERS,
                    timeout=10,
                )
                r.raise_for_status()
                items = [x for x in r.json() if x.get("url")]
                return self.send_json(items[:10])
            except Exception as exc:
                return self.send_json({"error": str(exc)}, status=500)

        if parsed.path == "/api/bse/forthcoming":
            try:
                rows = fetch_bse_forthcoming()
                return self.send_json({"count": len(rows), "rows": rows})
            except Exception as exc:
                return self.send_json({"error": f"BSE API error: {exc}"}, status=500)

        if parsed.path == "/api/company":
            url = qs.get("url", [""])[0].strip()
            if not url:
                return self.send_json({"error": "Missing url parameter"}, status=400)
            try:
                data = scrape_screener_company(url)
                return self.send_json(data)
            except Exception as exc:
                return self.send_json({"error": str(exc)}, status=500)

        return super().do_GET()


class ThreadingHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def get_lan_ip():
    import socket
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


if __name__ == "__main__":
    lan_ip = get_lan_ip()
    print("=" * 60)
    print(f"PEAD Result Monitor (Android PWA + Live Server)")
    print(f"  PC Browser    : http://127.0.0.1:{PORT}")
    print(f"  Android Wi-Fi : http://{lan_ip}:{PORT}")
    print("=" * 60)
    with ThreadingHTTPServer(("0.0.0.0", PORT), Handler) as httpd:
        httpd.serve_forever()
