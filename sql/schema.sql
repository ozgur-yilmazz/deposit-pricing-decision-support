CREATE TABLE IF NOT EXISTS products (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, segment TEXT NOT NULL,
    tenor_days INTEGER NOT NULL CHECK (tenor_days > 0)
);

-- Haftalık gerçekleşme: vadesi dolan tutar ve bunun ne kadarı yenilendi (mn TL).
CREATE TABLE IF NOT EXISTS deposits (
    week TEXT NOT NULL, product_id TEXT NOT NULL REFERENCES products(id),
    our_rate REAL NOT NULL CHECK (our_rate BETWEEN 0 AND 100),
    maturing_mn REAL NOT NULL CHECK (maturing_mn > 0),
    renewed_mn REAL NOT NULL CHECK (renewed_mn BETWEEN 0 AND maturing_mn),
    PRIMARY KEY (week, product_id)
);

CREATE TABLE IF NOT EXISTS competitor_rates (
    week TEXT NOT NULL, bank TEXT NOT NULL,
    product_id TEXT NOT NULL REFERENCES products(id),
    rate REAL NOT NULL CHECK (rate BETWEEN 0 AND 100),
    PRIMARY KEY (week, bank, product_id)
);

-- Dış kaynak: TCMB politika faizi. Yalnızca değişiklikler yazılıdır, sonraki satıra kadar geçerlidir.
CREATE TABLE IF NOT EXISTS policy_rates (
    effective_date TEXT PRIMARY KEY, rate REAL NOT NULL CHECK (rate BETWEEN 0 AND 100)
);

-- Dış kaynak: bankaların ilan ettiği gerçek faizler. Modele girmez, karşılaştırma içindir.
CREATE TABLE IF NOT EXISTS bank_rates (
    bank TEXT NOT NULL, segment TEXT NOT NULL, tenor INTEGER NOT NULL,
    rate REAL NOT NULL CHECK (rate BETWEEN 0 AND 100),
    offer TEXT NOT NULL CHECK (offer IN ('standart', 'hosgeldin', 'belirtilmemis')),
    fetched_on TEXT NOT NULL, source_url TEXT NOT NULL,
    PRIMARY KEY (bank, segment, tenor)
);

-- Önümüzdeki hafta vadesi dolacak tutar: fiyatlama kararının konusu.
CREATE TABLE IF NOT EXISTS upcoming_maturities (
    product_id TEXT PRIMARY KEY REFERENCES products(id),
    amount_mn REAL NOT NULL CHECK (amount_mn > 0)
);

-- Kurala uymayan satır silinmez, sebebiyle burada bekler.
CREATE TABLE IF NOT EXISTS quarantine (
    source TEXT NOT NULL, row_no INTEGER NOT NULL, reason TEXT NOT NULL,
    payload TEXT NOT NULL, PRIMARY KEY (source, row_no)
);

CREATE TABLE IF NOT EXISTS users (
    name TEXT PRIMARY KEY, role TEXT NOT NULL CHECK (role IN ('analist', 'onaylayan')),
    key_hash TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS recommendations (
    id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL,
    created_by TEXT NOT NULL REFERENCES users(name), result TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'bekliyor'
        CHECK (status IN ('bekliyor', 'onaylandi', 'reddedildi'))
);

-- Her kayıt bir öncekinin özetini taşır; aradan değiştirilen kayıt zinciri bozar.
CREATE TABLE IF NOT EXISTS audit_log (
    seq INTEGER PRIMARY KEY, ts TEXT NOT NULL, actor TEXT NOT NULL,
    action TEXT NOT NULL, payload TEXT NOT NULL,
    prev_hash TEXT NOT NULL, hash TEXT NOT NULL
);

-- Modelin girdisi: bizim faizimiz ile rakip ortalaması arasındaki fark ve yenileme oranı.
-- policy_rate: o hafta yürürlükte olan, yani haftadan önceki son politika faizi.
DROP VIEW IF EXISTS v_latest;
DROP VIEW IF EXISTS v_renewal_history;
CREATE VIEW v_renewal_history AS
WITH market AS (
    SELECT week, product_id, AVG(rate) AS market_rate, COUNT(*) AS bank_count
    FROM competitor_rates GROUP BY week, product_id
)
SELECT d.week, d.product_id, d.our_rate, m.market_rate, m.bank_count,
       d.our_rate - m.market_rate AS spread,
       d.renewed_mn / d.maturing_mn AS renewal_rate,
       (SELECT p.rate FROM policy_rates p WHERE p.effective_date <= d.week
        ORDER BY p.effective_date DESC LIMIT 1) AS policy_rate
FROM deposits d JOIN market m USING (week, product_id);

-- Her ürünün en son haftası.
CREATE VIEW v_latest AS
SELECT * FROM (
    SELECT h.*, ROW_NUMBER() OVER (PARTITION BY product_id ORDER BY week DESC) AS rn
    FROM v_renewal_history h
) WHERE rn = 1;
