from engine_v2.facts import validate_text

def _rules(text):
    return {v.rule for v in validate_text(text)}

def test_generic_blanket_packaging_blocked():
    for bad in ("Shop Purity Beans jars today.",
                "Comment LINK for jar details.",
                "Comment LINK for tin details."):
        assert "fact_contradiction" in _rules(bad), bad

def test_mixed_packaging_wording_allowed():
    good = ("Ultra Blend, Prima and Purica come in premium tins. "
            "Bold and Purista stay in lead-free glass jars.")
    assert validate_text(good) == []

def test_price_must_match_named_sku_and_size():
    assert "unverified_price" in _rules("Purica 100g is ₹229.")
    assert "unverified_price" in _rules("Ultra Blend 100g tin is ₹229.")
    assert validate_text("Ultra Blend 100g tin is ₹319.") == []
    assert validate_text("Purica tall tin 100g is ₹599.") == []
