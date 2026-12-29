"""Yapay zeka açıklaması ve doğrulayıcısı.

İş bölümü: faizi motor hesaplar, yapay zeka yalnızca sonucu cümleye döker.
Metin kullanıcıya gitmeden önce verify() her sayıyı motorun çıktısıyla karşılaştırır.
Kontrolden geçemeyen metin gösterilmez, yerine kural tabanlı şablon kullanılır.
"""
import json
import os
import re
from typing import Protocol

from pydantic import BaseModel


MODEL_ID = "claude-opus-5-6"


class Claim(BaseModel):
    product_id: str | None  # genel cümlelerde None
    text: str
    fact_ids: list[str]


class Explanation(BaseModel):
    claims: list[Claim]


# --- Motor çıktısından "olgu" listesi -------------------------------------------------

def build_facts(result: dict) -> dict[str, dict]:
    """Yapay zekanın kullanabileceği tek sayı kaynağı. Müşteri verisi içermez."""
    facts: dict[str, dict] = {}

    def add(fact_id: str, label: str, value: float, unit: str) -> None:
        facts[fact_id] = {"label": label, "value": round(value, 4), "unit": unit}

    for line in result["lines"]:
        pid, name = line["product_id"], line["name"]
        add(f"{pid}.new_rate", f"{name} önerilen faiz", line["new_rate"], "%")
        add(f"{pid}.current_rate", f"{name} mevcut faiz", line["current_rate"], "%")
        add(f"{pid}.market_rate", f"{name} rakip ortalaması", line["market_rate"], "%")
        add(f"{pid}.change", f"{name} faiz değişimi", line["change_pp"], "puan")
        add(f"{pid}.renewal", f"{name} beklenen yenileme", line["renewal_pct"], "%")
        add(f"{pid}.nii", f"{name} yıllık net faiz katkısı", line["nii_mn"], "mn TL")
    for key, label in (("total", "Öneri"), ("current_total", "Mevcut faizler")):
        add(f"{key}.renewal", f"{label}: toplam yenileme", result[key]["renewal_pct"], "%")
        add(f"{key}.nii", f"{label}: yıllık net faiz katkısı", result[key]["nii_mn"], "mn TL")
    for s in result["stress"]:
        if s["move_bp"]:
            side = "up" if s["move_bp"] > 0 else "down"
            word = "yükselirse" if s["move_bp"] > 0 else "düşerse"
            add(f"stress_{side}.move", f"Piyasa faizi {word}: hareket", abs(s["move_bp"]) / 100, "puan")
            add(f"stress_{side}.renewal", f"Piyasa faizi {word}: yenileme", s["renewal_pct"], "%")
            add(f"stress_{side}.nii", f"Piyasa faizi {word}: katkı", s["nii_mn"], "mn TL")
    return facts


# --- Doğrulayıcı ----------------------------------------------------------------------

NUMBER = re.compile(r"(%\s*)?([+\-−]?\d+(?:[.,]\d+)*)(?:\s*(puan|mn TL|gün))?")
NUMBER_WORDS = re.compile(
    r"\b(yüzde|iki|üç|dört|beş|altı|yedi|sekiz|dokuz|on|yirmi|otuz|kırk|elli|altmış|yetmiş|seksen|doksan"
    r"|yüz|bin|milyon|milyar|yarım|buçuk)\b", re.IGNORECASE)
# Yorum yön veremez, motorun sayısını yalanlayamaz: yön fiilleri, gereklilik ve olumsuzluk.
# Liste bütün ifadeleri kapsayamaz; asıl güvence, motorun cümlesinin hep başta aynen durmasıdır.
FORBIDDEN = re.compile(r"\b(?:artır|arttır|yüksel|indir|düşür|azalt|aşağı|yukarı|sabit (?:kal|tut)|gerek|değil|yanlış)"
                       r"|(?<!te)m(?:alı|eli)(?:dır|dir)?\b|m[ae]z\b")
# Yorumdaki sayının hemen önünde, atıf yapılan olgunun adı durmalı.
LABELS = {"new_rate": "önerilen faiz", "current_rate": "mevcut faiz", "market_rate": "rakip ortalaması",
          "change": "faiz değişimi", "renewal": "beklenen yenileme", "nii": "net faiz katkısı"}


def _lower(text: str) -> str:
    return text.replace("İ", "i").replace("I", "ı").lower()


def parse_number(raw: str) -> tuple[float, int]:
    """Türkçe yazımı okur: '2.865,1' -> (2865.1, 1 ondalık)."""
    raw = raw.replace("−", "-")
    if "," in raw or re.fullmatch(r"[+-]?\d{1,3}(\.\d{3})+", raw):
        raw = raw.replace(".", "").replace(",", ".")
    decimals = len(raw.split(".")[1]) if "." in raw else 0
    return float(raw), decimals


def _matches(fact: dict, value: float, decimals: int, unit: str) -> bool:
    return fact["unit"] == unit and abs(value - fact["value"]) <= 0.5 * 10 ** -decimals + 1e-6


def verify(explanation: Explanation, facts: dict[str, dict], result: dict) -> list[str]:
    """Hata listesi döndürür. Boş liste: metin gösterilebilir.

    Kararı, toplamı ve riski anlatan cümleler motordan gelir ve metinde aynen durmalıdır.
    Yapay zekanın bunlara eklediği yorum ayrıca denetlenir.
    """
    errors: list[str] = []
    lines = {line["product_id"]: line for line in result["lines"]}
    covered, general = set(), {"Toplam etki": total_sentence(result), "Risk senaryosu": risk_sentence(result)}

    for i, claim in enumerate(explanation.claims, start=1):
        unknown = [f for f in claim.fact_ids if f not in facts]
        if unknown:
            errors.append(f"{i}. cümle: olmayan kaynağa atıf ({', '.join(unknown)})")
        if claim.product_id is None:
            name, comment = "", claim.text
            for sentence in general.values():
                comment = comment.replace(sentence, "")
        elif claim.product_id not in lines:
            errors.append(f"{i}. cümle: tanımsız ürün '{claim.product_id}'")
            continue
        else:
            covered.add(claim.product_id)
            name, sentence = lines[claim.product_id]["name"], decision_sentence(lines[claim.product_id])
            if any(f.split(".")[0] in lines and f.split(".")[0] != claim.product_id for f in claim.fact_ids):
                errors.append(f"{i}. cümle: başka ürünün sayısına atıf yapıyor")
            if not claim.text.startswith(sentence):
                errors.append(f"{i}. cümle: motorun kararı aynen yazılmamış, beklenen: '{sentence}'")
                continue
            comment = claim.text.removeprefix(sentence)
        # Yorumda yalnızca ürünün kendi sayıları geçebilir; toplam ve stres sayıları hazır cümlelerde kalır.
        usable = {f: facts[f] for f in claim.fact_ids if f in facts and f.split(".")[0] == claim.product_id}

        for match in NUMBER.finditer(comment):
            percent, raw, suffix = match.groups()
            try:
                value, decimals = parse_number(raw)
            except ValueError:
                errors.append(f"{i}. cümle: okunamayan sayı '{raw}'")
                continue
            unit = "%" if percent else suffix
            shown = match.group(0).strip()
            if unit is None:
                errors.append(f"{i}. cümle: birimi olmayan sayı '{shown}'")
            elif unit == "gün":
                if f" {raw} gün" not in name:
                    errors.append(f"{i}. cümle: yanlış vade '{shown}'")
            else:
                hits = [LABELS[f.split(".")[1]] for f, x in usable.items() if _matches(x, value, decimals, unit)]
                if not hits:
                    errors.append(f"{i}. cümle: '{shown}' atıf yapılan kaynaklarda yok")
                elif not _lower(comment[:match.start()]).rstrip().endswith(tuple(hits)):
                    errors.append(f"{i}. cümle: '{shown}' sayısının hemen önünde '{hits[0]}' yazmalı")
        if word := NUMBER_WORDS.search(comment):
            errors.append(f"{i}. cümle: sayı yazıyla yazılmış ('{word.group(0)}'), denetlenemez")
        if word := FORBIDDEN.search(_lower(comment)):
            errors.append(f"{i}. cümle: yorumda yön veya olumsuzluk ifadesi var ('{word.group(0)}')")

    if missing := [lines[p]["name"] for p in lines if p not in covered]:
        errors.append(f"Anlatılmayan ürün: {', '.join(missing)}")
    text = " ".join(c.text for c in explanation.claims if c.product_id is None)
    errors += [f"{name} aynen yazılmamış" for name, sentence in general.items() if sentence not in text]
    return errors


# --- Metin üreticiler -----------------------------------------------------------------

class Provider(Protocol):
    name: str

    def generate(self, facts: dict, result: dict, feedback: list[str]) -> Explanation: ...


def _tr(value: float, decimals: int) -> str:
    return f"{value:,.{decimals}f}".translate(str.maketrans(",.", ".,"))


def decision_sentence(x: dict) -> str:
    change = x["change_pp"]
    if not change:
        return f"{x['name']} faizi %{_tr(x['new_rate'], 2)} seviyesinde sabit kalmalı."
    action = "artırılmalı" if change > 0 else "indirilmeli"
    return f"{x['name']} faizi {_tr(abs(change), 2)} puan {action} ve %{_tr(x['new_rate'], 2)} olmalı."


def total_sentence(result: dict) -> str:
    new, old = result["total"], result["current_total"]
    return (f"Öneriyle toplam yenileme %{_tr(new['renewal_pct'], 1)}, yıllık net faiz katkısı {_tr(new['nii_mn'], 1)} mn TL. "
            f"Mevcut faizlerle bu değerler %{_tr(old['renewal_pct'], 1)} ve {_tr(old['nii_mn'], 1)} mn TL.")


def risk_sentence(result: dict) -> str:
    down = next(s for s in result["stress"] if s["move_bp"] < 0)
    up = next(s for s in result["stress"] if s["move_bp"] > 0)
    start = "seçilen senaryodan sonra " if result["inputs"]["shock_bp"] else ""
    return (f"Risk: {start}piyasa faizi {_tr(abs(down['move_bp']) / 100, 0)} puan düşer ve faizlerimiz değişmezse katkı "
            f"{_tr(down['nii_mn'], 1)} mn TL olur. Aynı büyüklükte yükselişte yenileme %{_tr(up['renewal_pct'], 1)} olur.")


class TemplateProvider:
    """Kural tabanlı metin. Anahtar gerektirmez, yapay zeka başarısız olursa devreye girer."""
    name = "sablon"

    def generate(self, facts, result, feedback) -> Explanation:
        claims = [Claim(product_id=x["product_id"], text=(
            f"{decision_sentence(x)} Rakip ortalaması %{_tr(x['market_rate'], 2)}, beklenen yenileme %{_tr(x['renewal_pct'], 1)}."
        ), fact_ids=[f"{x['product_id']}.{f}" for f in ("change", "new_rate", "market_rate", "renewal")]) for x in result["lines"]]
        claims.append(Claim(product_id=None, text=total_sentence(result),
                            fact_ids=["total.renewal", "total.nii", "current_total.renewal", "current_total.nii"]))
        claims.append(Claim(product_id=None, text=risk_sentence(result),
                            fact_ids=["stress_down.move", "stress_down.nii", "stress_up.renewal"]))
        return Explanation(claims=claims)


class FaultyProvider:
    """Gösterim amaçlı: şablon metnine tipik yapay zeka hataları ekler. Gerçek model değildir."""
    name = "hatali_ornek"

    def generate(self, facts, result, feedback) -> Explanation:
        claims = TemplateProvider().generate(facts, result, []).claims
        first, second = claims[0], claims[1]
        rate = result["lines"][0]["market_rate"]
        first.text = first.text.replace(f"ortalaması %{_tr(rate, 2)}", f"ortalaması %{_tr(rate + 1, 2)}")
        swap = {"artırılmalı": "indirilmeli", "indirilmeli": "artırılmalı", "sabit kalmalı": "artırılmalı"}
        for old, new in swap.items():
            if old in second.text:
                second.text = second.text.replace(old, new)
                break
        return Explanation(claims=claims[:-1])  # risk cümlesini de atlar


SYSTEM_PROMPT = """Bir bankanın bilanço yönetimi ekibi için mevduat fiyatlama önerisini Türkçe açıklıyorsun.
Faizleri hesap motoru belirledi. Görevin gerekçeyi anlatmak; yeni öneri veya yeni sayı üretme.

Metnin otomatik denetlenir. Kurallar:
- Her ürün için product_id dolu, tam bir claim yaz. Claim, hazir_cumleler içindeki karar cümlesiyle aynen başlasın.
- Sonra product_id null olan iki claim yaz: biri hazır toplam cümlesini, biri hazır risk cümlesini aynen içersin.
- Hazır cümlenin ardına en fazla iki cümle yorum ekle. Yorumda yön fiili (artır, indir, düşür, yüksel, sabit kal), gereklilik ("-malı", "gerekir") ve olumsuzluk ("değil", "olamaz") kullanma.
- Genel claim'lerin yorumunda sayı kullanma. Ürün yorumunda yalnızca o ürünün olgularını kullan.
- Sayıyı rakamla ve birimiyle yaz: %34,50 / 1,25 puan / 60,4 mn TL. Ondalık ayırıcı virgül, eksi değer eksi işaretiyle.
- Sayının hemen önünde adı aynen dursun: önerilen faiz, mevcut faiz, rakip ortalaması, faiz değişimi, beklenen yenileme, net faiz katkısı.
- Hesap yapma. Fark veya oran gerekiyorsa ve olgularda yoksa yazma.
- Kullandığın her sayının olgu kimliğini fact_ids listesine ekle.
- Neden sonuç kur: rakip faizine göre konum, beklenen yenileme, katkı."""


class ClaudeProvider:
    name = "claude"

    def __init__(self, client=None):
        if client is None:
            import anthropic
            client = anthropic.Anthropic(timeout=90, max_retries=1)
        self.client = client

    def generate(self, facts, result, feedback) -> Explanation:
        payload = {
            "urunler": [{"product_id": x["product_id"], "ad": x["name"]} for x in result["lines"]],
            "hedef": result["inputs"], "olgular": facts,
            "hazir_cumleler": {**{x["product_id"]: decision_sentence(x) for x in result["lines"]},
                               "toplam": total_sentence(result), "risk": risk_sentence(result)},
        }
        if feedback:
            payload["onceki_denemenin_hatalari"] = feedback
        response = self.client.beta.messages.parse(
            model=MODEL_ID, max_tokens=16000, system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
            output_config={"effort": "medium"}, output_format=Explanation,
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",
        )
        if response.stop_reason != "end_turn" or response.parsed_output is None:
            raise RuntimeError(f"kullanılabilir çıktı yok: {response.stop_reason}")
        return response.parsed_output


def available_providers() -> dict[str, type]:
    providers: dict[str, type] = {"sablon": TemplateProvider, "hatali_ornek": FaultyProvider}
    if os.getenv("ANTHROPIC_API_KEY"):
        providers["claude"] = ClaudeProvider
    return providers


def explain(result: dict, provider: Provider, max_attempts: int = 2) -> dict:
    """Üret, denetle, gerekirse hatayı söyleyip bir kez daha dene, olmazsa şablona dön."""
    facts = build_facts(result)
    attempts, feedback = [], []
    for _ in range(max_attempts):
        try:
            draft = provider.generate(facts, result, feedback)
            errors = verify(draft, facts, result)
            text = [c.text for c in draft.claims]
        except Exception as err:  # ağ, kota, bozuk JSON: karar ekranı bunların hiçbirinde durmamalı
            draft, text, errors = None, [], [f"Metin üretilemedi: {type(err).__name__}"]
        attempts.append({"text": text, "errors": errors})
        if draft is not None and not errors:
            return {"provider": provider.name, "fallback": False, "claims": draft.model_dump()["claims"],
                    "attempts": attempts}
        feedback = errors
    safe = TemplateProvider().generate(facts, result, [])
    if errors := verify(safe, facts, result):
        raise RuntimeError(f"Şablon metni denetimden geçemedi: {errors}")
    return {"provider": "sablon", "fallback": True, "claims": safe.model_dump()["claims"], "attempts": attempts}
