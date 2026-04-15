"""
Rational Alpha — Entity Matcher: Ticker Resolution

Maps raw Turkish company names / abbreviations in news text to BIST tickers.

Strategy:
1. Exact string lookup in ENTITY_MAP (O(1))
2. Partial substring check for longer company names
3. RapidFuzz fuzzy matching with similarity threshold 0.85

Returns a list of (ticker, confidence) tuples.
"""

from __future__ import annotations

import re
import structlog
from rapidfuzz import fuzz, process

logger = structlog.get_logger(__name__)

# ── Primary entity → ticker mapping ───────────────────────────────────────────
# Keys are canonical forms; multiple keys may map to the same ticker.
ENTITY_MAP: dict[str, str] = {
    # Banking
    "Akbank": "AKBNK.IS",
    "AKBNK": "AKBNK.IS",
    "Garanti": "GARAN.IS",
    "Garanti Bankası": "GARAN.IS",
    "Garanti BBVA": "GARAN.IS",
    "GARAN": "GARAN.IS",
    "İş Bankası": "ISCTR.IS",
    "Türkiye İş Bankası": "ISCTR.IS",
    "İşbank": "ISCTR.IS",
    "ISCTR": "ISCTR.IS",
    # Industry / Manufacturing
    "Arçelik": "ARCLK.IS",
    "ARCLK": "ARCLK.IS",
    "Aselsan": "ASELS.IS",
    "ASELS": "ASELS.IS",
    "BİM": "BIMAS.IS",
    "BIM": "BIMAS.IS",
    "BIMAS": "BIMAS.IS",
    "Doğan Holding": "DOHOL.IS",
    "Doğan": "DOHOL.IS",
    "DOHOL": "DOHOL.IS",
    "Emlak Konut": "EKGYO.IS",
    "EKGYO": "EKGYO.IS",
    "Ereğli": "EREGL.IS",
    "Erdemir": "EREGL.IS",
    "EREGL": "EREGL.IS",
    "Ford Otomotiv": "FROTO.IS",
    "Ford Otosan": "FROTO.IS",
    "FROTO": "FROTO.IS",
    "Gübre Fabrikaları": "GUBRF.IS",
    "Gübresan": "GUBRF.IS",
    "GUBRF": "GUBRF.IS",
    "Hektaş": "HEKTS.IS",
    "HEKTS": "HEKTS.IS",
    "Koç Holding": "KCHOL.IS",
    "Koç": "KCHOL.IS",
    "KCHOL": "KCHOL.IS",
    "Koza Anadolu": "KOZAA.IS",
    "KOZAA": "KOZAA.IS",
    "Koza Altın": "KOZAL.IS",
    "KOZAL": "KOZAL.IS",
    "Kardemir": "KRDMD.IS",
    "KRDMD": "KRDMD.IS",
    "Migros": "MGROS.IS",
    "MGROS": "MGROS.IS",
    "Odaş": "ODAS.IS",
    "ODAS": "ODAS.IS",
    "Oyak Çimento": "OYAKC.IS",
    "OYAKC": "OYAKC.IS",
    "Petkim": "PETKM.IS",
    "PETKM": "PETKM.IS",
    "Pegasus": "PGSUS.IS",
    "PGSUS": "PGSUS.IS",
    "Sabancı": "SAHOL.IS",
    "Sabancı Holding": "SAHOL.IS",
    "SAHOL": "SAHOL.IS",
    "SASA": "SASA.IS",
    "Şişecam": "SISE.IS",
    "Türkiye Şişe": "SISE.IS",
    "SISE": "SISE.IS",
    "Şok": "SOKM.IS",
    "Şok Marketler": "SOKM.IS",
    "SOKM": "SOKM.IS",
    "TAV": "TAVHL.IS",
    "TAV Havalimanları": "TAVHL.IS",
    "TAVHL": "TAVHL.IS",
    "Turkcell": "TCELL.IS",
    "TCELL": "TCELL.IS",
    "THY": "THYAO.IS",
    "Türk Hava Yolları": "THYAO.IS",
    "Turkish Airlines": "THYAO.IS",
    "THYAO": "THYAO.IS",
    "Tofaş": "TOASO.IS",
    "TOASO": "TOASO.IS",
    "Tüpraş": "TUPRS.IS",
    "TUPRS": "TUPRS.IS",
}

# Reverse lookup: ticker → canonical display name
TICKER_TO_NAME: dict[str, str] = {
    "AKBNK.IS": "Akbank",
    "ARCLK.IS": "Arçelik",
    "ASELS.IS": "Aselsan",
    "BIMAS.IS": "BİM",
    "DOHOL.IS": "Doğan Holding",
    "EKGYO.IS": "Emlak Konut",
    "EREGL.IS": "Ereğli",
    "FROTO.IS": "Ford Otomotiv",
    "GARAN.IS": "Garanti BBVA",
    "GUBRF.IS": "Gübre Fabrikaları",
    "HEKTS.IS": "Hektaş",
    "ISCTR.IS": "İş Bankası",
    "KCHOL.IS": "Koç Holding",
    "KOZAA.IS": "Koza Anadolu",
    "KOZAL.IS": "Koza Altın",
    "KRDMD.IS": "Kardemir",
    "MGROS.IS": "Migros",
    "ODAS.IS":  "Odaş",
    "OYAKC.IS": "Oyak Çimento",
    "PETKM.IS": "Petkim",
    "PGSUS.IS": "Pegasus",
    "SAHOL.IS": "Sabancı Holding",
    "SASA.IS":  "SASA",
    "SISE.IS":  "Şişecam",
    "SOKM.IS":  "Şok",
    "TAVHL.IS": "TAV",
    "TCELL.IS": "Turkcell",
    "THYAO.IS": "Türk Hava Yolları",
    "TOASO.IS": "Tofaş",
    "TUPRS.IS": "Tüpraş",
}

# All canonical entity names for fuzzy matching
_ALL_ENTITIES: list[str] = list(ENTITY_MAP.keys())

FUZZY_THRESHOLD = 85  # RapidFuzz score threshold (0-100)


def match_entities(text: str) -> list[tuple[str, float]]:
    """
    Extract BIST tickers from a raw text string.

    Returns:
        List of (ticker, confidence) tuples, deduplicated by ticker.
        Confidence: 1.0 = exact match, 0.85–0.99 = fuzzy match.
    """
    if not text:
        return []

    results: dict[str, float] = {}  # ticker → best confidence

    # 1. Exact / substring match (case-sensitive first, then case-insensitive)
    for entity, ticker in ENTITY_MAP.items():
        if entity in text:
            results[ticker] = max(results.get(ticker, 0.0), 1.0)

    # 2. Fuzzy match on tokenized words (skip if exact matches found)
    # Split on whitespace and punctuation to get candidate n-grams
    tokens = re.split(r"[\s\,\.\;\:\!\?\(\)\"\']+", text)
    candidates = set()
    for n in range(1, 4):  # unigrams, bigrams, trigrams
        for i in range(len(tokens) - n + 1):
            phrase = " ".join(tokens[i : i + n]).strip()
            if len(phrase) >= 3:
                candidates.add(phrase)

    for candidate in candidates:
        matches = process.extractOne(
            candidate,
            _ALL_ENTITIES,
            scorer=fuzz.WRatio,
            score_cutoff=FUZZY_THRESHOLD,
        )
        if matches:
            matched_entity, score, _ = matches
            ticker = ENTITY_MAP[matched_entity]
            confidence = score / 100.0
            results[ticker] = max(results.get(ticker, 0.0), confidence)

    matched = [(ticker, conf) for ticker, conf in results.items()]
    logger.debug(
        "Entity matcher result",
        text_preview=text[:80],
        matches=[(t, round(c, 2)) for t, c in matched],
    )
    return matched
