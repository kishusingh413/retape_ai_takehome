"""Part 2: minimum additional funding."""

from __future__ import annotations

from datetime import date

from feasibility.constraints import offer_total_cents
from feasibility.models import Client, CreditorRules, Offer, add_months
from feasibility.rounding import round_half_up


def _future_draft_dates(client: Client) -> list[date]:
    dates: list[date] = []
    d = client.first_draft_date
    while d <= client.last_draft_date:
        if d > client.as_of_date:
            dates.append(d)
        d = add_months(d, 1)
    return dates


def lump_sum_guardrail_limit(offer: Offer) -> int:
    return round_half_up(0.65 * offer_total_cents(offer))


def increment_guardrail_limit(client: Client) -> int:
    return max(10000, round_half_up(0.40 * client.draft_amount_cents))


def candidate_lump_sum_dates(
    client: Client,
    offer: Offer,
    rules: CreditorRules,
) -> list[date]:
    from feasibility.constraints import max_payment_count
    from feasibility.models import default_first_payment_date, monthly_payment_dates

    first_payment = offer.first_payment_date or default_first_payment_date(client)
    max_k = max_payment_count(first_payment, client.last_draft_date, rules)
    dates = set(_future_draft_dates(client))
    if max_k > 0:
        dates.update(monthly_payment_dates(first_payment, max_k))
    dates.add(first_payment)
    return sorted(d for d in dates if d <= client.last_draft_date)


def compute_minimum_lump_sum(
    client: Client,
    offer: Offer,
    rules: CreditorRules,
    is_feasible_fn,
) -> tuple[int, date | None]:
    """Smallest lump sum credit (and date) that enables feasibility."""
    dates = candidate_lump_sum_dates(client, offer, rules)
    best_amount: int | None = None
    best_date: date | None = None

    lo, hi = 0, offer_total_cents(offer) + round_half_up(
        rules.program_fee_pct * offer.original_balance_cents
    )
    while lo <= hi:
        mid = (lo + hi) // 2
        found = False
        found_date: date | None = None
        for d in dates:
            if is_feasible_fn(
                draft_increment_cents=0,
                lump_sum_cents=mid,
                lump_sum_date=d,
            ):
                found = True
                found_date = d
                break
        if found:
            best_amount = mid
            best_date = found_date
            hi = mid - 1
        else:
            lo = mid + 1

    if best_amount is None:
        return 0, dates[0] if dates else client.first_draft_date
    return best_amount, best_date


def compute_minimum_increment(
    client: Client,
    offer: Offer,
    rules: CreditorRules,
    is_feasible_fn,
) -> tuple[int, int]:
    """Smallest uniform draft increment and count of affected drafts."""
    drafts = _future_draft_dates(client)
    n = len(drafts)
    if n == 0:
        return 0, 0

    lo, hi = 0, client.draft_amount_cents * 2
    best: int | None = None
    while lo <= hi:
        mid = (lo + hi) // 2
        if is_feasible_fn(draft_increment_cents=mid, lump_sum_cents=0, lump_sum_date=None):
            best = mid
            hi = mid - 1
        else:
            lo = mid + 1

    if best is None:
        return 0, n
    return best, n
