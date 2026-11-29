"""Unit tests for Kurdish/Arabic numeral normalization, text formatting, and smart calculator parser."""

from __future__ import annotations

import pytest

from bot.handlers.admin import parse_updateall_payload
from bot.services.calculator import parse_and_calculate, parse_quick_input
from bot.utils.text import (
    condition_label_ku,
    direction_indicator,
    format_number,
    format_price,
    normalize_digits,
    parse_positive_number,
)


class TestDigitNormalizationAndFormatting:
    def test_normalize_kurdish_and_arabic_digits(self) -> None:
        # Central Kurdish / Arabic-Indic digits (٠-٩)
        assert normalize_digits("١٥٠٢٥٠") == "150250"
        # Eastern Arabic / Persian digits (۰-۹)
        assert normalize_digits("۱۲۳۴۵۶۷۸۹۰") == "1234567890"
        # Mixed text with Kurdish decimal separator and comma
        assert normalize_digits("٢٫٥ مسقاڵ عەیارە ٢١") == "2.5 مسقاڵ عەیارە 21"
        assert normalize_digits("١٥٠،٥٠٠ دینار") == "150,500 دینار"

    def test_parse_positive_number(self) -> None:
        assert parse_positive_number("150,250") == 150250.0
        assert parse_positive_number("١٥٠،٥٠٠") == 150500.0
        assert parse_positive_number("  ٢٫٥  ") == 2.5
        assert parse_positive_number("152000 دینار") == 152000.0
        assert parse_positive_number("$2,650.75") == 2650.75
        assert parse_positive_number("0") is None
        assert parse_positive_number("-100") is None
        assert parse_positive_number("abc") is None
        assert parse_positive_number("") is None

    def test_format_price_and_number(self) -> None:
        assert format_price(150250, "IQD") == "150,250 دینار"
        assert format_price(2650, "USD") == "$2,650"
        assert format_price(2650.5, "USD") == "$2,650.50"
        assert format_number(1000000) == "1,000,000"
        assert format_number(2.5, decimals=2) == "2.50"

    def test_direction_indicator_and_condition_labels(self) -> None:
        assert direction_indicator(151000, 150500) == "🟢 ▲"
        assert direction_indicator(150000, 150500) == "🔴 ▼"
        assert direction_indicator(150500, 150500) == "⚪️ ➖"
        assert "گەیشتە" in condition_label_ku(">=")
        assert "دابەزی" in condition_label_ku("<=")


class TestSmartQuickInputParser:
    @pytest.mark.parametrize(
        "raw_text,expected_kind,expected_code,expected_amount,expected_mode",
        [
            ("250 usd", "currency", "USD_100", 250.0, "foreign_to_iqd"),
            ("$250", "currency", "USD_100", 250.0, "foreign_to_iqd"),
            ("٣٠٠ دۆلار", "currency", "USD_100", 300.0, "foreign_to_iqd"),
            ("٢ وەرەقە", "currency", "USD_100", 200.0, "foreign_to_iqd"),
            ("150000 iqd", "currency", "USD_100", 150000.0, "iqd_to_foreign"),
            ("١٥٠,٠٠٠ دینار", "currency", "USD_100", 150000.0, "iqd_to_foreign"),
            ("200 eur", "currency", "EUR_100", 200.0, "foreign_to_iqd"),
            ("١٠٠ یۆرۆ", "currency", "EUR_100", 100.0, "foreign_to_iqd"),
            ("100 gbp", "currency", "GBP_100", 100.0, "foreign_to_iqd"),
            ("٥٠ پاوەند", "currency", "GBP_100", 50.0, "foreign_to_iqd"),
            ("500 try", "currency", "TRY_100", 500.0, "foreign_to_iqd"),
            ("١٠٠٠ لیرە", "currency", "TRY_100", 1000.0, "foreign_to_iqd"),
            ("500k toman", "currency", "TOMAN_100K", 500000.0, "foreign_to_iqd"),
            ("٥٠٠ هەزار تمەن", "currency", "TOMAN_100K", 500000.0, "foreign_to_iqd"),
            ("500 sar", "currency", "SAR_100", 500.0, "foreign_to_iqd"),
            ("١٠٠ ڕیاڵی سعودی", "currency", "SAR_100", 100.0, "foreign_to_iqd"),
            ("200 aed", "currency", "AED_100", 200.0, "foreign_to_iqd"),
            ("١٠٠ درهەم", "currency", "AED_100", 100.0, "foreign_to_iqd"),
            ("50 jod", "currency", "JOD_100", 50.0, "foreign_to_iqd"),
            ("١٠٠ دیناری کوێتی", "currency", "KWD_100", 100.0, "foreign_to_iqd"),
            ("300 qar", "currency", "QAR_100", 300.0, "foreign_to_iqd"),
            ("1000 sek", "currency", "SEK_100", 1000.0, "foreign_to_iqd"),
            ("500 nok", "currency", "NOK_100", 500.0, "foreign_to_iqd"),
            ("100 chf", "currency", "CHF_100", 100.0, "foreign_to_iqd"),
            ("200 cad", "currency", "CAD_100", 200.0, "foreign_to_iqd"),
            ("150 aud", "currency", "AUD_100", 150.0, "foreign_to_iqd"),
            ("1000000 لیرەی سووری", "currency", "SYP_1M", 1000000.0, "foreign_to_iqd"),
            ("2.5 21k", "gold", "GOLD_21K", 2.5, "mithqal"),
            ("٥ مسقاڵ ٢١", "gold", "GOLD_21K", 5.0, "mithqal"),
            ("٢ مسقاڵ زێڕی عەیارە ١٨", "gold", "GOLD_18K", 2.0, "mithqal"),
            ("3 mithqal 24k", "gold", "GOLD_24K", 3.0, "mithqal"),
            ("١٠ گرام ٢١", "gold", "GOLD_21K", 10.0, "gram"),
            ("15g 18k", "gold", "GOLD_18K", 15.0, "gram"),
            ("2 oz", "gold", "XAU_OZ", 2.0, "ounce"),
            ("١٫٥ ئۆنسە", "gold", "XAU_OZ", 1.5, "ounce"),
        ],
    )
    def test_parse_quick_input_valid_patterns(
        self,
        raw_text: str,
        expected_kind: str,
        expected_code: str,
        expected_amount: float,
        expected_mode: str,
    ) -> None:
        intent = parse_quick_input(raw_text)
        assert intent is not None, f"Failed to parse: {raw_text}"
        assert intent.kind == expected_kind
        assert intent.asset_code == expected_code
        assert intent.amount == pytest.approx(expected_amount)
        assert intent.unit_or_mode == expected_mode

    def test_parse_quick_input_rejects_non_calculator_text(self) -> None:
        assert parse_quick_input("سڵاو چۆنیت") is None
        assert parse_quick_input("/start") is None
        assert parse_quick_input("12345") is None
        assert parse_quick_input("") is None

    def test_parse_and_calculate_end_to_end(self) -> None:
        prices = {
            "USD_100": 150000.0,  # 1 USD = 1,500 IQD
            "GOLD_21K": 560000.0,  # 1 Mithqal 21K = 560,000 IQD
        }
        res_usd = parse_and_calculate("٣٠٠ دۆلار", prices=prices)
        assert res_usd is not None
        assert res_usd.value_iqd == pytest.approx(450000.0)
        assert res_usd.value_usd == pytest.approx(300.0)
        assert "450,000 دینار" in res_usd.format_message_ku()

        res_gold = parse_and_calculate("٥ مسقاڵ ٢١", prices=prices)
        assert res_gold is not None
        assert res_gold.value_iqd == pytest.approx(2800000.0)
        assert res_gold.value_usd == pytest.approx(2800000.0 / 1500.0)

    def test_parse_updateall_payload(self) -> None:
        msg = (
            "/updateall\n"
            "USD_100 151000\n"
            "EUR_100 = ١٦٢٥٠٠\n"
            "GOLD_21K: 565,000\n"
            "INVALID_CODE 123\n"
        )
        parsed = parse_updateall_payload(msg)
        assert parsed == {
            "USD_100": 151000.0,
            "EUR_100": 162500.0,
            "GOLD_21K": 565000.0,
        }
