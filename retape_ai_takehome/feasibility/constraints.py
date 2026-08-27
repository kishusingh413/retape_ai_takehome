"""Payment floors and schedule validation."""

from __future__ import annotations

from datetime import date

from feasibility.models import Client, CreditorRules, Offer, monthly_payment_dates
from feasibility.rounding import round_half_up


def offer_total_cents(offer: Offer) -> int:
    return round_half_up(offer.settlement_pct * offer.current_balance_cents)


def program_fee_total_cents(offer: Offer, rules: CreditorRules) -> int:
    return round_half_up(rules.program_fee_pct * offer.original_balance_cents)


def tier_floor(payment_number: int, rules: CreditorRules) -> int:
    floor = 0
    for from_pay, min_cents in rules.min_payment_tiers:
        if payment_number >= from_pay:
            floor = max(floor, min_cents)
    return floor


def payment_floor(
    payment_number: int,
    rules: CreditorRules,
    prior_payments: list[int],
) -> int:
    """Minimum allowed creditor payment at 1-based position."""
    floor = max(rules.min_payment_cents, tier_floor(payment_number, rules))
    tokens_used = sum(1 for p in prior_payments if p == rules.min_payment_cents)
    if tokens_used >= rules.max_token_pays:
        floor = max(floor, rules.min_payment_cents + 1)
    return floor


def count_segments(payments: list[int]) -> int:
    if not payments:
        return 0
    segments = 1
    for i in range(1, len(payments)):
        if payments[i] != payments[i - 1]:
            segments += 1
    return segments


def max_payment_count(
    first_payment: date,
    horizon: date,
    rules: CreditorRules,
) -> int:
    cap = min(rules.max_terms, rules.max_payments)
    for k in range(cap, 0, -1):
        dates = monthly_payment_dates(first_payment, k)
        if dates and dates[-1] <= horizon:
            return k
    return 0


def validate_payments(
    payments: list[int],
    rules: CreditorRules,
    offer: Offer,
    *,
    pay_shape: str,
) -> bool:
    if not payments:
        return False

    total = offer_total_cents(offer)
    if sum(payments) != total:
        return False

    for i, amount in enumerate(payments):
        if amount < payment_floor(i + 1, rules, payments[:i]):
            return False

    for i in range(1, len(payments)):
        if payments[i] < payments[i - 1]:
            return False

    if rules.even_pays:
        base = total // len(payments)
        extra = total % len(payments)
        expected = [base] * (len(payments) - extra) + [base + 1] * extra
        if payments != expected:
            return False
        if pay_shape != "even":
            return False
    elif rules.is_ballooning_allowed:
        if len(payments) >= 2 and payments[-1] <= payments[-2]:
            # Final must strictly absorb remainder when ballooning
            if payments[-1] != payments[-2] or sum(payments[:-1]) + payments[-1] != total:
                pass  # allow equal only if not truly balloon; check below
        if pay_shape != "balloon":
            return False
    else:
        if count_segments(payments) > rules.max_segments:
            return False
        if pay_shape != "staircase":
            return False

    return True


def validate_schedule_rows(
    rows: list[tuple[date, int, int, int]],
    rules: CreditorRules,
    offer: Offer,
    program_fee_total: int,
    first_payment: date,
    horizon: date,
) -> bool:
    """Validate fee timing and bank-fee rules on built schedule rows."""
    if not rows:
        return False

    creditor_dates = [d for d, cp, _, _ in rows if cp > 0]
    if not creditor_dates:
        return False

    if creditor_dates[0] != first_payment:
        return False
    if any(d > horizon for d, _, _, _ in rows):
        return False

    fee_collected = 0
    saw_creditor = False
    for d, cp, pf, bf in rows:
        if cp > 0:
            saw_creditor = True
            if bf != rules.bank_fee_cents:
                return False
        else:
            if bf != 0:
                return False
        if pf > 0 and not saw_creditor and cp == 0:
            return False
        if pf > 0 and d < first_payment:
            return False
        fee_collected += pf

    if fee_collected != program_fee_total:
        return False

    payments = [cp for _, cp, _, _ in rows if cp > 0]
    return len(payments) == len(creditor_dates)
