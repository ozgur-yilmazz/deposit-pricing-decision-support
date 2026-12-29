"""Veri hattı: CSV -> doğrulama -> SQLite. Tekrar çalıştırmak sonucu değiştirmez.

Üç dosya kurum içi (sentetik), ikisi dış kaynaktan (TCMB politika faizi, bankaların ilan ettiği faizler) gelir.
"""
import csv
import json
import math
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable

from . import config

SOURCES = ("deposits", "competitor_rates", "upcoming_maturities", "policy_rates", "bank_rates")


def _number(row: dict, field: str, low: float, high: float) -> float:
    try:
        value = float(row[field])
    except (TypeError, ValueError):
        raise ValueError(f"{field} sayı değil veya boş")
    if not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f"{field} aralık dışında: {value:g}")
    return value


def _product(row: dict) -> str:
    if row["product_id"] not in config.PRODUCTS:
        raise ValueError(f"tanımsız ürün: {row['product_id']}")
    return row["product_id"]


def _week(row: dict) -> str:
    try:
        return date.fromisoformat(row["week"]).isoformat()
    except (TypeError, ValueError):
        raise ValueError("week geçerli bir tarih değil")


def _deposit(row: dict) -> tuple:
    maturing = _number(row, "maturing_mn", 0.01, 1e6)
    renewed = _number(row, "renewed_mn", 0, 1e6)
    if renewed > maturing:
        raise ValueError("yenilenen tutar vadesi dolan tutardan büyük")
    return _week(row), _product(row), _number(row, "our_rate", 1, 100), maturing, renewed


def _competitor(row: dict) -> tuple:
    bank = (row["bank"] or "").strip()
    if not bank:
        raise ValueError("banka adı boş")
    return _week(row), bank, _product(row), _number(row, "rate", 1, 100)


def _upcoming(row: dict) -> tuple:
    return _product(row), _number(row, "amount_mn", 0.01, 1e6)


def _policy(row: dict) -> tuple:
    """TCMB'nin kendi biçimi: gün.ay.yıl ve "Borç Verme" sütunu."""
    try:
        effective = datetime.strptime(row["Tarih"] or "", "%d.%m.%Y").date().isoformat()
    except ValueError:
        raise ValueError("Tarih gün.ay.yıl biçiminde değil")
    # Karar, açıklandıktan birkaç gün sonra yürürlüğe girer. Daha ilerisi yazım hatasıdır (2026 yerine 2062).
    if effective > (date.today() + timedelta(days=7)).isoformat():
        raise ValueError("Tarih çok ileride")
    return effective, _number(row, "Borç Verme", 1, 100)


def _bank_rate(row: dict) -> tuple:
    bank, segment, tenor = (row["bank"] or "").strip(), row["segment"], row["tenor"]
    if not bank:
        raise ValueError("banka adı boş")
    if f"{segment}_{tenor}" not in config.PRODUCTS:
        raise ValueError(f"tanımsız ürün: {segment}_{tenor}")
    if row["offer"] not in ("standart", "hosgeldin", "belirtilmemis"):
        raise ValueError(f"tanımsız teklif türü: {row['offer']}")
    if not (row["source_url"] or "").startswith("https://"):
        raise ValueError("kaynak bağlantısı yok")
    try:
        fetched = date.fromisoformat(row["fetched_on"])
    except (TypeError, ValueError):
        raise ValueError("fetched_on geçerli bir tarih değil")
    if fetched > date.today():
        raise ValueError("fetched_on ileri bir tarih")
    return bank, segment, int(tenor), _number(row, "rate", 1, 100), row["offer"], fetched.isoformat(), row["source_url"]


# kaynak -> (satır doğrulayıcı, birincil anahtarın sütun sayısı)
RULES: dict[str, tuple[Callable[[dict], tuple], int]] = {
    "deposits": (_deposit, 2), "competitor_rates": (_competitor, 3), "upcoming_maturities": (_upcoming, 1),
    "policy_rates": (_policy, 1), "bank_rates": (_bank_rate, 3),
}


def _read(source: str, path: Path) -> tuple[list[tuple], list[tuple]]:
    """Dosyayı doğrular: (geçerli kayıtlar, sebebiyle bozuk satırlar)."""
    validate, key_len = RULES[source]
    good, bad, seen = [], [], set()
    with path.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        names = reader.fieldnames or []
        if len(names) != len(set(names)):  # DictReader ilk sütunu sessizce ezer
            raise ValueError(f"{source}: aynı sütun adı iki kez var, eski veri korunur")
        for row_no, row in enumerate(reader, start=2):  # 1. satır başlık
            try:
                if None in row:  # ondalık virgül "12,5" iki alana bölünür
                    raise ValueError("fazladan alan")
                record = validate(row)
                if record[:key_len] in seen:
                    raise ValueError("tekrar eden satır")
                seen.add(record[:key_len])
                good.append(record)
            except ValueError as err:
                bad.append((source, row_no, str(err), json.dumps(row, ensure_ascii=False)))
    if not good:
        raise ValueError(f"{source}: geçerli satır yok, eski veri korunur")
    return good, bad


def read_policy_file() -> list[tuple]:
    """Eksik bir faiz kararı, eski faizin sessizce kullanılması demektir: karantina yetmez, okuma durur."""
    good, bad = _read("policy_rates", config.POLICY_FILE)
    if bad:
        raise ValueError(f"policy_rates: {bad[0][1]}. satır bozuk ({bad[0][2]}), eski veri korunur")
    if good != sorted(good):
        raise ValueError("policy_rates: tarihler eskiden yeniye sıralı değil, eski veri korunur")
    return good


def load(conn: sqlite3.Connection, folder: Path, sources: tuple[str, ...] = SOURCES) -> dict[str, dict[str, int]]:
    """Bütün dosyaları tek işlemde yükler: biri hata verirse hiçbiri değişmez."""
    summary = {}
    conn.execute("BEGIN IMMEDIATE")
    try:
        for source in sources:
            if source == "policy_rates":
                good, bad = read_policy_file(), []
            else:
                good, bad = _read(source, config.BANK_RATES_FILE if source == "bank_rates" else folder / f"{source}.csv")
            # source sabit listeden gelir, kullanıcı girdisi değildir.
            conn.execute(f"DELETE FROM {source}")
            conn.execute("DELETE FROM quarantine WHERE source = ?", (source,))
            marks = ",".join("?" * len(good[0]))
            conn.executemany(f"INSERT INTO {source} VALUES ({marks})", good)
            conn.executemany("INSERT INTO quarantine VALUES (?, ?, ?, ?)", bad)
            summary[source] = {"yuklenen": len(good), "karantina": len(bad)}
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    return summary
