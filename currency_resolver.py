from difflib import get_close_matches
from typing import Optional, Tuple
import logging

logger = logging.getLogger(__name__)

# Expanded mappings for demonstration (not exhaustive).
# Keys are lower-cased country names and common local names.
COUNTRIES = {
    "russia": "RUB",
    "russian federation": "RUB",
    "россия": "RUB",
    "italy": "EUR",
    "италия": "EUR",
    "china": "CNY",
    "китай": "CNY",
    "usa": "USD",
    "united states": "USD",
    "united states of america": "USD",
    "сша": "USD",
    "japan": "JPY",
    "япония": "JPY",
    "united kingdom": "GBP",
    "uk": "GBP",
    "great britain": "GBP",
    "великобритания": "GBP",
    "germany": "EUR",
    "германия": "EUR",
    "france": "EUR",
    "франция": "EUR",
    "spain": "EUR",
    "españa": "EUR",
    "польша": "PLN",
    "poland": "PLN",
    "switzerland": "CHF",
    "швейцария": "CHF",
    "sweden": "SEK",
    "швеция": "SEK",
    "norway": "NOK",
    "норвегия": "NOK",
    "denmark": "DKK",
    "дания": "DKK",
    "canada": "CAD",
    "канада": "CAD",
    "australia": "AUD",
    "австралия": "AUD",
    "south korea": "KRW",
    "korea": "KRW",
    "republic of korea": "KRW",
}

# Russian synonyms common mapping
RUSSIAN_SYNONYMS = {
    "соединенные штаты": "usa",
    "сша": "usa",
    "великобритания": "united kingdom",
    "британия": "united kingdom",
}

# Optional mapping alpha2 -> currency for use with pycountry fallback
ALPHA2_TO_CURRENCY = {
    "RU": "RUB",
    "IT": "EUR",
    "CN": "CNY",
    "US": "USD",
    "JP": "JPY",
    "GB": "GBP",
    "DE": "EUR",
    "FR": "EUR",
    "ES": "EUR",
    "PL": "PLN",
    "CH": "CHF",
    "SE": "SEK",
    "NO": "NOK",
    "DK": "DKK",
    "CA": "CAD",
    "AU": "AUD",
    "KR": "KRW",
}

# try optional pycountry (not required)
try:
    import pycountry  # type: ignore

    _HAS_PYCOUNTRY = True
except Exception:
    _HAS_PYCOUNTRY = False


def resolve_currency(country_input: str, use_fuzzy: bool = False, fuzzy_cutoff: float = 0.85, use_pycountry: bool = False) -> Tuple[Optional[str], bool]:
    """
    Resolve currency code by free-form country name.

    Returns (currency_code_or_None, was_fuzzy_flag)

    :param use_fuzzy: enable fuzzy matching via difflib.get_close_matches
    :param fuzzy_cutoff: similarity cutoff for fuzzy matching (0..1)
    :param use_pycountry: if True and pycountry is installed, attempt to normalize name via pycountry
    """
    if not country_input:
        return None, False
    key = country_input.strip().lower()

    # try exact mapping first
    if key in COUNTRIES:
        return COUNTRIES[key], False

    # russian synonyms mapping
    if key in RUSSIAN_SYNONYMS:
        mapped = RUSSIAN_SYNONYMS[key]
        return COUNTRIES.get(mapped, None), False

    # 2-3 letter currency code directly
    if len(key) <= 3 and key.upper() in set(COUNTRIES.values()):
        return key.upper(), False

    # optional pycountry normalization
    if use_pycountry and _HAS_PYCOUNTRY:
        try:
            # attempt to find by name
            country = pycountry.countries.lookup(country_input)
            # try alpha2 -> currency mapping
            cur = ALPHA2_TO_CURRENCY.get(country.alpha_2)
            if cur:
                return cur, False
            # fallback to normalized name lookup
            norm = country.name.lower()
            if norm in COUNTRIES:
                return COUNTRIES[norm], False
        except LookupError:
            # not found via pycountry
            pass
        except Exception:
            logger.exception("pycountry error while resolving '%s'", country_input)

    # fuzzy match
    if use_fuzzy:
        candidates = get_close_matches(key, list(COUNTRIES.keys()), n=1, cutoff=fuzzy_cutoff)
        if candidates:
            matched = candidates[0]
            logger.warning("Fuzzy matched '%s' -> '%s'", country_input, matched)
            return COUNTRIES.get(matched), True

    return None, False
