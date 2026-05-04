from currency_resolver import resolve_currency


def test_exact_and_russian():
    cur, fuzzy = resolve_currency("Italy")
    assert cur == "EUR" and fuzzy is False
    cur2, f2 = resolve_currency("италия")
    assert cur2 == "EUR" and f2 is False


def test_fuzzy_match_on_misspell():
    cur, was_fuzzy = resolve_currency("Italyy", use_fuzzy=True, fuzzy_cutoff=0.6)
    assert cur == "EUR"
    assert was_fuzzy is True


def test_no_match():
    cur, fuzzy = resolve_currency("Narnia", use_fuzzy=False)
    assert cur is None and fuzzy is False
