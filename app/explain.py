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

from .language import LANGUAGES


MODEL_ID = "claude-opus-5-6"


class Claim(BaseModel):
    product_id: str | None  # genel cümlelerde None
    text: str
    fact_ids: list[str]


class Explanation(BaseModel):
    claims: list[Claim]


# --- Motor çıktısından "olgu" listesi -------------------------------------------------

def build_facts(result: dict, lang: str = "tr") -> dict[str, dict]:
    """Yapay zekanın kullanabileceği tek sayı kaynağı. Müşteri verisi içermez."""
    facts: dict[str, dict] = {}
    L = LANGUAGES[lang]
    own, words = L.labels, L.fact_labels

    def add(fact_id: str, label: str, value: float, unit: str) -> None:
        facts[fact_id] = {"label": label, "value": round(value, 4), "unit": unit}

    for line in result["lines"]:
        pid, name = line["product_id"], L.product(line["product_id"])
        add(f"{pid}.new_rate", f"{name} {own['new_rate']}", line["new_rate"], "%")
        add(f"{pid}.current_rate", f"{name} {own['current_rate']}", line["current_rate"], "%")
        add(f"{pid}.market_rate", f"{name} {own['market_rate']}", line["market_rate"], "%")
        add(f"{pid}.change", f"{name} {own['change']}", line["change_pp"], "puan")
        add(f"{pid}.renewal", f"{name} {own['renewal']}", line["renewal_pct"], "%")
        add(f"{pid}.nii", f"{name} {words['nii']}", line["nii_mn"], "mn TL")
    for key in ("total", "current_total"):
        add(f"{key}.renewal", f"{words[key]}: {words['total_renewal']}", result[key]["renewal_pct"], "%")
        add(f"{key}.nii", f"{words[key]}: {words['nii']}", result[key]["nii_mn"], "mn TL")
    for s in result["stress"]:
        if s["move_bp"]:
            side = "up" if s["move_bp"] > 0 else "down"
            add(f"stress_{side}.move", f"{words[side]}: {words['move']}", abs(s["move_bp"]) / 100, "puan")
            add(f"stress_{side}.renewal", f"{words[side]}: {words['stress_renewal']}", s["renewal_pct"], "%")
            add(f"stress_{side}.nii", f"{words[side]}: {words['stress_nii']}", s["nii_mn"], "mn TL")
    return facts


# --- Motorun cümleleri ----------------------------------------------------------------

def decision_sentence(x: dict, lang: str = "tr") -> str:
    return LANGUAGES[lang].decision(LANGUAGES[lang].product(x["product_id"]), x)


def total_sentence(result: dict, lang: str = "tr") -> str:
    return LANGUAGES[lang].total(result["total"], result["current_total"])


def risk_sentence(result: dict, lang: str = "tr") -> str:
    down = next(s for s in result["stress"] if s["move_bp"] < 0)
    up = next(s for s in result["stress"] if s["move_bp"] > 0)
    return LANGUAGES[lang].risk(down, up, bool(result["inputs"]["shock_bp"]))


# --- Doğrulayıcı ----------------------------------------------------------------------

def _matches(fact: dict, value: float, decimals: int, unit: str) -> bool:
    return fact["unit"] == unit and abs(value - fact["value"]) <= 0.5 * 10 ** -decimals + 1e-6


def verify(explanation: Explanation, facts: dict[str, dict], result: dict, lang: str = "tr") -> list[str]:
    """Hata listesi döndürür. Boş liste: metin gösterilebilir.

    Kararı, toplamı ve riski anlatan cümleler motordan gelir ve metinde aynen durmalıdır.
    Yapay zekanın bunlara eklediği yorum ayrıca denetlenir. Kurallar iki dilde aynıdır.
    """
    L, errors = LANGUAGES[lang], []
    lines = {line["product_id"]: line for line in result["lines"]}
    covered, general = set(), {"total": total_sentence(result, lang), "risk": risk_sentence(result, lang)}

    for i, claim in enumerate(explanation.claims, start=1):
        def fail(kind: str, *values: str) -> None:
            errors.append(L.errors["claim"].format(i) + L.errors[kind].format(*values))

        unknown = [f for f in claim.fact_ids if f not in facts]
        if unknown:
            fail("unknown_source", ", ".join(unknown))
        if claim.product_id is None:
            name, comment = "", claim.text
            for sentence in general.values():
                comment = comment.replace(sentence, "")
            if not claim.text.startswith(tuple(general.values())):
                fail("general")
        elif claim.product_id not in lines:
            fail("unknown_product", claim.product_id)
            continue
        else:
            covered.add(claim.product_id)
            name, sentence = L.product(claim.product_id), decision_sentence(lines[claim.product_id], lang)
            if any(f.split(".")[0] in lines and f.split(".")[0] != claim.product_id for f in claim.fact_ids):
                fail("other_product")
            if not claim.text.startswith(sentence):
                fail("decision", sentence)
                continue
            comment = claim.text.removeprefix(sentence)
        # Yorumda yalnızca ürünün kendi sayıları geçebilir; toplam ve stres sayıları hazır cümlelerde kalır.
        usable = {f: facts[f] for f in claim.fact_ids if f in facts and f.split(".")[0] == claim.product_id}

        for match in L.number_pattern.finditer(comment):
            percent, raw, suffix = match.groups()
            try:
                value, decimals = L.parse(raw)
            except ValueError:
                fail("unreadable", raw)
                continue
            unit = "%" if percent else L.units.get(suffix)
            shown = match.group(0).strip()
            if percent and suffix:  # "%34,50 puan": iki birim birden, hangisi olduğu belirsiz
                fail("unreadable", shown)
            elif unit is None:
                fail("no_unit", shown)
            elif unit == "gün":
                if not (" " + name).endswith(L.tenor.format(raw)):
                    fail("tenor", shown)
            else:
                hits = [L.labels[f.split(".")[1]] for f, x in usable.items() if _matches(x, value, decimals, unit)]
                if not hits:
                    fail("not_in_sources", shown)
                elif not re.search(rf"\b(?:{'|'.join(map(re.escape, hits))})\s*$", L.lower(comment[:match.start()])):
                    fail("label", shown, hits[0])
        if word := L.number_words.search(comment):
            fail("word_number", word.group(0))
        if word := L.forbidden.search(L.lower(comment)):
            fail("direction", word.group(0))

    if missing := [L.product(p) for p in lines if p not in covered]:
        errors.append(L.errors["missing"].format(", ".join(missing)))
    # Ürün kararı gibi bunlar da başta durur: öne eklenen "şunu dikkate alma" cümleyi yalanlayamasın.
    errors += [L.errors[kind] for kind, sentence in general.items()
               if not any(c.product_id is None and c.text.startswith(sentence) for c in explanation.claims)]
    return errors


# --- Metin üreticiler -----------------------------------------------------------------

class Provider(Protocol):
    name: str

    def generate(self, facts: dict, result: dict, feedback: list[str], lang: str = "tr") -> Explanation: ...


class TemplateProvider:
    """Kural tabanlı metin. Anahtar gerektirmez, yapay zeka başarısız olursa devreye girer."""
    name = "sablon"

    def generate(self, facts, result, feedback, lang="tr") -> Explanation:
        claims = [Claim(product_id=x["product_id"], text=f"{decision_sentence(x, lang)} {LANGUAGES[lang].context(x)}",
                        fact_ids=[f"{x['product_id']}.{f}" for f in ("change", "new_rate", "market_rate", "renewal")])
                  for x in result["lines"]]
        claims.append(Claim(product_id=None, text=total_sentence(result, lang),
                            fact_ids=["total.renewal", "total.nii", "current_total.renewal", "current_total.nii"]))
        claims.append(Claim(product_id=None, text=risk_sentence(result, lang),
                            fact_ids=["stress_down.move", "stress_down.nii", "stress_up.renewal"]))
        return Explanation(claims=claims)


class FaultyProvider:
    """Gösterim amaçlı: şablon metnine tipik yapay zeka hataları ekler. Gerçek model değildir."""
    name = "hatali_ornek"

    def generate(self, facts, result, feedback, lang="tr") -> Explanation:
        claims = TemplateProvider().generate(facts, result, [], lang).claims
        a, b = result["lines"][:2]
        # Rakip ortalaması 1 puan yanlış, ikinci ürünün yönü ters, risk cümlesi yok.
        claims[0].text = f"{decision_sentence(a, lang)} {LANGUAGES[lang].context({**a, 'market_rate': a['market_rate'] + 1})}"
        claims[1].text = f"{decision_sentence({**b, 'change_pp': -b['change_pp'] or 1.0}, lang)} {LANGUAGES[lang].context(b)}"
        return Explanation(claims=claims[:-1])


class ClaudeProvider:
    name = "claude"

    def __init__(self, client=None):
        if client is None:
            import anthropic
            client = anthropic.Anthropic(timeout=90, max_retries=1)
        self.client = client

    def generate(self, facts, result, feedback, lang="tr") -> Explanation:
        L = LANGUAGES[lang]
        key = L.payload
        payload = {
            key["products"]: [{"product_id": x["product_id"], key["name"]: L.product(x["product_id"])} for x in result["lines"]],
            key["target"]: result["inputs"], key["facts"]: facts,
            key["sentences"]: {**{x["product_id"]: decision_sentence(x, lang) for x in result["lines"]},
                               key["total"]: total_sentence(result, lang), "risk": risk_sentence(result, lang)},
        }
        if feedback:
            payload[key["feedback"]] = feedback
        response = self.client.beta.messages.parse(
            model=MODEL_ID, max_tokens=16000, system=L.prompt,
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


def explain(result: dict, provider: Provider, lang: str = "tr", max_attempts: int = 2) -> dict:
    """Üret, denetle, gerekirse hatayı söyleyip bir kez daha dene, olmazsa şablona dön."""
    facts = build_facts(result, lang)
    attempts, feedback = [], []
    for _ in range(max_attempts):
        try:
            draft = provider.generate(facts, result, feedback, lang)
            errors = verify(draft, facts, result, lang)
            text = [c.text for c in draft.claims]
        except Exception as err:  # ağ, kota, bozuk JSON: karar ekranı bunların hiçbirinde durmamalı
            draft, text, errors = None, [], [LANGUAGES[lang].errors["failed"].format(type(err).__name__)]
        attempts.append({"text": text, "errors": errors})
        if draft is not None and not errors:
            return {"provider": provider.name, "fallback": False, "claims": draft.model_dump()["claims"],
                    "attempts": attempts}
        feedback = errors
    safe = TemplateProvider().generate(facts, result, [], lang)
    if errors := verify(safe, facts, result, lang):
        raise RuntimeError(f"Şablon metni denetimden geçemedi: {errors}")
    return {"provider": "sablon", "fallback": True, "claims": safe.model_dump()["claims"], "attempts": attempts}
