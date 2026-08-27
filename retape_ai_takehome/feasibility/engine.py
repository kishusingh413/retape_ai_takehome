"""Settlement feasibility and fee engine."""

from __future__ import annotations

from datetime import date

from feasibility.constraints import (
    max_payment_count,
    offer_total_cents,
    program_fee_total_cents,
    validate_payments,
    validate_schedule_rows,
)
from feasibility.fees import build_schedule_rows, fee_priority_key
from feasibility.minima import (
    compute_minimum_increment,
    compute_minimum_lump_sum,
    increment_guardrail_limit,
    lump_sum_guardrail_limit,
)
from feasibility.models import Client, CreditorRules, Offer, default_first_payment_date, monthly_payment_dates
from feasibility.schedules import generate_payments
from dataclasses import dataclass


@dataclass
class ScheduleRow:
    date: date
    creditor_payment_cents: int
    program_fee_cents: int
    bank_fee_cents: int
    balance_cents: int


@dataclass
class FundsOption:
    amount_cents: int
    within_guardrail: bool
    reason: str
    date: date | None = None
    num_drafts: int | None = None


@dataclass
class AdditionalFunds:
    lump_sum: FundsOption
    monthly_increment: FundsOption


@dataclass
class Result:
    feasible: bool
    pay_shape_used: str | None = None
    schedule: list[ScheduleRow] | None = None
    additional_funds: AdditionalFunds | None = None

    def to_dict(self) -> dict:
        out: dict = {"feasible": self.feasible, "pay_shape_used": self.pay_shape_used}
        out["schedule"] = (
            [
                {
                    "date": r.date.isoformat(),
                    "creditor_payment_cents": r.creditor_payment_cents,
                    "program_fee_cents": r.program_fee_cents,
                    "bank_fee_cents": r.bank_fee_cents,
                    "balance_cents": r.balance_cents,
                }
                for r in self.schedule
            ]
            if self.schedule is not None
            else None
        )
        if self.additional_funds is None:
            out["additional_funds"] = None
        else:

            def opt(o: FundsOption) -> dict:
                d = {
                    "amount_cents": o.amount_cents,
                    "within_guardrail": o.within_guardrail,
                    "reason": o.reason,
                }
                if o.date is not None:
                    d["date"] = o.date.isoformat()
                if o.num_drafts is not None:
                    d["num_drafts"] = o.num_drafts
                return d

            out["additional_funds"] = {
                "lump_sum": opt(self.additional_funds.lump_sum),
                "monthly_increment": opt(self.additional_funds.monthly_increment),
            }
        return out


def _find_best_schedule(
    client: Client,
    offer: Offer,
    rules: CreditorRules,
    *,
    draft_increment_cents: int = 0,
    lump_sum_cents: int = 0,
    lump_sum_date: date | None = None,
) -> tuple[list[tuple[date, int, int, int, int]], str] | None:
    first_payment = offer.first_payment_date or default_first_payment_date(client)
    max_k = max_payment_count(first_payment, client.last_draft_date, rules)
    if max_k == 0:
        return None

    best_rows: list[tuple[date, int, int, int, int]] | None = None
    best_shape = ""
    best_key: tuple = ()

    for k in range(1, max_k + 1):
        payment_dates = monthly_payment_dates(first_payment, k)
        if payment_dates[-1] > client.last_draft_date:
            continue

        payments, shape = generate_payments(k, offer, rules)
        if payments is None:
            continue
        if not validate_payments(payments, rules, offer, pay_shape=shape):
            continue

        rows = build_schedule_rows(
            client,
            offer,
            rules,
            payment_dates,
            payments,
            draft_increment_cents=draft_increment_cents,
            lump_sum_cents=lump_sum_cents,
            lump_sum_date=lump_sum_date,
        )
        if rows is None:
            continue

        fee_rows = [(d, cp, pf, bf) for d, cp, pf, bf, _ in rows]
        if not validate_schedule_rows(
            fee_rows,
            rules,
            offer,
            program_fee_total_cents(offer, rules),
            first_payment,
            client.last_draft_date,
        ):
            continue

        key = fee_priority_key(fee_rows)
        if best_rows is None or key > best_key:
            best_rows = rows
            best_shape = shape
            best_key = key

    if best_rows is None:
        return None
    return best_rows, best_shape


def evaluate_offer(client: Client, offer: Offer, rules: CreditorRules) -> Result:
    found = _find_best_schedule(client, offer, rules)
    if found is not None:
        rows, shape = found
        schedule = [
            ScheduleRow(d, cp, pf, bf, bal)
            for d, cp, pf, bf, bal in rows
        ]
        return Result(feasible=True, pay_shape_used=shape, schedule=schedule)

    def is_feasible(**kwargs) -> bool:
        return _find_best_schedule(client, offer, rules, **kwargs) is not None

    lump_amount, lump_date = compute_minimum_lump_sum(client, offer, rules, is_feasible)
    increment_amount, num_drafts = compute_minimum_increment(
        client, offer, rules, is_feasible
    )

    lump_limit = lump_sum_guardrail_limit(offer)
    increment_limit = increment_guardrail_limit(client)

    lump_within = lump_amount <= lump_limit
    increment_within = increment_amount <= increment_limit

    lump_reason = "" if lump_within else f"exceeds guardrail of {lump_limit} cents"
    increment_reason = (
        "" if increment_within else f"exceeds guardrail of {increment_limit} cents"
    )

    return Result(
        feasible=False,
        pay_shape_used=None,
        schedule=None,
        additional_funds=AdditionalFunds(
            lump_sum=FundsOption(
                amount_cents=lump_amount,
                within_guardrail=lump_within,
                reason=lump_reason,
                date=lump_date,
            ),
            monthly_increment=FundsOption(
                amount_cents=increment_amount,
                within_guardrail=increment_within,
                reason=increment_reason,
                num_drafts=num_drafts,
            ),
        ),
    )
