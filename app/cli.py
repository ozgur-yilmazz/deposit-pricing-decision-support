"""python -m app.cli kur : veriyi üretir, yükler, iki demo kullanıcı açar."""
import argparse

from . import config, db, ingest, security, synth


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("komut", choices=["kur", "yukle"], help="kur: sıfırdan hazırla, yukle: CSV'leri yeniden yükle")
    args = parser.parse_args()
    conn = db.connect()
    db.init(conn)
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
