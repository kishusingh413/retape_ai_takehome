"""Date-by-date ledger simulation."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date

from feasibility.models import Client, LedgerEntry


@dataclass(frozen=True)
class ScheduledDebit:
    date: date
    creditor_payment_cents: int
    program_fee_cents: int
    bank_fee_cents: int


@dataclass
class SimulationResult:
    feasible: bool
    balances_by_date: dict[date, int]
    min_balance: int


def _draft_dates(client: Client) -> list[date]:
    from feasibility.models import add_months

    dates: list[date] = []
    d = client.first_draft_date
    while d <= client.last_draft_date:
        dates.append(d)
        d = add_months(d, 1)
    return dates


def future_ledger_entries(
    client: Client,
    *,
    draft_increment_cents: int = 0,
    lump_sum_cents: int = 0,
    lump_sum_date: date | None = None,
) -> list[LedgerEntry]:
    """Ledger entries after as_of_date, with optional Part 2 adjustments."""
    entries: list[LedgerEntry] = []
    draft_dates = set(_draft_dates(client))

    for e in client.ledger:
        if e.date <= client.as_of_date:
            continue
        amount = e.amount_cents
        if e.type == "credit" and e.date in draft_dates and draft_increment_cents:
            amount += draft_increment_cents
        entries.append(LedgerEntry(e.date, amount, e.type))

    if lump_sum_cents and lump_sum_date is not None:
        entries.append(LedgerEntry(lump_sum_date, lump_sum_cents, "credit"))

    return entries


def simulate_ledger(
    client: Client,
    debits: list[ScheduledDebit],
    *,
    draft_increment_cents: int = 0,
    lump_sum_cents: int = 0,
    lump_sum_date: date | None = None,
) -> SimulationResult:
    credits_by_date: dict[date, int] = defaultdict(int)
    debits_by_date: dict[date, int] = defaultdict(int)

    for e in future_ledger_entries(
        client,
        draft_increment_cents=draft_increment_cents,
        lump_sum_cents=lump_sum_cents,
        lump_sum_date=lump_sum_date,
    ):
        if e.type == "credit":
            credits_by_date[e.date] += e.amount_cents
        else:
            debits_by_date[e.date] += e.amount_cents

    for d in debits:
        debits_by_date[d.date] += (
            d.creditor_payment_cents + d.program_fee_cents + d.bank_fee_cents
        )

    all_dates = sorted(set(credits_by_date) | set(debits_by_date) | {d.date for d in debits})
    balance = client.current_balance_cents
    min_balance = balance
    balances_by_date: dict[date, int] = {}

    for dt in all_dates:
        balance += credits_by_date.get(dt, 0)
        balance -= debits_by_date.get(dt, 0)
        balances_by_date[dt] = balance
        min_balance = min(min_balance, balance)

    return SimulationResult(
        feasible=min_balance >= 0,
        balances_by_date=balances_by_date,
        min_balance=min_balance,
    )


def balance_after_date(sim: SimulationResult, dt: date, start_balance: int) -> int:
    """Balance after processing ``dt``; default to start balance if date absent."""
    if dt in sim.balances_by_date:
        return sim.balances_by_date[dt]
    prior = start_balance
    for d in sorted(sim.balances_by_date):
        if d <= dt:
            prior = sim.balances_by_date[d]
        else:
            break
    return prior
