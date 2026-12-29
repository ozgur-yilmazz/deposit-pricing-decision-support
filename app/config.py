"""Tüm varsayımlar tek yerde. Kaynağı olan ile varsayım olan ayrı işaretli."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
DB_PATH = DATA_DIR / "treasury.db"
SCHEMA_PATH = ROOT / "sql" / "schema.sql"

# KAYNAKLI: politika faizi kodda durmaz, TCMB'nin "1 Hafta Repo" tablosundan alınan dosyadan okunur.
POLICY_FILE = ROOT / "external" / "tcmb_1_hafta_repo.csv"

# KAYNAKLI (basın): 24 Ocak 2026 tebliği. 3 aya kadar %17, daha uzun vadeler %10.
RESERVE_RATIO = {32: 0.17, 92: 0.17, 181: 0.10}

# VARSAYIM: TCMB'nin zorunlu karşılığa ödediği faiz (yüzde).
RESERVE_REMUNERATION = 30.0

# VARSAYIM: İç transfer fiyatı (FTP) = politika faizi + vade farkı (puan).
FTP_SPREAD = {32: 2.0, 92: 1.5, 181: 0.5}

RATE_STEP = 0.25        # Fiyat ızgarası: 25 baz puan
HOLDOUT_WEEKS = 13      # Geriye dönük testte modele gösterilmeyen son haftalar

SEGMENTS = {"kitle": "Kitle", "varlikli": "Varlıklı"}
TENORS = (32, 92, 181)
PRODUCTS = {
    f"{seg}_{t}": {"segment": seg, "tenor": t, "name": f"{label} {t} gün"}
    for seg, label in SEGMENTS.items()
    for t in TENORS
}
