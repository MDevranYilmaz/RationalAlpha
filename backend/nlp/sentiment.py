"""
Rational Alpha — NLP Sentiment Pipeline

Two-tier design:
  1. Lexicon-based fallback (always available, zero dependencies)
     — Turkish financial keyword scoring → float in [-1, +1]
  2. BERTurk inference (when fine-tuned weights are present in nlp/model/)
     — Fine-tuned dbmdz/bert-base-turkish-cased classification head

Label mapping:
  score ≥ +0.33  → BULLISH
  score ≤ -0.33  → BEARISH
  otherwise       → NEUTRAL
"""

from __future__ import annotations

import os
import re
import unicodedata
from pathlib import Path
from typing import NamedTuple

import structlog

logger = structlog.get_logger(__name__)

MODEL_DIR = Path(__file__).parent / "model"

# ── Sentiment label thresholds ─────────────────────────────────────────────────
BULLISH_THRESHOLD = 0.33
BEARISH_THRESHOLD = -0.33


class SentimentResult(NamedTuple):
    score: float          # continuous [-1.0, +1.0]
    label: str            # BULLISH | NEUTRAL | BEARISH
    method: str           # "lexicon" | "berturk"


def score_to_label(score: float) -> str:
    if score >= BULLISH_THRESHOLD:
        return "BULLISH"
    if score <= BEARISH_THRESHOLD:
        return "BEARISH"
    return "NEUTRAL"


# ── Turkish financial lexicon ──────────────────────────────────────────────────
# Keyword → weight  (positive = bullish signal, negative = bearish signal)
BULLISH_KEYWORDS: dict[str, float] = {
    # Revenue / profit
    "kâr": 0.8, "kar": 0.8, "kazanç": 0.7, "gelir artış": 0.9,
    "net kâr": 0.9, "brüt kâr": 0.8, "rekor": 0.8, "rekor kâr": 1.0,
    "büyüme": 0.6, "artış": 0.5, "yükseliş": 0.6, "güçlü": 0.5,
    # Corporate actions
    "temettü": 0.8, "temettü dağıtımı": 0.9, "kâr payı": 0.8,
    "hisse geri alım": 0.7, "geri alım": 0.6,
    "birleşme": 0.5, "satın alma": 0.5, "iş birliği": 0.5,
    "ortaklık": 0.5, "anlaşma": 0.5, "sözleşme": 0.4,
    "ihracat artış": 0.7, "pazar payı": 0.5,
    # Analyst / rating
    "al": 0.3, "güçlü al": 0.7, "hedef fiyat artış": 0.6,
    "yükselt": 0.5, "pozitif": 0.5, "iyimser": 0.5,
    # Market
    "yükseldi": 0.6, "arttı": 0.5, "rekor seviye": 0.8,
}

BEARISH_KEYWORDS: dict[str, float] = {
    # Loss / decline
    "zarar": -0.8, "kayıp": -0.7, "düşüş": -0.6, "gerileme": -0.6,
    "net zarar": -0.9, "operasyonel zarar": -0.8,
    "gelir azalış": -0.7, "kötü": -0.5, "zayıf": -0.5,
    # Legal / regulatory
    "dava": -0.6, "ihlal": -0.7, "ceza": -0.7, "para cezası": -0.8,
    "soruşturma": -0.7, "iflas": -1.0, "konkordato": -1.0,
    "haciz": -0.8, "yaptırım": -0.7, "kapatma": -0.8,
    # Analyst / rating
    "sat": -0.3, "güçlü sat": -0.7, "hedef fiyat indirim": -0.6,
    "indir": -0.5, "negatif": -0.5, "kötümser": -0.5,
    # Market
    "düştü": -0.6, "azaldı": -0.5, "dipte": -0.6,
}


def _normalize_text(text: str) -> str:
    """Lowercase, normalize Turkish chars, remove HTML tags."""
    # Remove HTML
    text = re.sub(r"<[^>]+>", " ", text)
    # Lowercase
    text = text.lower()
    # Normalize unicode (but keep Turkish characters)
    text = unicodedata.normalize("NFC", text)
    # Collapse whitespace
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _lexicon_score(text: str) -> float:
    """
    Score text using weighted keyword matching.
    Returns a clamped float in [-1.0, +1.0].
    """
    normalized = _normalize_text(text)
    score = 0.0
    hit_count = 0

    for keyword, weight in {**BULLISH_KEYWORDS, **BEARISH_KEYWORDS}.items():
        if keyword in normalized:
            score += weight
            hit_count += 1

    if hit_count == 0:
        return 0.0

    # Average and clamp
    avg = score / hit_count
    return max(-1.0, min(1.0, avg))


# ── BERTurk inference (lazy-loaded) ───────────────────────────────────────────
_berturk_pipeline = None
_model_loaded = False


def _try_load_berturk() -> bool:
    """
    Attempt to load fine-tuned BERTurk model from nlp/model/.
    Returns True if successful.
    """
    global _berturk_pipeline, _model_loaded

    if _model_loaded:
        return _berturk_pipeline is not None

    weights_path = MODEL_DIR / "pytorch_model.bin"
    config_path = MODEL_DIR / "config.json"

    if not (weights_path.exists() and config_path.exists()):
        logger.info(
            "BERTurk model weights not found — using lexicon fallback",
            model_dir=str(MODEL_DIR),
        )
        _model_loaded = True
        return False

    try:
        from transformers import pipeline as hf_pipeline  # noqa: PLC0415

        _berturk_pipeline = hf_pipeline(
            "text-classification",
            model=str(MODEL_DIR),
            tokenizer=str(MODEL_DIR),
            device=-1,  # CPU; set to 0 for GPU
            return_all_scores=False,
        )
        logger.info("BERTurk sentiment pipeline loaded", model_dir=str(MODEL_DIR))
        _model_loaded = True
        return True
    except Exception as exc:
        logger.warning("Failed to load BERTurk pipeline", error=str(exc))
        _model_loaded = True
        return False


# Label map from model output labels to normalized labels
BERTURK_LABEL_MAP = {
    "LABEL_0": "BEARISH",
    "LABEL_1": "NEUTRAL",
    "LABEL_2": "BULLISH",
    "bearish": "BEARISH",
    "neutral": "NEUTRAL",
    "bullish": "BULLISH",
}

BERTURK_SCORE_MAP = {
    "BEARISH": -0.75,
    "NEUTRAL": 0.0,
    "BULLISH": 0.75,
}


def _berturk_score(text: str) -> SentimentResult | None:
    """Run BERTurk inference. Returns None if model unavailable."""
    if not _try_load_berturk() or _berturk_pipeline is None:
        return None

    try:
        # Truncate to model max length
        truncated = text[:512]
        result = _berturk_pipeline(truncated)[0]
        raw_label = result["label"].upper()
        label = BERTURK_LABEL_MAP.get(raw_label, "NEUTRAL")
        confidence = result["score"]  # 0.5–1.0 from softmax

        # Map to continuous score, weighted by confidence
        base_score = BERTURK_SCORE_MAP[label]
        score = base_score * confidence * 2  # scale by confidence
        score = max(-1.0, min(1.0, score))

        return SentimentResult(score=score, label=label, method="berturk")
    except Exception as exc:
        logger.warning("BERTurk inference failed", error=str(exc))
        return None


# ── Public API ─────────────────────────────────────────────────────────────────
def analyze(text: str) -> SentimentResult:
    """
    Analyze sentiment of a Turkish financial text.

    Tries BERTurk first; falls back to lexicon if unavailable.
    """
    if not text or not text.strip():
        return SentimentResult(score=0.0, label="NEUTRAL", method="lexicon")

    # Try BERTurk (will be fast after first load due to lazy-init caching)
    bert_result = _berturk_score(text)
    if bert_result is not None:
        return bert_result

    # Lexicon fallback
    score = _lexicon_score(text)
    label = score_to_label(score)
    return SentimentResult(score=round(score, 3), label=label, method="lexicon")


def analyze_batch(texts: list[str]) -> list[SentimentResult]:
    """Analyze a list of texts, returning one result per text."""
    return [analyze(t) for t in texts]
