"""Extended tests for the feasibility engine."""

from __future__ import annotations

from datetime import date

import pytest

from feasibility.constraints import offer_total_cents, payment_floor, program_fee_total_cents
from feasibility.engine import ScheduleRow, evaluate_offer
from feasibility.models import (
    Client,
    CreditorRules,
    LedgerEntry,
    Offer,
    load_case,
    monthly_payment_dates,
)
from feasibility.rounding import round_half_up
from feasibility.schedules import generate_even_payments, generate_staircase_payments


def _evaluate(client: Client, offer: Offer, rules: CreditorRules):
    return evaluate_offer(client, offer, rules)


def test_round_half_up():
    assert round_half_up(2.5) == 3
    assert round_half_up(3.5) == 4
    assert round_half_up(2.4) == 2
    assert round_half_up(-2.5) == -3


def test_even_remainder_on_latest_payments():
    offer = Offer("X", 100000, 100000, 0.5, date(2026, 1, 31))
    payments = generate_even_payments(6, offer)
    assert payments is not None
    assert sum(payments) == 50000
    assert payments == [8333, 8333, 8333, 8333, 8334, 8334]


def test_token_pay_floor_enforced():
    rules = CreditorRules(
        max_terms=12,
        max_payments=12,
        min_payment_cents=2500,
        max_token_pays=2,
        min_payment_tiers=[],
        even_pays=False,
        is_ballooning_allowed=False,
        max_segments=3,
        bank_fee_cents=0,
        program_fee_pct=0.0,
    )
    assert payment_floor(1, rules, []) == 2500
    assert payment_floor(2, rules, [2500]) == 2500
    assert payment_floor(3, rules, [2500, 2500]) == 2501


def test_tier_floor_from_payment_number():
    rules = CreditorRules(
        max_terms=12,
        max_payments=12,
        min_payment_cents=2500,
        max_token_pays=6,
        min_payment_tiers=[(7, 5000)],
        even_pays=False,
        is_ballooning_allowed=False,
        max_segments=2,
        bank_fee_cents=0,
        program_fee_pct=0.0,
    )
    assert payment_floor(6, rules, [2500] * 5) == 2500
    assert payment_floor(7, rules, [2500] * 6) == 5000


def test_staircase_respects_max_segments():
    offer = Offer("T", 150000, 150000, 0.4, date(2026, 1, 31))
    rules = CreditorRules(
        max_terms=12,
        max_payments=12,
        min_payment_cents=2500,
        max_token_pays=6,
        min_payment_tiers=[(7, 5000)],
        even_pays=False,
        is_ballooning_allowed=False,
        max_segments=2,
        bank_fee_cents=500,
        program_fee_pct=0.2,
    )
    payments = generate_staircase_payments(12, offer, rules)
    assert payments is not None
    assert sum(payments) == 60000
    assert len(set(payments)) <= 2
    assert all(p >= 5000 for p in payments[6:])


def test_exact_sum_and_non_negative_balances_case1():
    r = _evaluate(*load_case("cases/case1_feasible_even"))
    assert r.feasible
    payments = [row.creditor_payment_cents for row in r.schedule if row.creditor_payment_cents]
    assert sum(payments) == 50000
    assert all(row.balance_cents >= 0 for row in r.schedule)


def test_no_program_fee_before_first_creditor_payment():
    client, offer, rules = load_case("cases/case1_feasible_even")
    first = offer.first_payment_date
    r = _evaluate(client, offer, rules)
    assert r.feasible
    for row in r.schedule:
        if row.date < first:
            assert row.program_fee_cents == 0


def test_bank_fee_only_on_creditor_payment_dates():
    r = _evaluate(*load_case("cases/case4_tiers"))
    assert r.feasible
    for row in r.schedule:
        if row.creditor_payment_cents == 0:
            assert row.bank_fee_cents == 0
        else:
            assert row.bank_fee_cents == 500


def test_horizon_not_exceeded():
    client, offer, rules = load_case("cases/case4_tiers")
    r = _evaluate(client, offer, rules)
    assert r.feasible
    for row in r.schedule:
        assert row.date <= client.last_draft_date


def test_same_day_credits_before_debits():
    """Draft on the 1st must land before EOM debits in simulation."""
    client = Client(
        draft_amount_cents=20000,
        draft_day=1,
        first_draft_date=date(2026, 1, 1),
        last_draft_date=date(2026, 3, 1),
        as_of_date=date(2025, 12, 31),
        current_balance_cents=0,
        ledger=[
            LedgerEntry(date(2026, 1, 1), 20000, "credit"),
            LedgerEntry(date(2026, 2, 1), 20000, "credit"),
            LedgerEntry(date(2026, 3, 1), 20000, "credit"),
        ],
    )
    offer = Offer("E", 60000, 60000, 0.5, date(2026, 1, 31))
    rules = CreditorRules(
        max_terms=3,
        max_payments=3,
        min_payment_cents=2500,
        max_token_pays=3,
        min_payment_tiers=[],
        even_pays=True,
        is_ballooning_allowed=False,
        max_segments=1,
        bank_fee_cents=0,
        program_fee_pct=0.0,
    )
    r = _evaluate(client, offer, rules)
    assert r.feasible
    assert all(row.balance_cents >= 0 for row in r.schedule)


def test_balance_can_hit_exactly_zero():
    r = _evaluate(*load_case("cases/case1_feasible_even"))
    assert any(row.balance_cents == 0 for row in r.schedule)


def test_infeasible_lump_sum_guardrail():
    r = _evaluate(*load_case("cases/case2_infeasible_minima"))
    assert not r.feasible
    assert r.additional_funds.lump_sum.within_guardrail is True
    assert r.additional_funds.lump_sum.amount_cents == 10000


def test_infeasible_monthly_increment_guardrail():
    r = _evaluate(*load_case("cases/case2_infeasible_minima"))
    assert r.additional_funds.monthly_increment.within_guardrail is True
    assert r.additional_funds.monthly_increment.amount_cents == 2500
    assert r.additional_funds.monthly_increment.num_drafts == 5


def test_committed_ledger_debit_respected():
    """Case 3 includes a fixed debit that must remain in simulation."""
    client, offer, rules = load_case("cases/case3_balloon")
    debits = [e for e in client.ledger if e.type == "debit"]
    assert len(debits) == 1
    r = _evaluate(client, offer, rules)
    assert r.feasible
    assert r.pay_shape_used == "balloon"


def test_eom_cadence_preserved():
    dates = monthly_payment_dates(date(2026, 1, 31), 4)
    assert dates[-1] == date(2026, 4, 30)


def test_fee_only_month_has_no_bank_fee():
    client = Client(
        draft_amount_cents=10000,
        draft_day=1,
        first_draft_date=date(2026, 1, 1),
        last_draft_date=date(2026, 6, 1),
        as_of_date=date(2025, 12, 31),
        current_balance_cents=0,
        ledger=[LedgerEntry(date(2026, d, 1), 10000, "credit") for d in range(1, 7)],
    )
    offer = Offer("F", 20000, 100000, 0.2, date(2026, 1, 31))
    rules = CreditorRules(
        max_terms=2,
        max_payments=2,
        min_payment_cents=2500,
        max_token_pays=2,
        min_payment_tiers=[],
        even_pays=True,
        is_ballooning_allowed=False,
        max_segments=1,
        bank_fee_cents=500,
        program_fee_pct=0.25,
    )
    r = _evaluate(client, offer, rules)
    assert r.feasible
    fee_total = sum(row.program_fee_cents for row in r.schedule)
    assert fee_total == program_fee_total_cents(offer, rules)
    for row in r.schedule:
        if row.creditor_payment_cents == 0 and row.program_fee_cents > 0:
            assert row.bank_fee_cents == 0


def test_program_fee_fully_collected():
    client, offer, rules = load_case("cases/case1_feasible_even")
    r = _evaluate(client, offer, rules)
    collected = sum(row.program_fee_cents for row in r.schedule)
    assert collected == program_fee_total_cents(offer, rules)


def test_custom_infeasible_requires_increment():
    """Small drafts cannot cash-flow a large early fee + creditor payments."""
    client = Client(
        draft_amount_cents=5000,
        draft_day=1,
        first_draft_date=date(2026, 1, 1),
        last_draft_date=date(2026, 4, 1),
        as_of_date=date(2025, 12, 31),
        current_balance_cents=0,
        ledger=[LedgerEntry(date(2026, m, 1), 5000, "credit") for m in range(1, 5)],
    )
    offer = Offer("C", 40000, 40000, 0.5, date(2026, 1, 31))
    rules = CreditorRules(
        max_terms=4,
        max_payments=4,
        min_payment_cents=2500,
        max_token_pays=4,
        min_payment_tiers=[],
        even_pays=False,
        is_ballooning_allowed=False,
        max_segments=2,
        bank_fee_cents=0,
        program_fee_pct=0.25,
    )
    r = _evaluate(client, offer, rules)
    assert not r.feasible
    assert r.additional_funds.lump_sum.amount_cents > 0
    assert r.additional_funds.monthly_increment.amount_cents > 0
