# Mevduat Fiyatlama Karar Destek

Vadesi dolan mevduat için bankanın hangi faizi vermesi gerektiğini öneren küçük bir karar destek sistemi. Likidite hedefini tutturan seçenekler içinde en yüksek net faiz katkısını arar, gerekçesini yazar ve kararı onaya sunar.

**Banka verisi sentetiktir.** Gerçek banka veya müşteri verisi içermez. Tek gerçek seri, TCMB'nin politika faizi kararlarıdır.

![Ekran](docs/ekran.png)

## Çözdüğü problem

Yüksek faiz verirsen mevduat kalır ama marj düşer. Düşük faiz verirsen marj artar ama para gider. Sistem şu soruyu yanıtlar: *Vadesi dolan mevduat tutarının en az %70'i yenilensin istiyorsam, hangi ürüne kaç faiz vermeliyim ve bu bana neye mal olur?*

## Mimari

```
CSV'ler ──> ingest.py ──> SQLite ──> model.py ──> pricing.py ──> main.py (API) ──> dashboard
        doğrula       görünümler  yenileme     en iyi faiz        │
        karantina                 tahmini                         ├─ explain.py   metin üret + denetle
                                                                  └─ security.py  rol, onay, denetim kaydı
```

| Katman | Görevi | Tasarım kararı |
|---|---|---|
| Veri hattı | CSV'yi doğrular, yükler | Bozuk satır silinmez, sebebiyle karantinaya alınır. Yükleme tek işlemdir ve tekrarlanabilir. Bir ürünün son hafta veya rakip verisi eksikse öneri üretilmez. TCMB dosyasında doğrulamadan geçmeyen tek satır bile yüklemeyi durdurur, çünkü atlanan bir karar eski faizin kullanılması demektir. |
| SQL | Rakip ortalaması, faiz farkı, son hafta | Hesap `sql/schema.sql` içindeki görünümlerde, tek yerde durur. |
| Model | Faiz farkından yenileme oranını tahmin eder | İki katsayılı lojistik eğri. Karar verene sözle anlatılabilir. |
| Fiyatlama | Hedefi tutturan en kârlı faiz setini arar | Lagrange çarpanı, ardından bir ve iki ürünlük iyileştirme. Çarpan ek likiditenin yaklaşık bedelini verir. |
| Yapay zeka | Sonucu cümleye döker | Faiz belirleyemez. Metni denetimden geçmezse gösterilmez. |
| Güvenlik | Kimlik, rol, onay | Hazırlayan onaylayamaz. Kayıtlar hash zinciriyle bağlıdır, öneriler bu kayıtla karşılaştırılır. |

## Yapay zeka çıktısı nasıl doğrulanıyor?

Kararı, toplam etkiyi ve riski anlatan cümleleri motor yazar. Yapay zeka bunları aynen korur ve ardına yorum ekler. `verify()` şunları kontrol eder:

- Motorun cümleleri metinde aynen duruyor mu, bütün ürünler ve risk senaryosu var mı?
- Yorumdaki her sayı, birimi ve işaretiyle atıf yapılan olguda var mı?
- Sayının hemen önünde kendi adı duruyor mu? Önerilen faiz, "rakip ortalaması" diye yazılamaz.
- Yorum yeni bir yön öneriyor veya motoru yalanlıyor mu? "Artır", "aşağı", "gerekir" ve "değil" gibi ifadeler yorumda geçemez.

Kurallar bilerek katıdır: doğru bir cümle farklı sözcüklerle yazıldığı için reddedilebilir. Yanlış cümleyi göstermektense şablona dönülür.

Hata varsa model hatayı görüp bir kez daha dener. Yine geçemezse kural tabanlı şablon gösterilir. Ekrandaki "Hatalı örnek" seçeneği bu akışı bilerek bozuk bir metinle gösterir:

![Denetim](docs/denetim.png)

**Sınırı:** Denetim sayıları, adlarını ve bilinen yön sözcüklerini kapsar. "Rakip agresif davranıyor" gibi sayısız bir yorumun doğruluğunu ölçemez. Son kararı bu yüzden insan verir.

## Çalıştırma

Python 3.11 veya üstü gerekir.

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m app.cli kur        # veriyi üretir, iki demo anahtarı yazdırır
uvicorn app.main:app         # http://127.0.0.1:8000, API belgesi: /docs
python -m app.cli degerlendir   # motoru son 13 haftada dener
python -m pytest -q
```

Claude ile metin üretmek isteğe bağlıdır: sunucuyu başlatmadan önce `ANTHROPIC_API_KEY` tanımla. Tanımlı değilse şablon kullanılır. Claude seçildiğinde yalnızca ürün düzeyindeki toplam değerler API'ye gönderilir.

## Sonuçlar

Modele gösterilmeyen son 13 haftada yenileme tahmininin ortalama hatası ürüne göre 1,2 ile 2,7 puan. "Hep geçmiş ortalama" tahmininde hata 7,0 ile 21,9 puan. Veri modelle aynı formülden üretildiği için bu sonuç yöntemin doğru kurulduğunu gösterir, gerçek müşterideki başarısını göstermez. O haftanın rakip faizi biliniyor sayılır.

Fiyatlama motoru testlerde dört ürünün bütün faiz birleşimleriyle karşılaştırılır; en iyi sonuçtan en fazla %1 geride kalabilir. Yöntem yaklaşıktır, her veri için en iyiyi garanti etmez.

Aynı 13 haftada motor, o günkü faizlerle aynı yenileme hedefini kullansaydı yıllık net katkı ortalama 7,9 mn TL daha yüksek olurdu. Hedef tahminle konur, fark ise sentetik verinin bilinen davranışıyla ölçülür: bu davranışa göre beklenen yenileme de 0,04 ile 0,20 puan daha yüksek çıkar. FTP her hafta, o gün yürürlükte olan TCMB politika faizinden hesaplanır. Geçmiş faizler rastgele üretildiği için bu, gerçek bir fiyatlama ekibine karşı kazanç anlamına gelmez.

## Varsayımlar

Politika faizi `external/tcmb_1_hafta_repo.csv` dosyasından, diğerleri `app/config.py` içinden gelir. Yıllık net faiz katkısı şöyle hesaplanır (z: zorunlu karşılık oranı):

`yenilenen tutar × [(1 − z) × FTP + z × zorunlu karşılığa ödenen faiz − mevduat faizi]`

| Değer | Durum |
|---|---|
| Politika faizi, son değer %36 (23.10.2026'dan beri) | [TCMB, 1 Hafta Repo tablosu](https://www.tcmb.gov.tr/wps/wcm/connect/TR/TCMB+TR/Main+Menu/Temel+Faaliyetler/Para+Politikasi/Merkez+Bankasi+Faiz+Oranlari/1+Hafta+Repo), 28 Aralık 2026'da alındı |
| Zorunlu karşılık: 3 aya kadar %17, daha uzun %10 | [Basında yer alan tablo](https://www.milligazete.com.tr/zorunlu-karsilik-nedir-bankalar-neden-para-ayirir-mevduat-orani-kac-tcmb-bu-sistemi-nasil-yonetiyor) |
| Zorunlu karşılığa ödenen faiz %30, FTP vade farkları | Varsayım |
| Rakip faizleri, hacimler, müşteri duyarlılığı | Sentetik |

## Bilinen sınırlar

- TCMB dosyası canlı bağlantı değildir. Yeni bir karardan sonra dosyaya satır eklenip `python -m app.cli yukle` çalıştırılmalıdır. Öneri, son mevduat haftasında yürürlükte olan faizi kullanır: yeni karar, mevduat verisi o tarihe ulaşınca yansır. Dosyaya hiç yazılmamış veya biçimi doğru ama değeri yanlış yazılmış bir karar fark edilmez.
- Net katkı yıllıklandırılmıştır. Stopaj, sigorta primi ve operasyon maliyeti yoktur.
- Faizi biz belirlediğimiz için gerçek veride neden sonuç ilişkisi karışabilir. Canlıda küçük kontrollü fiyat denemeleri gerekir.
- Rakibin bizim fiyatımıza tepkisi modellenmez.
- Hash zinciri kayıtların ortasındaki değişikliği yakalar. Son kayıtların silinmesini veya zincirin baştan yazılmasını yakalamak için son özetin dışarıda saklanması gerekir.
- Stres senaryosunda rakip faizi, FTP ve zorunlu karşılığa ödenen faiz aynı miktarda hareket eder.

Yapay zeka desteğiyle geliştirilmiştir. Kod ayrıca ikinci bir yapay zeka aracına inceletildi; her bulgu kabul edilmeden önce kodda denendi, düzeltmeler testle sabitlendi. Örnek: hedef ulaşılabilen sınıra eşitken yuvarlama farkı fiyat aramasını sonsuz döngüye sokuyordu.
