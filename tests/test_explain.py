from types import SimpleNamespace

import pytest

from app import explain, pricing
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
    assert explain.parse_number(raw) == pytest.approx(expected)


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
    (add(" Bu yüzden faizler artırılmalı."), "ürün belirtmeden"),
    (lambda c: c[0].fact_ids.append("uydurma.kimlik"), "olmayan kaynağa"),
    (lambda c: c[0].fact_ids.append(f"{c[1].product_id}.nii"), "başka ürünün"),
    (lambda c: c.pop(0), "Anlatılmayan ürün"),
    (lambda c: c.pop(), "Risk senaryosu"),
    (lambda c: setattr(c[0], "text", c[0].text.replace(" gün", "9 gün", 1)), "yanlış vade"),
])
def test_verifier_catches(result, change, expected):
    assert expected in mutate(change)(result)


def test_hidden_loss_is_caught(conn):
    """Zarar senaryosunda eksi işaretini atmak metni reddettirir."""
    result = pricing.recommend(pricing.load_products(conn), 78, 1.5)
    assert next(s for s in result["stress"] if s["move_bp"] < 0)["nii_mn"] < 0

    def drop_minus(claims):
        claims[-1].text = claims[-1].text.replace("-", "")
    assert "kaynaklarda yok" in mutate(drop_minus)(result)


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
