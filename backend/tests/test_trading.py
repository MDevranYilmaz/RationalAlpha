"""
Tests for the paper trading engine.
Requires a running PostgreSQL/TimescaleDB instance with seeded data.
Uses pytest-asyncio with async test functions.
"""

import pytest
import uuid
from services.paper_trading import calculate_costs
from services.fundamental_analysis import dcf_valuation


# ── Unit tests (no DB required) ────────────────────────────────────────────────

class TestCommissionCalculation:
    def test_buy_commission(self):
        commission, bsmv = calculate_costs(100_000)
        assert commission == pytest.approx(188.0, rel=1e-4)
        assert bsmv == pytest.approx(9.4, rel=1e-4)

    def test_zero_trade(self):
        commission, bsmv = calculate_costs(0)
        assert commission == 0.0
        assert bsmv == 0.0

    def test_small_trade(self):
        commission, bsmv = calculate_costs(1000)
        assert commission == pytest.approx(1.88, rel=1e-4)

    def test_total_cost(self):
        commission, bsmv = calculate_costs(50_000)
        total_fees = commission + bsmv
        assert total_fees == pytest.approx(98.89, rel=1e-3)


class TestDCFValuation:
    def test_basic_dcf(self):
        result = dcf_valuation(
            free_cash_flows=[100_000_000, 110_000_000, 121_000_000],
            wacc=0.12,
            terminal_growth_rate=0.03,
            shares_outstanding=1_000_000_000,
        )
        assert result["intrinsic_value_per_share"] > 0
        assert result["enterprise_value"] > 0
        assert result["terminal_value"] > 0

    def test_wacc_must_exceed_growth(self):
        with pytest.raises(ValueError, match="WACC must be greater"):
            dcf_valuation(
                free_cash_flows=[100_000_000],
                wacc=0.03,
                terminal_growth_rate=0.05,
                shares_outstanding=1_000_000,
            )

    def test_empty_fcf_raises(self):
        with pytest.raises(ValueError):
            dcf_valuation(
                free_cash_flows=[],
                wacc=0.10,
                terminal_growth_rate=0.03,
                shares_outstanding=1_000_000,
            )

    def test_single_period(self):
        result = dcf_valuation(
            free_cash_flows=[50_000_000],
            wacc=0.10,
            terminal_growth_rate=0.02,
            shares_outstanding=500_000_000,
        )
        assert "intrinsic_value_per_share" in result
        assert result["pv_fcfs"] > 0


class TestSentimentScoring:
    def test_bullish_keywords(self):
        from nlp.sentiment import _lexicon_score, score_to_label
        score = _lexicon_score("Şirket bu çeyrekte rekor kâr açıkladı ve temettü dağıtımı yapacak")
        assert score > 0.0
        assert score_to_label(score) == "BULLISH"

    def test_bearish_keywords(self):
        from nlp.sentiment import _lexicon_score, score_to_label
        score = _lexicon_score("Şirket hakkında ciddi bir soruşturma başlatıldı, büyük zarar açıklandı")
        assert score < 0.0
        assert score_to_label(score) == "BEARISH"

    def test_neutral_text(self):
        from nlp.sentiment import _lexicon_score, score_to_label
        score = _lexicon_score("Yönetim kurulu toplantısı gerçekleştirildi")
        assert score_to_label(score) == "NEUTRAL"

    def test_empty_text(self):
        from nlp.sentiment import analyze
        result = analyze("")
        assert result.score == 0.0
        assert result.label == "NEUTRAL"


class TestEntityMatcher:
    def test_exact_match(self):
        from nlp.entity_matcher import match_entities
        matches = match_entities("Garanti BBVA bu yıl güçlü büyüme kaydetti")
        tickers = [m[0] for m in matches]
        assert "GARAN.IS" in tickers

    def test_abbreviation_match(self):
        from nlp.entity_matcher import match_entities
        matches = match_entities("THY yolcu sayısında rekor kırdı")
        tickers = [m[0] for m in matches]
        assert "THYAO.IS" in tickers

    def test_multiple_companies(self):
        from nlp.entity_matcher import match_entities
        matches = match_entities("Sabancı Holding ve Koç Holding anlaşma imzaladı")
        tickers = [m[0] for m in matches]
        assert "SAHOL.IS" in tickers
        assert "KCHOL.IS" in tickers

    def test_empty_text(self):
        from nlp.entity_matcher import match_entities
        matches = match_entities("")
        assert matches == []


class TestTechnicalAnalysis:
    def test_rsi_overbought(self):
        from services.technical_analysis import rsi_signal
        assert rsi_signal(75) < 0  # Bearish signal for overbought

    def test_rsi_oversold(self):
        from services.technical_analysis import rsi_signal
        assert rsi_signal(25) > 0  # Bullish signal for oversold

    def test_rsi_neutral(self):
        from services.technical_analysis import rsi_signal
        assert rsi_signal(50) == 0.0

    def test_sma_crossover_bullish(self):
        from services.technical_analysis import sma_crossover_signal
        assert sma_crossover_signal(150, 100) > 0  # Golden cross

    def test_sma_crossover_bearish(self):
        from services.technical_analysis import sma_crossover_signal
        assert sma_crossover_signal(90, 120) < 0  # Death cross
