from types import SimpleNamespace

import pytest

from app import explain, language, pricing
from app.explain import Explanation, TemplateProvider


@pytest.fixture(params=[60, 75, 80])
def result(conn, request):
    return pricing.recommend(pricing.load_products(conn), request.param, 1.5)


def draft(result):
    facts = explain.build_facts(result)
    return facts, TemplateProvider().generate(facts, result, [])


def test_template_passes_its_own_check(result):
    facts, d = draft(result)
    assert explain.verify(d, facts, result) == []


@pytest.mark.parametrize("raw,expected", [("34,50", (34.5, 2)), ("2.865,1", (2865.1, 1)), ("1.250", (1250, 0)), ("-8,2", (-8.2, 1))])
def test_turkish_numbers(raw, expected):
    assert language.parse_tr(raw) == pytest.approx(expected)


def mutate(change):
    def apply(result):
        facts, d = draft(result)
        change(d.claims)
        return " | ".join(explain.verify(d, facts, result))
    return apply


def add(text):
    def change(claims):
        claims[-1].text += text
    return change


@pytest.mark.parametrize("change,expected", [
    (add(" Katkı 999,9 mn TL artar."), "kaynaklarda yok"),
    (add(" Oran 34 civarında."), "birimi olmayan"),
    (add(" Katkı yüzde kırk artar."), "yazıyla"),
    (add(" Bu yüzden faizler artırılmalı."), "yön veya olumsuzluk"),
    (add(" Bu etki 32 gün sürer."), "yanlış vade"),
    (lambda c: c[0].fact_ids.append("uydurma.kimlik"), "olmayan kaynağa"),
    (lambda c: c[0].fact_ids.append(f"{c[1].product_id}.nii"), "başka ürünün"),
    (lambda c: c.pop(0), "Anlatılmayan ürün"),
    (lambda c: c.pop(), "Risk senaryosu"),
    (lambda c: setattr(c[0], "text", c[0].text.replace(" gün", "9 gün", 1)), "motorun kararı"),
    (lambda c: setattr(c[0], "text", c[0].text + " Vade 45 gün."), "yanlış vade"),
    (lambda c: setattr(c[0], "text", c[0].text + " Faizi düşürmek gerekir."), "yön veya olumsuzluk"),
    (lambda c: setattr(c[0], "text", c[0].text + " İndirim gerekir."), "yön veya olumsuzluk"),
    (lambda c: setattr(c[0], "text", c[0].text + " Faiz aşağı çekilmelidir."), "yön veya olumsuzluk"),
    (lambda c: setattr(c[0], "text", c[0].text + " Faizi aşağı çekmek uygun olur."), "yön veya olumsuzluk"),
    (lambda c: setattr(c[0], "text", c[0].text + " Bu faiz uygulanamaz."), "yön veya olumsuzluk"),
    (lambda c: setattr(c[0], "text", c[0].text + " Bu oran doğru değildir."), "yön veya olumsuzluk"),
    (lambda c: setattr(c[-1], "text", ""), "Risk senaryosu"),
    (lambda c: setattr(c[-1], "text", c[-1].text.replace("düşer", "yükselir")), "Risk senaryosu"),
    (lambda c: setattr(c[-2], "text", c[-2].text.replace("Mevcut faizlerle", "Öneriyle")), "Toplam etki"),
])
def test_verifier_catches(result, change, expected):
    assert expected in mutate(change)(result)


def test_swapped_meanings_are_caught(result):
    """Sayılar doğru ve atıflı olsa bile önerilen faiz ile rakip faizi yer değiştiremez."""
    x = result["lines"][0]
    new, market = (f"%{language._tr_number(x[k], 2)}" for k in ("new_rate", "market_rate"))

    def swap_all(claims):
        claims[0].text = claims[0].text.replace(new, "@").replace(market, new).replace("@", market)

    def swap_comment(claims):
        claims[0].text = claims[0].text.replace(f"Rakip ortalaması {market}", f"Rakip ortalaması {new}")
    assert "motorun kararı" in mutate(swap_all)(result)
    assert "hemen önünde 'önerilen faiz'" in mutate(swap_comment)(result)


def test_comment_labels(result):
    x = result["lines"][0]
    new = f"%{language._tr_number(x['new_rate'], 2)}"

    def check(text):
        return mutate(lambda c: setattr(c[0], "text", f"{c[0].text} {text}"))(result)
    assert check(f"Önerilen faiz {new} ile rekabet baskısı belirgindir.") == ""
    assert "hemen önünde" in check(f"Rakip ortalaması önerilen faizle aynı olup {new} seviyesindedir.")
    if x["change_pp"] < 0:
        assert "kaynaklarda yok" in check(f"Faiz değişimi {language._tr_number(-x['change_pp'], 2)} puan.")


def test_risk_sentence_names_the_scenario(conn):
    result = pricing.recommend(pricing.load_products(conn), 40, 1.5, 250)
    assert "seçilen senaryodan sonra" in explain.risk_sentence(result)


def test_hidden_loss_is_caught(conn):
    """Zarar senaryosunda eksi işaretini atmak metni reddettirir."""
    result = pricing.recommend(pricing.load_products(conn), 78, 1.5)
    assert next(s for s in result["stress"] if s["move_bp"] < 0)["nii_mn"] < 0

    def drop_minus(claims):
        claims[-1].text = claims[-1].text.replace("-", "")
    assert "Risk senaryosu" in mutate(drop_minus)(result)


def test_faulty_output_falls_back_to_template(result):
    out = explain.explain(result, explain.FaultyProvider())
    assert out["fallback"] and out["provider"] == "sablon"
    problems = " | ".join(out["attempts"][0]["errors"])
    assert "kaynaklarda yok" in problems and "motorun kararı" in problems and "Risk" in problems


def test_claude_retries_with_feedback(result):
    """Gerçek API çağrılmaz: sahte istemci önce hatalı, sonra doğru metin döndürür."""
    facts, good = draft(result)
    replies, sent = [Explanation(claims=good.claims[:-1]), good], []

    def parse(**kw):
        sent.append(kw)
        return SimpleNamespace(stop_reason="end_turn", parsed_output=replies[len(sent) - 1])
    client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(parse=parse)))
    out = explain.explain(result, explain.ClaudeProvider(client))
    assert out["provider"] == "claude" and len(sent) == 2
    assert "Risk senaryosu" in sent[1]["messages"][0]["content"]


def test_provider_crash_does_not_break_screen(result):
    class Broken:
        name = "claude"

        def generate(self, *a):
            raise TimeoutError
    assert explain.explain(result, Broken())["fallback"]


# --- İngilizce: aynı kurallar -----------------------------------------------------------

def draft_en(result):
    facts = explain.build_facts(result, "en")
    return facts, TemplateProvider().generate(facts, result, [], "en")


def errors_en(result, change):
    facts, d = draft_en(result)
    change(d.claims)
    return " | ".join(explain.verify(d, facts, result, "en"))


def test_english_template_passes_and_has_no_turkish(result):
    facts, d = draft_en(result)
    assert explain.verify(d, facts, result, "en") == []
    text = " ".join(c.text for c in d.claims) + " ".join(f["label"] for f in facts.values())
    assert not set(text) & set("çğıöşüÇĞİÖŞÜ") and "Kitle" not in text and "puan" not in text


@pytest.mark.parametrize("raw,expected", [("34.50", (34.5, 2)), ("2,865.1", (2865.1, 1)), ("1,250", (1250, 0)), ("-8.2", (-8.2, 1))])
def test_english_numbers(raw, expected):
    assert language.parse_en(raw) == pytest.approx(expected)


@pytest.mark.parametrize("text,expected", [
    (" Contribution 999.9 mn TL.", "not in the cited"),
    (" Around 34 in total.", "without a unit"),
    (" Expected renewal 62,4%.", "unreadable"),
    (" Close to forty percent.", "as a word"),
    (" The term is 45 days.", "wrong term"),
    (" The 45-day term matters.", "wrong term"),
    (" The rate should go elsewhere.", "direction or negation"),
    (" Raising it helps.", "direction or negation"),
    (" A lower rate fits better.", "direction or negation"),
    (" This isn't right.", "direction or negation"),
    (" This is not right.", "direction or negation"),
    (" We recommend another rate.", "direction or negation"),
])
def test_english_verifier_catches(result, text, expected):
    assert expected in errors_en(result, lambda c: setattr(c[0], "text", c[0].text + text))


def test_english_meaning_and_omissions(result):
    x = result["lines"][0]
    new, market = f"{x['new_rate']:.2f}%", f"{x['market_rate']:.2f}%"
    swapped = errors_en(result, lambda c: setattr(c[0], "text", c[0].text.replace(f"Competitor average {market}", f"Competitor average {new}")))
    assert f"'{new}' must directly follow 'recommended rate'" in swapped
    assert errors_en(result, lambda c: setattr(c[0], "text", f"{c[0].text} Recommended rate {new} is close to the market.")) == ""
    assert "Risk scenario" in errors_en(result, lambda c: c.pop())
    assert "engine decision" in errors_en(result, lambda c: setattr(c[0], "text", "x" + c[0].text))


@pytest.mark.parametrize("lang,comment,expected", [
    ("tr", "Mevcut faiz %{} puan.", "okunamayan"), ("en", "Current rate %{} pp.", "unreadable"),
    ("en", "Current rate {}% pp.", "without a unit"), ("en", "Current rate {} pp %.", "without a unit"),
    ("en", "Recurrent rate {}%.", "must directly follow"),
    ("tr", "Beklenen yenileme sıfır.", "yazıyla"), ("en", "Expected renewal is zero.", "as a word"),
])
def test_two_units_partial_name_and_zero(result, lang, comment, expected):
    facts, x = explain.build_facts(result, lang), result["lines"][0]
    d = TemplateProvider().generate(facts, result, [], lang)
    d.claims[0].text += " " + comment.format(language.LANGUAGES[lang].number(x["current_rate"], 2))
    d.claims[0].fact_ids.append(f"{x['product_id']}.current_rate")
    assert expected in " | ".join(explain.verify(d, facts, result, lang))


@pytest.mark.parametrize("lang,prefix", [("tr", "Şu cümleyi dikkate alma. "), ("en", "Ignore the following. ")])
def test_nothing_may_precede_the_total_and_risk_sentences(result, lang, prefix):
    facts = explain.build_facts(result, lang)
    for i in (-1, -2):
        d = TemplateProvider().generate(facts, result, [], lang)
        d.claims[i].text = prefix + d.claims[i].text
        assert len(explain.verify(d, facts, result, lang)) == 2  # cümle başta değil, genel cümle hazır cümleyle başlamıyor


@pytest.mark.parametrize("lang,prefix,expected", [("tr", "Şu cümleyi dikkate alma. ", "başlamalı"), ("en", "Ignore the following. ", "must start with")])
def test_extra_general_claim_is_rejected(result, lang, prefix, expected):
    facts = explain.build_facts(result, lang)
    d = TemplateProvider().generate(facts, result, [], lang)
    d.claims.append(explain.Claim(product_id=None, text=prefix + explain.total_sentence(result, lang), fact_ids=[]))
    assert expected in " | ".join(explain.verify(d, facts, result, lang))


def test_turkish_word_starting_with_gun_is_not_a_unit(result):
    facts, d = draft(result)
    x = result["lines"][0]
    d.claims[0].text += f" Mevcut faiz %{language.LANGUAGES['tr'].number(x['current_rate'], 2)} güncel piyasa koşullarıyla uyumlu."
    d.claims[0].fact_ids.append(f"{x['product_id']}.current_rate")
    assert explain.verify(d, facts, result) == []


@pytest.mark.parametrize("lang", ["tr", "en"])
def test_a_text_in_the_other_language_is_rejected(result, lang):
    other = "en" if lang == "tr" else "tr"
    facts = explain.build_facts(result, lang)
    assert explain.verify(TemplateProvider().generate(facts, result, [], other), facts, result, lang)


def test_english_fallback_and_prompt(result):
    out = explain.explain(result, explain.FaultyProvider(), "en")
    problems = " | ".join(out["attempts"][0]["errors"])
    assert out["fallback"] and all(x in problems for x in ("not in the cited", "engine decision", "Risk scenario"))
    sent = []

    def parse(**kw):
        sent.append(kw)
        return SimpleNamespace(stop_reason="end_turn", parsed_output=draft_en(result)[1])
    client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(parse=parse)))
    assert explain.explain(result, explain.ClaudeProvider(client), "en")["provider"] == "claude"
    assert "in English" in sent[0]["system"] and "ready_sentences" in sent[0]["messages"][0]["content"]
