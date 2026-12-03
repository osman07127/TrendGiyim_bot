"""
Amazon US Movers & Shakers -> Telegram
Hedef: satışı yükselen KADIN ve ERKEK giyimi (50/50) bulmak, Türkiye'den üretip
ABD'deki arkadaşa göndermeye uygun adayları (markasız) listelemek.
"""
import os, re, sys, json, time, random, datetime, urllib.parse
import requests
from bs4 import BeautifulSoup

TOKEN = os.environ.get("TELEGRAM_TOKEN", "")
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
MIN_PERCENT = int(os.environ.get("MIN_PERCENT", "300"))      # min. sıralama artışı %
PER_GENDER = int(os.environ.get("PER_GENDER", "5"))          # kadın ve erkekten eşit sayıda
HISTORY_FILE = os.environ.get("HISTORY_FILE", "history.json")

# --- Tahmini maliyet varsayımları (kaba hesap, kendi rakamlarınla değiştir) ---
WHOLESALE_RATIO = 0.50   # mağazaya toptan fiyat ≈ Amazon fiyatının %50'si
TARGET_MARGIN   = 0.35   # istenen brüt marj
DUTY_RATE       = 0.15   # ortalama normal gümrük oranı (HTS koduna göre DEĞİŞİR)
EXTRA_TARIFF    = 0.125  # Türkiye'ye ek %12,5 (Section 301, 24 Tem 2026)
FREIGHT_RATE    = 0.08   # navlun+komisyoncu tahmini, FOB'un yüzdesi

# Kategori düğümleri (ilk çalışmazsa sıradaki denenir)
CATEGORIES = {
    "Kadın": ["fashion/1040660", "fashion/7147440011"],
    "Erkek": ["fashion/1040658", "fashion/7147441011"],
}

# Marka/lisans içeren ürünleri ele (tescilli = gümrükte el konma riski)
BLOCKED = [
    "nike", "adidas", "puma", "champion", "levi", "hanes", "carhartt", "gildan", "under armour",
    "fruit of the loom", "amazon essentials", "lululemon", "calvin klein", "tommy hilfiger",
    "ralph lauren", "polo", "north face", "columbia", "reebok", "new balance", "skims", "shein",
    "disney", "marvel", "nfl", "nba", "mlb", "harry potter", "star wars", "pokemon", "taylor swift",
    "wrangler", "lee ", "dickies", "vans", "gap", "old navy", "h&m", "zara", "fila", "hollister",
    "abercrombie", "american eagle", "russell athletic", "jockey", "spanx", "yeti", "patagonia",
]

HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"),
    "Accept-Language": "en-US,en;q=0.9",
    "Accept": "text/html,application/xhtml+xml",
}


def fetch(code):
    url = f"https://www.amazon.com/gp/movers-and-shakers/{code}"
    r = requests.get(url, headers=HEADERS, timeout=30)
    if r.status_code != 200 or "Robot Check" in r.text or "captcha" in r.text.lower()[:5000]:
        raise RuntimeError(f"Amazon engelledi (HTTP {r.status_code})")
    return r.text


def to_price(s):
    m = re.search(r"\$\s*([\d,]+(?:\.\d+)?)", s or "")
    return float(m.group(1).replace(",", "")) if m else None


def parse(html):
    soup = BeautifulSoup(html, "html.parser")
    items = soup.select("#gridItemRoot") or soup.select("div.zg-grid-general-faceout")
    out = []
    for it in items:
        text = it.get_text(" ", strip=True)
        m = re.search(r"([\d,]+)\s*%", text)
        a = it.select_one('a[href*="/dp/"]')
        if not m or not a:
            continue
        href = a["href"].split("?")[0].split("/ref=")[0]
        link = "https://www.amazon.com" + href if href.startswith("/") else href
        img = it.select_one("img")
        title = (img.get("alt") if img and img.get("alt") else a.get_text(" ", strip=True))[:100]
        price_el = it.select_one('[class*="price"]')
        out.append({
            "title": title,
            "pct": int(m.group(1).replace(",", "")),
            "price": to_price(price_el.get_text(" ", strip=True) if price_el else ""),
            "link": link,
        })
    return out


def is_branded(title):
    t = " " + title.lower() + " "
    return any(b in t for b in BLOCKED)


def max_fob(price):
    """Hedef marjı tutturmak için üretici (FOB) fiyatının üst sınırı (kaba tahmin)."""
    if not price:
        return None
    wholesale = price * WHOLESALE_RATIO
    max_landed = wholesale * (1 - TARGET_MARGIN)
    return max_landed / (1 + DUTY_RATE + EXTRA_TARIFF + FREIGHT_RATE)


def load_history():
    try:
        with open(HISTORY_FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_history(h, today, links):
    h[today] = sorted(links)
    for d in sorted(h)[:-14]:      # son 14 günü tut
        del h[d]
    try:
        with open(HISTORY_FILE, "w", encoding="utf-8") as f:
            json.dump(h, f)
    except Exception as e:
        print("history yazılamadı:", e)


def send_telegram(msg):
    if not TOKEN or not CHAT_ID:
        print(msg)
        return
    for i in range(0, len(msg), 3800):          # Telegram 4096 karakter sınırı
        requests.post(
            f"https://api.telegram.org/bot{TOKEN}/sendMessage",
            data={"chat_id": CHAT_ID, "text": msg[i:i + 3800], "disable_web_page_preview": True},
            timeout=30,
        ).raise_for_status()


def build_message(picks):
    lines = ["🔥 Amazon US: Yükselen Giyim (24 sa) — Türkiye'den üretime uygun adaylar\n"]
    for gender, icon in (("Kadın", "👩"), ("Erkek", "👨")):
        lines.append(f"{icon} {gender.upper()} (ilk {PER_GENDER})")
        if not picks.get(gender):
            lines.append("  (uygun ürün bulunamadı)\n")
            continue
        for i, p in enumerate(picks[gender], 1):
            fob = max_fob(p["price"])
            price = f"${p['price']:.2f}" if p["price"] else "?"
            fob_s = f"${fob:.2f}" if fob else "?"
            q = urllib.parse.quote_plus(re.sub(r"[^A-Za-z0-9 ]", " ", p["title"])[:60])
            lines.append(
                f"{i}. {p['title']}\n"
                f"   ↑{p['pct']:,}% | Amazon {price} | {p['days']}. gün listede\n"
                f"   Hedef maks. üretici fiyatı (FOB): {fob_s}\n"
                f"   {p['link']}\n"
                f"   Tedarikçi ara: https://www.alibaba.com/trade/search?SearchText={q}"
            )
        lines.append("")
    lines.append("ℹ️ FOB değeri kaba tahmindir; gerçek gümrük oranı HTS koduna göre değişir.")
    return "\n".join(lines)


def main():
    today = datetime.date.today().isoformat()
    hist = load_history()
    past = {l for d, ls in hist.items() if d != today for l in ls}
    past_days = {}
    for d, ls in hist.items():
        if d != today:
            for l in ls:
                past_days[l] = past_days.get(l, 0) + 1

    picks, seen_today, errors = {}, set(), []
    for gender, codes in CATEGORIES.items():
        found = {}
        for code in codes:
            try:
                for p in parse(fetch(code)):
                    if p["pct"] >= MIN_PERCENT and not is_branded(p["title"]):
                        found[p["link"]] = p
            except Exception as e:
                errors.append(f"{gender}/{code}: {e}")
            time.sleep(random.uniform(4, 9))
            if found:
                break
        for p in found.values():
            p["days"] = past_days.get(p["link"], 0) + 1
            seen_today.add(p["link"])
        # sıralama: yüzde x kaç gündür listede (tutarlılık ödüllendirilir)
        ranked = sorted(found.values(), key=lambda x: x["pct"] * x["days"], reverse=True)
        picks[gender] = ranked[:PER_GENDER]

    if not any(picks.values()):
        msg = "⚠️ Bugün sonuç alınamadı."
        if errors:
            msg += "\n" + "\n".join(errors[:3])
            msg += "\n(Muhtemelen Amazon engelledi: scripti kendi bilgisayarında çalıştır.)"
        send_telegram(msg)
        sys.exit(0)

    save_history(hist, today, seen_today)
    send_telegram(build_message(picks))


if __name__ == "__main__":
    main()
