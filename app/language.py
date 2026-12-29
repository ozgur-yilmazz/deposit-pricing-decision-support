"""Gerekçe metninin dile bağlı her şeyi: sayı yazımı, motorun cümleleri, denetim kuralları, istem.

Denetimin kendisi explain.verify() içindedir ve iki dilde aynıdır. Yalnızca buradaki kurallar değişir.
"""
import re
from dataclasses import dataclass, field
from typing import Callable

from . import config


def _group(value: float, decimals: int) -> str:
    return f"{value:,.{decimals}f}"


def _tr_number(value: float, decimals: int) -> str:
    return _group(value, decimals).translate(str.maketrans(",.", ".,"))


def _parse(raw: str, thousand: str, point: str) -> tuple[float, int]:
    raw = raw.replace("−", "-")
    if point in raw or re.fullmatch(rf"[+-]?\d{{1,3}}(\{thousand}\d{{3}})+", raw):
        raw = raw.replace(thousand, "").replace(point, ".")
    decimals = len(raw.split(".")[1]) if "." in raw else 0
    return float(raw), decimals


def parse_tr(raw: str) -> tuple[float, int]:
    """'2.865,1' -> (2865.1, 1 ondalık)."""
    return _parse(raw, ".", ",")


def parse_en(raw: str) -> tuple[float, int]:
    """'2,865.1' -> (2865.1, 1). Virgül yalnızca binlik ayırıcıdır: '34,50' okunmaz."""
    if not re.fullmatch(r"[+\-−]?(\d+|\d{1,3}(,\d{3})+)(\.\d+)?", raw):
        raise ValueError(raw)
    return _parse(raw, ",", ".")


# --- Motorun cümleleri ------------------------------------------------------------------

def _tr_decision(name: str, x: dict) -> str:
    n, change = _tr_number, x["change_pp"]
    if not change:
        return f"{name} faizi %{n(x['new_rate'], 2)} seviyesinde sabit kalmalı."
    action = "artırılmalı" if change > 0 else "indirilmeli"
    return f"{name} faizi {n(abs(change), 2)} puan {action} ve %{n(x['new_rate'], 2)} olmalı."


def _en_decision(name: str, x: dict) -> str:
    n, change = _group, x["change_pp"]
    if not change:
        return f"The {name} rate should stay at {n(x['new_rate'], 2)}%."
    action = "raised" if change > 0 else "cut"
    return f"The {name} rate should be {action} by {n(abs(change), 2)} pp to {n(x['new_rate'], 2)}%."


def _tr_context(x: dict) -> str:
    return f"Rakip ortalaması %{_tr_number(x['market_rate'], 2)}, beklenen yenileme %{_tr_number(x['renewal_pct'], 1)}."


def _en_context(x: dict) -> str:
    return f"Competitor average {_group(x['market_rate'], 2)}%, expected renewal {_group(x['renewal_pct'], 1)}%."


def _tr_total(new: dict, old: dict) -> str:
    n = _tr_number
    return (f"Öneriyle toplam yenileme %{n(new['renewal_pct'], 1)}, yıllık net faiz katkısı {n(new['nii_mn'], 1)} mn TL. "
            f"Mevcut faizlerle bu değerler %{n(old['renewal_pct'], 1)} ve {n(old['nii_mn'], 1)} mn TL.")


def _en_total(new: dict, old: dict) -> str:
    n = _group
    return (f"With the recommendation, total renewal is {n(new['renewal_pct'], 1)}% and annual net interest contribution is "
            f"{n(new['nii_mn'], 1)} mn TL. With current rates these are {n(old['renewal_pct'], 1)}% and {n(old['nii_mn'], 1)} mn TL.")


def _tr_risk(down: dict, up: dict, shocked: bool) -> str:
    n, start = _tr_number, "seçilen senaryodan sonra " if shocked else ""
    return (f"Risk: {start}piyasa faizi {n(abs(down['move_bp']) / 100, 0)} puan düşer ve faizlerimiz değişmezse katkı "
            f"{n(down['nii_mn'], 1)} mn TL olur. Aynı büyüklükte yükselişte yenileme %{n(up['renewal_pct'], 1)} olur.")


def _en_risk(down: dict, up: dict, shocked: bool) -> str:
    n, start = _group, "after the selected scenario, " if shocked else ""
    return (f"Risk: {start}if market rates fall by {n(abs(down['move_bp']) / 100, 0)} pp and our rates do not change, contribution is "
            f"{n(down['nii_mn'], 1)} mn TL. If they rise by the same amount, renewal is {n(up['renewal_pct'], 1)}%.")


# --- Dil paketleri ----------------------------------------------------------------------

@dataclass(frozen=True)
class Language:
    number: Callable[[float, int], str]
    parse: Callable[[str], tuple[float, int]]
    lower: Callable[[str], str]
    product: Callable[[str], str]            # ürün kimliği -> metindeki adı
    decision: Callable[[str, dict], str]
    context: Callable[[dict], str]
    total: Callable[[dict, dict], str]
    risk: Callable[[dict, dict, bool], str]
    number_pattern: re.Pattern               # gruplar: önek %, sayı, birim (art arda iki birim tanınmaz, reddedilir)
    units: dict[str, str]                    # metindeki birim -> olgunun birimi ("gün" vadedir)
    tenor: str                               # ürün adında vadenin yazılışı
    number_words: re.Pattern
    # Yorum yön veremez, motorun sayısını yalanlayamaz: yön fiilleri, gereklilik ve olumsuzluk.
    # Liste bütün ifadeleri kapsayamaz; asıl güvence, motorun cümlesinin hep başta aynen durmasıdır.
    forbidden: re.Pattern
    # Yorumdaki sayının hemen önünde, atıf yapılan olgunun adı durmalı.
    labels: dict[str, str]
    fact_labels: dict[str, str]
    errors: dict[str, str]
    payload: dict[str, str]
    prompt: str = field(repr=False)


_TR_PROMPT = """Bir bankanın bilanço yönetimi ekibi için mevduat fiyatlama önerisini Türkçe açıklıyorsun.
Faizleri hesap motoru belirledi. Görevin gerekçeyi anlatmak; yeni öneri veya yeni sayı üretme.

Metnin otomatik denetlenir. Kurallar:
- Her ürün için product_id dolu, tam bir claim yaz. Claim, hazir_cumleler içindeki karar cümlesiyle aynen başlasın.
- Sonra product_id null olan iki claim yaz: biri hazır toplam cümlesiyle, biri hazır risk cümlesiyle aynen başlasın.
- Hazır cümlenin ardına en fazla iki cümle yorum ekle. Yorumda yön fiili (artır, indir, düşür, yüksel, sabit kal), gereklilik ("-malı", "gerekir") ve olumsuzluk ("değil", "olamaz") kullanma.
- Genel claim'lerin yorumunda sayı kullanma. Ürün yorumunda yalnızca o ürünün olgularını kullan.
- Sayıyı rakamla ve birimiyle yaz: %34,50 / 1,25 puan / 60,4 mn TL. Ondalık ayırıcı virgül, eksi değer eksi işaretiyle.
- Sayının hemen önünde adı aynen dursun: önerilen faiz, mevcut faiz, rakip ortalaması, faiz değişimi, beklenen yenileme, net faiz katkısı.
- Hesap yapma. Fark veya oran gerekiyorsa ve olgularda yoksa yazma.
- Kullandığın her sayının olgu kimliğini fact_ids listesine ekle.
- Neden sonuç kur: rakip faizine göre konum, beklenen yenileme, katkı."""

_EN_PROMPT = """You explain a deposit pricing recommendation in English to a bank's balance sheet management team.
The calculation engine set the rates. Your job is to explain the reasoning; do not produce new recommendations or new numbers.

Your text is checked automatically. Rules:
- Write exactly one claim with product_id filled in for each product. It must start with that product's decision sentence from ready_sentences, copied verbatim.
- Then write two claims with product_id null: one must start with the ready total sentence copied verbatim, the other with the ready risk sentence copied verbatim.
- After a ready sentence, add at most two sentences of comment. In comments do not use direction words (raise, cut, increase, lower, hold), obligation (should, must, need) or negation (not, never, no).
- Use no numbers in the comments of the general claims. In a product comment use only that product's facts.
- Write numbers as digits with their unit: 34.50% / 1.25 pp / 60.4 mn TL. The decimal separator is a point; negative values carry a minus sign.
- The name must stand directly before the number: recommended rate, current rate, competitor average, rate change, expected renewal, net interest contribution. Example: "expected renewal 62.4%".
- Do not calculate. If a difference or ratio is not in the facts, leave it out.
- Add the fact id of every number you use to fact_ids.
- Give cause and effect: position against competitors, expected renewal, contribution."""

LANGUAGES = {
    "tr": Language(
        number=_tr_number, parse=parse_tr,
        lower=lambda s: s.replace("İ", "i").replace("I", "ı").lower(),
        product=lambda pid: config.PRODUCTS[pid]["name"],
        decision=_tr_decision, context=_tr_context, total=_tr_total, risk=_tr_risk,
        number_pattern=re.compile(r"(%\s*)?([+\-−]?\d+(?:[.,]\d+)*)(?:\s*((?:puan|mn TL|gün(?=\b|lük))(?:\s*(?:puan|mn TL|gün)\b)*))?"),
        units={"puan": "puan", "mn TL": "mn TL", "gün": "gün"}, tenor=" {} gün",
        number_words=re.compile(
            r"\b(yüzde|sıfır|iki|üç|dört|beş|altı|yedi|sekiz|dokuz|on|yirmi|otuz|kırk|elli|altmış|yetmiş|seksen|doksan"
            r"|yüz|bin|milyon|milyar|yarım|buçuk)\b", re.IGNORECASE),
        forbidden=re.compile(r"\b(?:artır|arttır|yüksel|indir|düşür|azalt|aşağı|yukarı|sabit (?:kal|tut)|gerek|değil|yanlış)"
                             r"|(?<!te)m(?:alı|eli)(?:dır|dir)?\b|m[ae]z\b"),
        labels={"new_rate": "önerilen faiz", "current_rate": "mevcut faiz", "market_rate": "rakip ortalaması",
                "change": "faiz değişimi", "renewal": "beklenen yenileme", "nii": "net faiz katkısı"},
        fact_labels={"nii": "yıllık net faiz katkısı", "total": "Öneri", "current_total": "Mevcut faizler",
                     "total_renewal": "toplam yenileme", "up": "Piyasa faizi yükselirse", "down": "Piyasa faizi düşerse",
                     "move": "hareket", "stress_renewal": "yenileme", "stress_nii": "katkı"},
        errors={"claim": "{}. cümle: ", "unknown_source": "olmayan kaynağa atıf ({})", "unknown_product": "tanımsız ürün '{}'",
                "other_product": "başka ürünün sayısına atıf yapıyor", "decision": "motorun kararı aynen yazılmamış, beklenen: '{}'",
                "unreadable": "okunamayan sayı '{}'", "no_unit": "birimi olmayan sayı '{}'", "general": "genel cümle hazır toplam veya risk cümlesiyle başlamalı", "tenor": "yanlış vade '{}'",
                "not_in_sources": "'{}' atıf yapılan kaynaklarda yok", "label": "'{}' sayısının hemen önünde '{}' yazmalı",
                "word_number": "sayı yazıyla yazılmış ('{}'), denetlenemez",
                "direction": "yorumda yön veya olumsuzluk ifadesi var ('{}')", "missing": "Anlatılmayan ürün: {}",
                "total": "Toplam etki aynen ve başta yazılmamış", "risk": "Risk senaryosu aynen ve başta yazılmamış", "failed": "Metin üretilemedi: {}"},
        payload={"products": "urunler", "name": "ad", "target": "hedef", "facts": "olgular", "sentences": "hazir_cumleler",
                 "total": "toplam", "feedback": "onceki_denemenin_hatalari"},
        prompt=_TR_PROMPT),
    "en": Language(
        number=_group, parse=parse_en, lower=str.lower,
        product=lambda pid: f"{config.SEGMENTS_EN[config.PRODUCTS[pid]['segment']]} {config.PRODUCTS[pid]['tenor']}-day",
        decision=_en_decision, context=_en_context, total=_en_total, risk=_en_risk,
        number_pattern=re.compile(r"(%\s*)?([+\-−]?\d+(?:[.,]\d+)*)(?:\s*((?:%|pp\b|mn TL\b|-days?\b|days?\b)(?:\s*(?:%|(?:pp|mn TL|days?)\b))*))?"),
        units={"%": "%", "pp": "puan", "mn TL": "mn TL", "-day": "gün", "-days": "gün", "day": "gün", "days": "gün"}, tenor=" {}-day",
        number_words=re.compile(
            r"\b(per ?cent|percentage|zero|nil|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|\w+teen|twenty|thirty|forty|fifty"
            r"|sixty|seventy|eighty|ninety|hundreds?|thousands?|millions?|billions?|half|halve[sd]?|quarter|third|double[sd]?|twice"
            r"|triple[sd]?|dozens?)\b", re.IGNORECASE),
        forbidden=re.compile(
            r"\b(?:increas|decreas|rais|reduc|lift|hik|trim|boost|climb|declin|hold|held|keep|kept|unchanged|adjust|recommend(?!ed rate)|suggest"
            r"|should|must|need|ought|requir|incorrect|wrong|cannot)|n['’]t\b"
            r"|\b(?:higher|lower(?:s|ed|ing)?|cuts?|cutting|rises?|rising|rose|falls?|falling|fell|drops?|dropp(?:ed|ing)|up|down|upwards?|downwards?"
            r"|stay(?:s|ed)?|not|no|never|nor|neither|without|false|untrue|has to|have to)\b"),
        labels={"new_rate": "recommended rate", "current_rate": "current rate", "market_rate": "competitor average",
                "change": "rate change", "renewal": "expected renewal", "nii": "net interest contribution"},
        fact_labels={"nii": "annual net interest contribution", "total": "Recommendation", "current_total": "Current rates",
                     "total_renewal": "total renewal", "up": "If market rates rise", "down": "If market rates fall",
                     "move": "move", "stress_renewal": "renewal", "stress_nii": "contribution"},
        errors={"claim": "Sentence {}: ", "unknown_source": "cites a source that does not exist ({})", "unknown_product": "unknown product '{}'",
                "other_product": "cites another product's number", "decision": "engine decision is not verbatim, expected: '{}'",
                "unreadable": "unreadable number '{}'", "no_unit": "number without a unit '{}'", "general": "a general sentence must start with the ready total or risk sentence", "tenor": "wrong term '{}'",
                "not_in_sources": "'{}' is not in the cited sources", "label": "'{}' must directly follow '{}'",
                "word_number": "number written as a word ('{}') cannot be checked",
                "direction": "comment contains a direction or negation ('{}')", "missing": "Product not covered: {}",
                "total": "Total effect is not verbatim at the start", "risk": "Risk scenario is not verbatim at the start", "failed": "Text could not be generated: {}"},
        payload={"products": "products", "name": "name", "target": "target", "facts": "facts", "sentences": "ready_sentences",
                 "total": "total", "feedback": "errors_in_previous_attempt"},
        prompt=_EN_PROMPT),
}
