"""python -m app.cli kur : veriyi üretir, yükler, iki demo kullanıcı açar.
python -m app.cli banka : bankaların ilan ettiği faizleri sayfalarından okur ve yükler.
python -m app.cli degerlendir : motoru son 13 haftada o günkü faizlerle karşılaştırır."""
import argparse

from . import bank_rates, config, db, ingest, pricing, security, synth


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("komut", choices=["kur", "yukle", "degerlendir", "banka"],
                        help="kur: sıfırdan hazırla, yukle: CSV'leri yeniden yükle, degerlendir: motoru geçmişte dene, "
                             "banka: bankaların faiz sayfalarını oku")
    args = parser.parse_args()
    conn = db.connect()
    db.init(conn)
    if args.komut == "degerlendir":
        rows = pricing.policy_backtest(conn, synth.TRUE_PARAMS)
        for r in rows:
            print(f"{r['week']}  katkı farkı {r['nii_gain_mn']:+6.1f} mn TL, yenileme farkı {r['renewal_gain_pp']:+.2f} puan")
        print(f"Ortalama katkı farkı: {sum(r['nii_gain_mn'] for r in rows) / len(rows):+.1f} mn TL")
        conn.close()
        return
    if args.komut == "banka":
        for bank, status in bank_rates.refresh(config.BANK_RATES_FILE).items():
            print(f"{bank:16} {status}")
        ingest.load(conn, config.DATA_DIR / "raw", ("bank_rates",))
        conn.close()
        return
    if args.komut == "kur":
        synth.generate(config.DATA_DIR / "raw")
    for source, s in ingest.load(conn, config.DATA_DIR / "raw").items():
        print(f"{source:22} {s['yuklenen']:5} satır yüklendi, {s['karantina']} satır karantinada")
    if args.komut == "kur":
        print("\nDemo anahtarları (yalnızca şimdi gösterilir, 'kur' yenisini üretir):")
        for name, role in (("analist_demo", "analist"), ("mudur_demo", "onaylayan")):
            print(f"  {role:10} {security.create_user(conn, name, role)}")
        print("\nBaşlat: uvicorn app.main:app   ->  http://127.0.0.1:8000")
    conn.close()


if __name__ == "__main__":
    main()
