"""Tüm varsayımlar tek yerde. Kaynağı olan ile varsayım olan ayrı işaretli."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
DB_PATH = DATA_DIR / "treasury.db"
SCHEMA_PATH = ROOT / "sql" / "schema.sql"

# KAYNAKLI: politika faizi kodda durmaz, TCMB'nin "1 Hafta Repo" tablosundan alınan dosyadan okunur.
POLICY_FILE = ROOT / "external" / "tcmb_1_hafta_repo.csv"

# KAYNAKLI: bankaların kendi sayfalarında ilan ettiği faizler, tarih ve bağlantısıyla.
BANK_RATES_FILE = ROOT / "external" / "banka_faizleri.csv"

# KAYNAKLI (basın): 24 Ocak 2026 tebliği. 3 aya kadar %17, daha uzun vadeler %10.
RESERVE_RATIO = {32: 0.17, 92: 0.17, 181: 0.10}

# VARSAYIM: TCMB'nin zorunlu karşılığa ödediği faiz (yüzde).
RESERVE_REMUNERATION = 30.0

# VARSAYIM: İç transfer fiyatı (FTP) = politika faizi + vade farkı (puan).
FTP_SPREAD = {32: 2.0, 92: 1.5, 181: 0.5}

# VARSAYIM: segmentin örnek müşteri tutarı (TL). İlan edilen faizin hangi dilimden okunacağını da belirler.
SEGMENT_AMOUNT = {"kitle": 100_000, "varlikli": 1_000_000}

# VARSAYIM: 1 puan daha yüksek faiz verince rakipte vadesi dolan paranın ne kadarı bize geçer?
# Gerçek müşteri hareketi verisi olmadığı için tek değer yerine geniş bir aralık kullanılır.
SWITCH_PER_POINT = {"dusuk": 0.01, "orta": 0.03, "yuksek": 0.06}
SWITCH_CAP = 0.30       # Faiz farkı ne olursa olsun bir bankadan en fazla bu pay gelir

# VARSAYIM: faiz yalnızca yeni müşteriye özelken, zaten kalacak mevcut mevduatın ne kadarı yine de onu alır?
# (Yeni hesap açtırma, parayı eşinin adına taşıma, pazarlık.)
CAMPAIGN_LEAK = 0.10

RATE_STEP = 0.25        # Fiyat ızgarası: 25 baz puan
HOLDOUT_WEEKS = 13      # Geriye dönük testte modele gösterilmeyen son haftalar

SEGMENTS = {"kitle": "Kitle", "varlikli": "Varlıklı"}
SEGMENTS_EN = {"kitle": "Mass", "varlikli": "Affluent"}
TENORS = (32, 92, 181)
PRODUCTS = {
    f"{seg}_{t}": {"segment": seg, "tenor": t, "name": f"{label} {t} gün"}
    for seg, label in SEGMENTS.items()
    for t in TENORS
}
