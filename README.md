# Mevduat Fiyatlama Karar Destek

Vadesi dolan mevduat için bankanın hangi faizi vermesi gerektiğini öneren küçük bir karar destek sistemi. Likidite hedefini tutturan seçenekler içinden en yüksek net faiz katkısını bulur, gerekçesini yazar ve kararı onaya sunar.

**Veri sentetiktir.** Gerçek banka veya müşteri verisi içermez.

![Ekran](docs/ekran.png)

## Çözdüğü problem

Yüksek faiz verirsen mevduat kalır ama marj düşer. Düşük faiz verirsen marj artar ama para gider. Sistem şu soruyu yanıtlar: *Mevduatın en az %70'i yenilensin istiyorsam, hangi ürüne kaç faiz vermeliyim ve bu bana neye mal olur?*

## Mimari

```
CSV ──> ingest.py ──> SQLite ──> model.py ──> pricing.py ──> main.py (API) ──> dashboard
        doğrula       görünümler  yenileme     en iyi faiz        │
        karantina                 tahmini                         ├─ explain.py   metin üret + denetle
                                                                  └─ security.py  rol, onay, denetim kaydı
```

| Katman | Görevi | Tasarım kararı |
|---|---|---|
| Veri hattı | CSV'yi doğrular, yükler | Bozuk satır silinmez, sebebiyle karantinaya alınır. Yükleme tek işlemdir ve tekrarlanabilir. |
| SQL | Rakip ortalaması, faiz farkı, son hafta | Hesap `sql/schema.sql` içindeki görünümlerde, tek yerde durur. |
| Model | Faiz farkından yenileme oranını tahmin eder | İki katsayılı lojistik eğri. Karar verene sözle anlatılabilir. |
| Fiyatlama | Hedefi tutturan en kârlı faiz setini arar | Lagrange çarpanı. Çarpan aynı zamanda ek likiditenin bedelidir. |
| Yapay zeka | Sonucu cümleye döker | Faiz belirleyemez. Metni denetimden geçmezse gösterilmez. |
| Güvenlik | Kimlik, rol, onay | Hazırlayan onaylayamaz. Kayıtlar hash zinciriyle bağlıdır. |

## Yapay zeka çıktısı nasıl doğrulanıyor?

Model yalnızca motorun ürettiği olgu listesini görür ve her cümlede hangi olguyu kullandığını belirtir. `verify()` şunları kontrol eder:

- Her sayı, birimi ve işaretiyle atıf yapılan olguda var mı?
- Metindeki yön (artırılmalı, indirilmeli, sabit kalmalı) motorun kararıyla aynı mı?
- Bütün ürünler ve risk senaryosu anlatılmış mı?

Hata varsa model hatayı görüp bir kez daha dener. Yine geçemezse kural tabanlı şablon gösterilir. Ekrandaki "Hatalı örnek" seçeneği bu akışı bilerek bozuk bir metinle gösterir:

![Denetim](docs/denetim.png)

**Sınırı:** Denetim sayıları ve yönü kapsar. "Rakip agresif davranıyor" gibi sayısız bir yorumun doğruluğunu ölçemez. Son kararı bu yüzden insan verir.

## Çalıştırma

Python 3.11 veya üstü gerekir.

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m app.cli kur        # veriyi üretir, iki demo anahtarı yazdırır
uvicorn app.main:app         # http://127.0.0.1:8000, API belgesi: /docs
python -m pytest -q
```

Claude ile metin üretmek isteğe bağlıdır: sunucuyu başlatmadan önce `ANTHROPIC_API_KEY` tanımla. Tanımlı değilse şablon kullanılır. Claude seçildiğinde yalnızca ürün düzeyindeki toplam değerler API'ye gönderilir.

## Sonuçlar

Modele gösterilmeyen son 13 haftada yenileme tahmininin ortalama hatası ürüne göre 1,2 ile 2,6 puan. "Hep geçmiş ortalama" tahmininde hata 7,1 ile 21,6 puan. Veri modelle aynı formülden üretildiği için bu sonuç yöntemin doğru kurulduğunu gösterir, gerçek müşterideki başarısını göstermez.

Fiyatlama motoru testlerde dört ürünün bütün faiz birleşimleriyle karşılaştırılır; en iyi sonuçtan en fazla %1 geride kalabilir.

## Varsayımlar

Hepsi `app/config.py` içindedir.

| Değer | Durum |
|---|---|
| Politika faizi %36 | [TCMB'nin 10 Aralık 2026 kararı](https://www.qnbinvest.com.tr/investodak/qnbarastirma/tcmb-aralik-ayi-faiz-kararini-acikladi-politika-faizi-36da-sabit-tutuldu) |
| Zorunlu karşılık: 3 aya kadar %17, daha uzun %10 | [Basında yer alan tablo](https://www.milligazete.com.tr/zorunlu-karsilik-nedir-bankalar-neden-para-ayirir-mevduat-orani-kac-tcmb-bu-sistemi-nasil-yonetiyor) |
| Zorunlu karşılığa ödenen faiz %30, FTP vade farkları | Varsayım |
| Rakip faizleri, hacimler, müşteri duyarlılığı | Sentetik |

## Bilinen sınırlar

- Net katkı yıllıklandırılmıştır. Stopaj, sigorta primi ve operasyon maliyeti yoktur.
- Faizi biz belirlediğimiz için gerçek veride neden sonuç ilişkisi karışabilir. Canlıda küçük kontrollü fiyat denemeleri gerekir.
- Rakibin bizim fiyatımıza tepkisi modellenmez.
- Hash zinciri kayıtların ortasındaki değişikliği yakalar. Son kayıtların silinmesini veya zincirin baştan yazılmasını yakalamak için son özetin dışarıda saklanması gerekir.

Yapay zeka desteğiyle geliştirilmiştir.
