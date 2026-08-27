"""Payment shape generators."""

from __future__ import annotations

from feasibility.constraints import count_segments, offer_total_cents, payment_floor
from feasibility.models import CreditorRules, Offer


def _min_floor_sequence(k: int, rules: CreditorRules) -> list[int]:
    payments: list[int] = []
    for i in range(1, k + 1):
        payments.append(payment_floor(i, rules, payments))
    return payments


def _valid_shape(payments: list[int], rules: CreditorRules, offer: Offer) -> bool:
    total = offer_total_cents(offer)
    if sum(payments) != total:
        return False
    for i, amount in enumerate(payments):
        if amount < payment_floor(i + 1, rules, payments[:i]):
            return False
    for i in range(1, len(payments)):
        if payments[i] < payments[i - 1]:
            return False
    if rules.even_pays or rules.is_ballooning_allowed:
        return True
    return count_segments(payments) <= rules.max_segments


def generate_even_payments(k: int, offer: Offer) -> list[int] | None:
    total = offer_total_cents(offer)
    if k <= 0:
        return None
    base = total // k
    extra = total % k
    payments = [base] * (k - extra) + [base + 1] * extra
    return payments


def generate_balloon_payments(
    k: int,
    offer: Offer,
    rules: CreditorRules,
) -> list[int] | None:
    if k <= 0:
        return None
    total = offer_total_cents(offer)
    if k == 1:
        payments = [total]
        return payments if _valid_shape(payments, rules, offer) else None

    payments = _min_floor_sequence(k - 1, rules)
    final = total - sum(payments)
    if final < payments[-1]:
        return None
    if final < payment_floor(k, rules, payments):
        return None
    payments.append(final)
    return payments if _valid_shape(payments, rules, offer) else None


def generate_staircase_payments(
    k: int,
    offer: Offer,
    rules: CreditorRules,
) -> list[int] | None:
    if k <= 0:
        return None
    total = offer_total_cents(offer)
    candidates: list[list[int]] = []

    # Strategy A: minimum floors with remainder on the last payment.
    base = _min_floor_sequence(k, rules)
    remaining = total - sum(base)
    if remaining >= 0:
        candidate = base[:]
        candidate[-1] += remaining
        if _valid_shape(candidate, rules, offer):
            candidates.append(candidate)

    # Strategy B: flat prefix at floors, flat suffix at a higher level (<= max_segments).
    for step in range(1, k + 1):
        prefix = _min_floor_sequence(step - 1, rules) if step > 1 else []
        suffix_len = k - len(prefix)
        if suffix_len <= 0:
            continue

        temp = prefix[:]
        suffix_floors: list[int] = []
        for i in range(len(prefix) + 1, k + 1):
            fl = payment_floor(i, rules, temp)
            suffix_floors.append(fl)
            temp.append(fl)

        prefix_sum = sum(prefix)
        suffix_need = total - prefix_sum
        if suffix_need < sum(suffix_floors):
            continue

        if suffix_need % suffix_len == 0:
            level = suffix_need // suffix_len
            if level >= max(suffix_floors):
                suffix = [level] * suffix_len
                candidate = prefix + suffix
                if _valid_shape(candidate, rules, offer):
                    candidates.append(candidate)
        else:
            low = suffix_need // suffix_len
            extra = suffix_need % suffix_len
            high = low + 1
            if low >= max(suffix_floors):
                suffix = [low] * (suffix_len - extra) + [high] * extra
                candidate = prefix + suffix
                if _valid_shape(candidate, rules, offer):
                    candidates.append(candidate)

    if not candidates:
        return None
    return min(candidates)


def generate_payments(
    k: int,
    offer: Offer,
    rules: CreditorRules,
) -> tuple[list[int] | None, str]:
    if rules.even_pays:
        return generate_even_payments(k, offer), "even"
    if rules.is_ballooning_allowed:
        return generate_balloon_payments(k, offer, rules), "balloon"
    return generate_staircase_payments(k, offer, rules), "staircase"
