"""
Pre-Market Global Cues Report
------------------------------
Answers one question: "How did the world markets do before I enter my
market today?" Shows % change for major global indices (US/Europe closes
from overnight, Asian markets trading right now), a quick overall
sentiment summary, and India's own indices last for reference -- with a
clickable TradingView chart link for every index. Exports as a single PDF
and delivers it via Telegram if configured.

Data source: Yahoo Finance's public chart endpoint (no API key, no
compiled dependencies -- plain `requests`). This endpoint is
unauthenticated and can occasionally rate-limit or briefly block cloud
IPs (including GitHub Actions runners); a failed index in one run is
skipped and listed, not a sign anything is broken.

Usage:
    pip install requests reportlab
    python premarket_global_cues.py

Best scheduled to run shortly before your market opens.
"""

import os
import urllib.parse
from datetime import datetime, timezone

import requests
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter, landscape
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle

# ---- CONFIG ----
# Ordered deliberately: overnight closes (US) first, since that's the
# freshest overnight cue -> Europe -> Asia (trading live right now) ->
# your own market (India) last, for reference against the rest.
# Each entry: (display name, Yahoo Finance symbol, TradingView symbol, group)
INDICES = [
    ("Dow Jones Industrial (US)",    "^DJI",      "DJ:DJI",         "Overnight (US)"),
    ("S&P 500 (US)",                 "^GSPC",     "SP:SPX",         "Overnight (US)"),
    ("Nasdaq Composite (US)",        "^IXIC",     "NASDAQ:IXIC",    "Overnight (US)"),
    ("FTSE 100 (UK)",                "^FTSE",     "FTSE:UKX",       "Europe"),
    ("DAX (Germany)",                "^GDAXI",    "XETR:DAX",       "Europe"),
    ("CAC 40 (France)",              "^FCHI",     "EURONEXT:PX1",   "Europe"),
    ("Nikkei 225 (Japan)",           "^N225",     "TVC:NI225",      "Asia (live)"),
    ("Hang Seng (Hong Kong)",        "^HSI",      "TVC:HSI",        "Asia (live)"),
    ("Shanghai Composite (China)",   "000001.SS", "SSE:000001",     "Asia (live)"),
    ("Nifty 50 (India)",             "^NSEI",     "NSE:NIFTY",      "Your Market (India)"),
    ("Sensex (India)",               "^BSESN",    "BSE:SENSEX",     "Your Market (India)"),
    ("Nifty Bank (India)",           "^NSEBANK",  "NSE:BANKNIFTY",  "Your Market (India)"),
]

TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")

YAHOO_CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{}"
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"),
}


def tradingview_url(tv_symbol):
    encoded = urllib.parse.quote(tv_symbol, safe=":")
    return f"https://www.tradingview.com/chart/?symbol={encoded}"


def fetch_index_quote(yahoo_symbol):
    """Fetch current price / prev close / day range for one index."""
    url = YAHOO_CHART_URL.format(yahoo_symbol)
    resp = requests.get(url, headers=HEADERS, params={"interval": "1d", "range": "5d"}, timeout=15)
    resp.raise_for_status()
    payload = resp.json()

    result = payload.get("chart", {}).get("result")
    if not result:
        raise ValueError("no data returned")

    meta = result[0]["meta"]
    price = meta.get("regularMarketPrice")
    prev_close = meta.get("previousClose") or meta.get("chartPreviousClose")
    day_high = meta.get("regularMarketDayHigh")
    day_low = meta.get("regularMarketDayLow")
    currency = meta.get("currency", "")
    market_time = meta.get("regularMarketTime")

    if price is None or prev_close is None:
        raise ValueError("incomplete data")

    change = price - prev_close
    change_pct = (change / prev_close) * 100

    return {
        "price": price, "prev_close": prev_close, "change": change,
        "change_pct": change_pct, "day_high": day_high, "day_low": day_low,
        "currency": currency,
        "market_time": (datetime.fromtimestamp(market_time, tz=timezone.utc)
                         if market_time else None),
    }


# ---------------------------------------------------------------------------
# TELEGRAM DELIVERY
# ---------------------------------------------------------------------------

def send_telegram_document(filepath, caption=""):
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        print("\n(Telegram not configured - skipping delivery. "
              "Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID to enable it.)")
        return None

    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendDocument"
    with open(filepath, "rb") as f:
        files = {"document": f}
        data = {"chat_id": TELEGRAM_CHAT_ID, "caption": caption}
        resp = requests.post(url, data=data, files=files, timeout=60)
    result = resp.json()
    if result.get("ok"):
        print("Telegram: PDF delivered successfully.")
    else:
        print(f"Telegram delivery failed: {result}")
    return result


# ---------------------------------------------------------------------------
# PDF EXPORT
# ---------------------------------------------------------------------------

def export_to_pdf(results, missing, filename=None):
    if filename is None:
        filename = f"premarket_global_cues_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"

    styles = getSampleStyleSheet()
    title_style = styles["Title"]
    subtitle_style = ParagraphStyle("subtitle", parent=styles["Normal"], fontSize=10,
                                     textColor=colors.HexColor("#444444"), spaceAfter=6)
    summary_style = ParagraphStyle("summary", parent=styles["Normal"], fontSize=12,
                                    spaceAfter=10, fontName="Helvetica-Bold")
    group_style = ParagraphStyle("group", parent=styles["Heading2"], fontSize=12,
                                  textColor=colors.HexColor("#1F2A44"),
                                  spaceBefore=12, spaceAfter=4)
    link_style = ParagraphStyle("link", fontName="Helvetica-Bold", fontSize=8,
                                 textColor=colors.HexColor("#1a56db"), underlineWidth=0.5)

    HEADER_FILL = colors.HexColor("#1F2A44")
    ROW_ALT = colors.HexColor("#F2F4F8")
    GREEN = colors.HexColor("#0B6E2E")
    RED = colors.HexColor("#B00020")

    def name_cell(name, tv_symbol):
        url = tradingview_url(tv_symbol)
        return Paragraph(f'<a href="{url}"><u><b>{name}</b></u></a>', link_style)

    def group_table(group_results):
        header = ["Index", "Last", "Change", "% Change", "Day High", "Day Low"]
        data = [header]
        for r in group_results:
            data.append([
                name_cell(r["name"], r["tv_symbol"]),
                f"{r['price']:,.2f}",
                f"{r['change']:+,.2f}",
                f"{r['change_pct']:+.2f}%",
                f"{r['day_high']:,.2f}" if r["day_high"] is not None else "--",
                f"{r['day_low']:,.2f}" if r["day_low"] is not None else "--",
            ])
        col_w = [2.2 * inch, 1.1 * inch, 1.1 * inch, 1.1 * inch, 1.1 * inch, 1.1 * inch]
        t = Table(data, colWidths=col_w, repeatRows=1)
        style = [
            ("BACKGROUND", (0, 0), (-1, 0), HEADER_FILL),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 8),
            ("ALIGN", (1, 0), (-1, -1), "CENTER"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]
        for i in range(1, len(data)):
            if i % 2 == 0:
                style.append(("BACKGROUND", (0, i), (-1, i), ROW_ALT))
            r = group_results[i - 1]
            color = GREEN if r["change_pct"] >= 0 else RED
            style.append(("TEXTCOLOR", (2, i), (3, i), color))
        t.setStyle(TableStyle(style))
        return t

    # ---- Overall sentiment summary (everything except "your market") ----
    global_results = [r for r in results if r["group"] != "Your Market (India)"]
    if global_results:
        avg_pct = sum(r["change_pct"] for r in global_results) / len(global_results)
        positive = sum(1 for r in global_results if r["change_pct"] >= 0)
        total = len(global_results)
        mood = "Positive" if avg_pct > 0.15 else ("Negative" if avg_pct < -0.15 else "Mixed/Flat")
        mood_hex = "#0B6E2E" if avg_pct > 0.15 else ("#B00020" if avg_pct < -0.15 else "#8a6d00")
        summary_text = (
            f'Global cues: <font color="{mood_hex}">{mood}</font> '
            f'- avg change {avg_pct:+.2f}%, {positive}/{total} indices up'
        )
    else:
        summary_text = "Global cues: no data available this run."

    doc = SimpleDocTemplate(
        filename, pagesize=landscape(letter),
        topMargin=0.5 * inch, bottomMargin=0.5 * inch,
        leftMargin=0.5 * inch, rightMargin=0.5 * inch,
    )

    story = [
        Paragraph("Pre-Market Global Cues Report", title_style),
        Paragraph(
            f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')} local time "
            "&nbsp;|&nbsp; Tap any index name to open its TradingView chart",
            subtitle_style,
        ),
        Paragraph(summary_text, summary_style),
        Spacer(1, 6),
    ]

    # Group in a fixed, meaningful order
    group_order = ["Overnight (US)", "Europe", "Asia (live)", "Your Market (India)"]
    for group_name in group_order:
        group_results = [r for r in results if r["group"] == group_name]
        if not group_results:
            continue
        story.append(Paragraph(group_name, group_style))
        story.append(group_table(group_results))

    if missing:
        story.append(Spacer(1, 10))
        story.append(Paragraph(
            f"No data available for: {', '.join(missing)} "
            "(source may be rate-limiting, or that market is closed).",
            styles["Normal"],
        ))

    doc.build(story)
    return filename


# ---------------------------------------------------------------------------
# MAIN
# ---------------------------------------------------------------------------

def main():
    print("Fetching global cues before market open...")
    results = []
    missing = []

    for name, yahoo_symbol, tv_symbol, group in INDICES:
        try:
            q = fetch_index_quote(yahoo_symbol)
            q["name"] = name
            q["tv_symbol"] = tv_symbol
            q["group"] = group
            results.append(q)
            print(f"  [{group}] {name}: {q['price']:,.2f} ({q['change_pct']:+.2f}%)")
        except Exception as e:
            missing.append(name)
            print(f"  [{group}] {name}: failed ({e})")

    if not results:
        print("\nNo index data could be fetched this run. Nothing to report.")
        return

    filename = export_to_pdf(results, missing)
    print(f"\nPDF report saved: {filename}")

    send_telegram_document(
        filename,
        caption=f"Pre-Market Global Cues - {datetime.now().strftime('%Y-%m-%d %H:%M')}",
    )


if __name__ == "__main__":
    main()
