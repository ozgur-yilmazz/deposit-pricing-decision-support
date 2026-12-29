"""Kurulumsuz demoyu site/ klasörüne hazırlar: python demo/build.py

Bütün dosyalar sürümü ve özeti sabitlenmiş hâlde siteye kopyalanır, ziyaretçi başka bir adrese bağlanmaz.
Denemek için: python -m http.server -d site 8080
"""
import base64
import hashlib
import io
import json
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEMO, SITE = ROOT / "demo", ROOT / "site"
PYODIDE = "https://registry.npmjs.org/pyodide/-/pyodide-314.0.8.tgz"
PYODIDE_SHA512 = "74Wq1kXOC+CCEzAfxuRAO701nAcCMLjf8NrwvWpu8S41dVMXwXmLQ05dYB+F4e46AdnGo0oq7YHSVUpHsoarLQ=="
PYODIDE_FILES = ("pyodide.mjs", "pyodide.asm.mjs", "pyodide.asm.wasm", "python_stdlib.zip", "pyodide-lock.json")
CSP = ("default-src 'none'; script-src 'self' 'unsafe-inline' 'wasm-unsafe-eval'; worker-src 'self'; connect-src 'self'; "
       "style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'")


def page(html: str) -> str:
    """Uygulamanın ekranına demo betiğini ekler, anahtar formunu gizler (betik yüklenmezse kimse gerçek anahtar yazmasın)."""
    head = f'<meta http-equiv="Content-Security-Policy" content="{CSP}">\n<meta name="robots" content="noindex">\n'
    for mark, new in (('<meta charset="utf-8">\n', '<meta charset="utf-8">\n' + head), (' id="login"', ' id="login" hidden'),
                      ("</body>", '<script src="demo.js"></script>\n</body>')):
        if html.count(mark) != 1:
            raise SystemExit(f"index.html içinde beklenen yer bulunamadı: {mark}")
        html = html.replace(mark, new)
    return html


def app_zip() -> bytes:
    """Yalnızca izin verilen dosyalar: yerel veritabanı, anahtar veya ayar dosyası karışamaz."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for pattern in ("app/*.py", "sql/schema.sql", "external/tcmb_1_hafta_repo.csv", "external/banka_faizleri.csv"):
            for path in sorted(ROOT.glob(pattern)):
                z.write(path, path.relative_to(ROOT).as_posix())
        z.write(DEMO / "runtime.py", "runtime.py")
    return out.getvalue()


def main() -> None:
    shutil.rmtree(SITE, ignore_errors=True)
    (SITE / "pyodide").mkdir(parents=True)
    with urllib.request.urlopen(PYODIDE, timeout=120) as r:
        package = r.read()
    if base64.b64encode(hashlib.sha512(package).digest()).decode() != PYODIDE_SHA512:
        raise SystemExit("Pyodide paketinin özeti beklenenden farklı")
    with tarfile.open(fileobj=io.BytesIO(package)) as tar:
        for name in PYODIDE_FILES:
            (SITE / "pyodide" / name).write_bytes(tar.extractfile(f"package/{name}").read())
    subprocess.run([sys.executable, "-m", "pip", "download", "--quiet", "--no-deps", "--require-hashes", "--only-binary=:all:",
                    "--python-version", "3.14", "--implementation", "cp", "--abi", "cp314",
                    "--platform", "pyemscripten_2026_0_wasm32", "-d", SITE / "wheels", "-r", DEMO / "requirements.txt"], check=True)
    (SITE / "files.json").write_text(json.dumps({"wheels": sorted(p.name for p in (SITE / "wheels").iterdir())}))
    (SITE / "app.zip").write_bytes(app_zip())
    (SITE / "index.html").write_text(page((ROOT / "app/static/index.html").read_text(encoding="utf-8")), encoding="utf-8")
    for name in ("demo.js", "worker.mjs"):
        shutil.copy(DEMO / name, SITE / name)
    print(f"Hazır: {SITE} ({sum(p.stat().st_size for p in SITE.rglob('*') if p.is_file()) / 1e6:.0f} MB)")


if __name__ == "__main__":
    main()
