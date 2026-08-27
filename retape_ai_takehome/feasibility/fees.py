"""Program fee allocation and schedule assembly."""

from __future__ import annotations

from datetime import date

from feasibility.constraints import program_fee_total_cents
from feasibility.models import Client, CreditorRules, Offer, monthly_payment_dates
from feasibility.simulator import ScheduledDebit, future_ledger_entries, simulate_ledger


def _balance_before_debits(
    client: Client,
    dt: date,
    *,
    draft_increment_cents: int = 0,
    lump_sum_cents: int = 0,
    lump_sum_date: date | None = None,
) -> int:
    from collections import defaultdict

    credits: dict[date, int] = defaultdict(int)
    debits: dict[date, int] = defaultdict(int)
    for e in future_ledger_entries(
        client,
        draft_increment_cents=draft_increment_cents,
        lump_sum_cents=lump_sum_cents,
        lump_sum_date=lump_sum_date,
    ):
        if e.type == "credit":
            credits[e.date] += e.amount_cents
        else:
            debits[e.date] += e.amount_cents

    balance = client.current_balance_cents
    for d in sorted(set(credits) | set(debits)):
        if d >= dt:
            break
        balance += credits.get(d, 0)
        balance -= debits.get(d, 0)

    if dt in credits or dt in debits:
        balance += credits.get(dt, 0)
    return balance


def allocate_fees(
    client: Client,
    offer: Offer,
    rules: CreditorRules,
    payment_dates: list[date],
    payments: list[int],
    *,
    draft_increment_cents: int = 0,
    lump_sum_cents: int = 0,
    lump_sum_date: date | None = None,
) -> list[tuple[date, int, int, int]] | None:
    """Return schedule rows (date, creditor, program_fee, bank_fee) or None."""
    program_fee_total = program_fee_total_cents(offer, rules)
    remaining_fee = program_fee_total
    rows: list[tuple[date, int, int, int]] = []

    for d, cp in zip(payment_dates, payments):
        balance = _balance_before_debits(
            client,
            d,
            draft_increment_cents=draft_increment_cents,
            lump_sum_cents=lump_sum_cents,
            lump_sum_date=lump_sum_date,
        )
        for rd, rcp, rpf, rbf in rows:
            if rd < d:
                balance -= rcp + rpf + rbf
        bf = rules.bank_fee_cents if cp > 0 else 0
        available = balance - cp - bf
        pf = min(remaining_fee, max(0, available))
        remaining_fee -= pf
        rows.append((d, cp, pf, bf))

    if remaining_fee > 0:
        last = payment_dates[-1]
        extra_dates = monthly_payment_dates(last, 24)[1:]
        for d in extra_dates:
            if d > client.last_draft_date:
                break
            if remaining_fee <= 0:
                break
            balance = _balance_before_debits(
                client,
                d,
                draft_increment_cents=draft_increment_cents,
                lump_sum_cents=lump_sum_cents,
                lump_sum_date=lump_sum_date,
            )
            for rd, rcp, rpf, rbf in rows:
                if rd <= d:
                    balance -= rcp + rpf + rbf
            pf = min(remaining_fee, max(0, balance))
            remaining_fee -= pf
            if pf > 0:
                rows.append((d, 0, pf, 0))

    if remaining_fee != 0:
        return None

    debits = [
        ScheduledDebit(d, cp, pf, bf)
        for d, cp, pf, bf in rows
    ]
    sim = simulate_ledger(
        client,
        debits,
        draft_increment_cents=draft_increment_cents,
        lump_sum_cents=lump_sum_cents,
        lump_sum_date=lump_sum_date,
    )
    if not sim.feasible:
        return None
    return rows


def fee_priority_key(rows: list[tuple[date, int, int, int]]) -> tuple:
    """Lexicographic key — earlier fee collection is better."""
    parts: list[tuple[date, int]] = []
    for d, _, pf, _ in rows:
        if pf:
            parts.append((d, pf))
    return tuple(parts)


def build_schedule_rows(
    client: Client,
    offer: Offer,
    rules: CreditorRules,
    payment_dates: list[date],
    payments: list[int],
    *,
    draft_increment_cents: int = 0,
    lump_sum_cents: int = 0,
    lump_sum_date: date | None = None,
) -> list[tuple[date, int, int, int, int]] | None:
    """Build rows with ending balance per schedule date."""
    allocated = allocate_fees(
        client,
        offer,
        rules,
        payment_dates,
        payments,
        draft_increment_cents=draft_increment_cents,
        lump_sum_cents=lump_sum_cents,
        lump_sum_date=lump_sum_date,
    )
    if allocated is None:
        return None

    debits = [ScheduledDebit(d, cp, pf, bf) for d, cp, pf, bf in allocated]
    sim = simulate_ledger(
        client,
        debits,
        draft_increment_cents=draft_increment_cents,
        lump_sum_cents=lump_sum_cents,
        lump_sum_date=lump_sum_date,
    )
    if not sim.feasible:
        return None

    out: list[tuple[date, int, int, int, int]] = []
    for d, cp, pf, bf in allocated:
        out.append((d, cp, pf, bf, sim.balances_by_date[d]))
    return out
