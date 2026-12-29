"""Bankaların kendi sayfalarında ilan ettiği TL mevduat faizlerini okur: python -m app.cli banka

Yalnızca herkese açık sayfalar, robots.txt izin veriyorsa, banka başına tek istekle okunur.
Okunamayan bankanın faizi tahmin edilmez: eski satırları eski tarihiyle kalır.
"""
import csv
import re
import urllib.error
import urllib.request
import urllib.robotparser
from datetime import date
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

from . import config

AGENT = "deposit-pricing-decision-support"
FIELDS = ["fetched_on", "bank", "offer", "segment", "tenor", "rate", "source_url"]
INF = float("inf")
MIN_RATE, MAX_RATE = 10, 100  # döviz tabloları ve göstermelik %2-5 "tabela" faizleri elenir

# Gün ve TL dışındaki birim ve hariç tutulan sınır, yanlış okunacağına hiç okunmaz ("1-12 ay", "100-500 bin TL").
OTHER_UNIT = re.compile(r"(?<![^\W\d_])(ay|aylık|yıl|yıllık|months?|years?|bin|milyon|mn|million|usd|eur|euro|gbp|chf|dolar|hariç|excluding|exclusive)\b|[$€£<>≤≥]", re.I)

# banka -> (teklif türü, sayfa). Kampanya faizi (hosgeldin, vadeli hesabı olmayana) ile herkese açık faiz karıştırılmaz.
BANKS = {
    "Ziraat Bankası": ("standart", "https://www.ziraatbank.com.tr/tr/fiyatlar-ve-oranlar"),
    "İş Bankası": ("hosgeldin", "https://www.isbank.com.tr/kampanyali-mevduat-oranlari"),
    "Garanti BBVA": ("hosgeldin", "https://garantibbva.com.tr/tr/bireysel/mevduat_ve_yatirim/mevduat_urunleri/e_vadeli_tl_kampanyalar.page"),
    "DenizBank": ("belirtilmemis", "https://www.denizbank.com/en/accounts/e-deposit"),
    "QNB": ("belirtilmemis", "https://www.qnb.com.tr/e-vadeli-mevduat-urunleri"),
    "Fibabanka": ("standart", "https://www.fibabanka.com.tr/en/product-and-service-fees/personal-interest-rates/time-term-deposit-interest-rates"),
    "Anadolubank": ("belirtilmemis", "https://www.anadolubank.com.tr/birikim-ve-mevduat/e-vadeli-hesap"),
}


class PageError(Exception):
    pass


class _Tables(HTMLParser):
    """Sayfadaki tabloları hücre metinlerine çevirir. İç içe tabloda içteki ayrı tablodur."""

    def __init__(self):
        super().__init__()
        self.tables, self._open, self._sup = [], [], 0

    def handle_starttag(self, tag, attrs):
        if tag == "sup":  # dipnot numarası faize karışmasın: %40,5<sup>1</sup>
            self._sup += 1
        elif tag == "table":
            self.tables.append([])
            self._open.append(self.tables[-1])
        elif self._open and tag == "tr":
            self._open[-1].append([])
        elif self._open and tag in ("td", "th"):
            if not self._open[-1]:
                self._open[-1].append([])
            self._open[-1][-1].append("")

    def handle_endtag(self, tag):
        if tag == "sup":
            self._sup = max(0, self._sup - 1)
        elif tag == "table" and self._open:
            self._open.pop()

    def handle_data(self, data):
        if not self._sup and self._open and self._open[-1] and self._open[-1][-1]:
            self._open[-1][-1][-1] += data


def _range(text: str) -> tuple[float, float] | None:
    """'32 - 45 gün', '100.000 - 499.999,99 TL', '500.000 TL ve üzeri' -> (alt, üst)."""
    if OTHER_UNIT.search(text):
        return None
    numbers = [float(re.sub(r"[.,]", "", re.sub(r"[.,]\d{2}$", "", n))) for n in re.findall(r"\d[\d.,]*", text)]
    if len(numbers) == 2 and numbers[0] <= numbers[1]:
        return numbers[0], numbers[1]
    if len(numbers) == 1 and re.search(r"üzeri|üstü|over|above|\+", text, re.I):
        return numbers[0], INF
    return None


def _rate(text: str) -> float | None:
    found = re.fullmatch(r"\s*%?\s*(\d{1,2}(?:[.,]\d{1,2})?)\s*%?\s*", text)
    return float(found[1].replace(",", ".")) if found else None


def _covers(ranges: list, value: float) -> int | None:
    hits = [i for i, r in enumerate(ranges) if r and r[0] <= value <= r[1]]
    # Sınır değer iki dilimde de yazılıysa (0-100.000 ve 100.000-500.000) alttaki alınır. Başka çakışma belirsizdir.
    if len(hits) == 1 or len(hits) == 2 and ranges[hits[0]][1] == value == ranges[hits[1]][0]:
        return hits[0]
    return None


def _grid(table: list[list[str]]) -> dict | None:
    """Tablo bütün tutar ve vadeleri kapsıyorsa {(segment, vade): faiz}; vade satırda da sütunda da olabilir."""
    for h, head in enumerate(table):
        end = max((i + 1 for i, c in enumerate(head) if c), default=0)  # sondaki boş hücreler sütun değildir
        columns = [_range(c) for c in head[:end]]
        start = next((i for i, c in enumerate(columns) if c), end)
        columns = columns[start:]
        if start == 0 or len(columns) < 2 or None in columns:
            continue
        # Birim yalnızca başlıkta da yazabilir: "Vade (Ay)", "Tutar (bin TL)".
        if any(OTHER_UNIT.search(c) for r in table[:h + 1] for c in r):
            continue
        # Hücre sayısı başlıktan farklı satır kaymış olabilir, okunmaz.
        rows = [(_range(r[0]), r[start:end]) for r in table[h + 1:] if len(r) == len(head)]
        labels = [r[0] for r in rows]
        out = {}
        for segment, amount in config.SEGMENT_AMOUNT.items():
            for tenor in config.TENORS:
                for down, across in ((tenor, amount), (amount, tenor)):
                    r, c = _covers(labels, down), _covers(columns, across)
                    # Vade ile tutar yer değiştirmesin: vade dilimi gün, yani 1.100'den küçük başlar ve biter.
                    if r is None or c is None or (labels[r] if down == tenor else columns[c])[1] > 1100:
                        continue
                    rate = _rate(rows[r][1][c])
                    if rate is not None and MIN_RATE <= rate <= MAX_RATE:
                        out[segment, tenor] = rate
        if len(out) == len(config.PRODUCTS):
            return out
    return None


def parse(html: str) -> dict:
    parser = _Tables()
    parser.feed(html)
    grids = [g for t in parser.tables if (g := _grid([[" ".join(c.split()) for c in row] for row in t]))]
    if not grids:
        raise PageError("beklenen faiz tablosu bulunamadı")
    if any(g != grids[0] for g in grids):
        raise PageError("birden fazla uygun tablo var, hangisi olduğu belirsiz")
    return grids[0]


def _get(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": AGENT})
    with urllib.request.urlopen(request, timeout=20) as r:
        return r.read(5_000_000).decode(r.headers.get_content_charset() or "utf-8", "replace")


def _allowed(url: str) -> bool:
    parts = urlsplit(url)
    robots = urllib.robotparser.RobotFileParser()
    try:
        robots.parse(_get(f"{parts.scheme}://{parts.netloc}/robots.txt").splitlines())
    except urllib.error.HTTPError as err:
        return err.code in (404, 410)  # dosya yoksa kısıt da yok; başka hatada okumayız
    return robots.can_fetch(AGENT, url)


def fetch_bank(url: str) -> dict:
    try:
        if not _allowed(url):
            raise PageError("robots.txt izin vermiyor")
        return parse(_get(url))
    except OSError as err:
        raise PageError(f"sayfaya ulaşılamadı ({err})")


def refresh(path: Path) -> dict[str, str]:
    """Dosyayı günceller, banka -> sonuç döner. Başarısız bankanın eski satırlarına dokunmaz."""
    old = []
    if path.exists():
        with path.open(encoding="utf-8", newline="") as f:
            old = list(csv.DictReader(f))
    rows, status = [], {}
    for bank, (offer, url) in BANKS.items():
        try:
            grid = fetch_bank(url)
        except PageError as err:
            kept = [r for r in old if r["bank"] == bank]
            rows += kept
            status[bank] = f"okunamadı: {err}. " + (f"{kept[0]['fetched_on']} tarihli faiz duruyor" if kept else "listede yok")
            continue
        rows += [dict(zip(FIELDS, (date.today().isoformat(), bank, offer, s, t, r, url))) for (s, t), r in grid.items()]
        status[bank] = "güncellendi"
    if rows:
        temp = path.with_suffix(".tmp")
        with temp.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, FIELDS)
            writer.writeheader()
            writer.writerows(rows)
        temp.replace(path)
    return status


def latest(conn) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM bank_rates ORDER BY segment, tenor, rate DESC, bank")]
