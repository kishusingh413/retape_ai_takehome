# Settlement Feasibility & Fee Engine — Take-home

Welcome, and thanks for taking the time. The full problem is in
[`ASSIGNMENT.md`](./ASSIGNMENT.md). This README is just orientation.

## The task in one line

Given a client's escrow account, a settlement offer, and a creditor's rules,
decide whether the offer is affordable (and schedule it, collecting our fee as
early as allowed) or — if not — compute the minimum extra funding needed.

## Setup

```bash
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
```

## Layout

```
hiring_takehome/
├── ASSIGNMENT.md            # full specification — read this
├── feasibility/
│   ├── models.py            # data models, JSON loaders, date/EOM helpers (provided)
│   ├── engine.py            # evaluate_offer orchestration + Result types
│   ├── simulator.py         # date-by-date ledger simulation
│   ├── constraints.py       # payment floors and validation
│   ├── schedules.py         # even / balloon / staircase generators
│   ├── fees.py              # program-fee allocation
│   ├── minima.py            # Part 2 lump sum & monthly increment
│   └── rounding.py          # round-half-up helper
├── cases/                   # four example cases (client.json / offer.json / creditor_rules.json)
│   ├── case1_feasible_even
│   ├── case2_infeasible_minima
│   ├── case3_balloon
│   └── case4_tiers
├── tests/
│   ├── test_smoke.py        # scaffolding sanity tests (pass out of the box)
│   ├── test_cases.py        # example expectations — make these pass, then add your own
│   └── test_engine.py       # extended edge-case coverage
├── run.py                   # python run.py cases/<case>
└── requirements.txt
```

## Run

```bash
# evaluate a single case (prints the Result as JSON)
python run.py cases/case1_feasible_even

# tests
pytest -q
```

Out of the box, `tests/test_smoke.py` passes and `tests/test_cases.py` fails —
the latter is your target. Go beyond those four cases with your own tests.

## What to submit

Your implementation, your tests, and a short README section describing:
- your approach and the alternatives you considered,
- **your interpretation of the payment shapes** (even / staircase / balloon — we
  left these loosely defined on purpose),
- assumptions you made, and known edge cases / limitations.

Budget ~5–6 hours. Prefer a correct, well-tested core over breadth. When in
doubt, write down your assumption and keep going.

---

## Implementation

### Approach

The solver is split into small layers:

1. **Simulator** — replays the ledger date-by-date after `as_of_date`, applying
   credits before debits on each day. Committed ledger entries are never modified.
2. **Shape generator** — builds creditor payment amounts for a chosen term `k`
   (number of payments), driven by creditor flags.
3. **Fee allocator** — greedily front-loads the program fee: on each cadence date,
   collect as much of the remaining fee as the balance allows after the creditor
   and bank debits. Any leftover fee is collected on fee-only cadence dates before
   the horizon (no bank fee on those dates).
4. **Search** — try every valid `k` from 1 to `min(max_terms, max_payments)` that
   fits within the horizon; keep the schedule that collects fee earliest
   (lexicographic comparison on `(date, fee_collected)` pairs).
5. **Part 2 minima** — binary search on lump-sum amount (tried on draft and
   payment dates, earliest first) and on uniform draft increment.

### Payment shape interpretation

| Flag | Shape | Rule |
|------|-------|------|
| `even_pays = true` | `"even"` | All payments equal; indivisible remainder goes on the **latest** payments. |
| `is_ballooning_allowed = true` | `"balloon"` | Payments 1…k−1 sit at the per-position minimum floor; the final payment absorbs the remainder and must be ≥ the prior payment. Token pays are respected when setting those minimums. |
| Neither | `"staircase"` | At most `max_segments` distinct levels. We try (a) minimum floors with the remainder on the last payment, and (b) a flat prefix at floors followed by a flat suffix at a higher level — enough to handle tier step-ups within two segments. |

**Token pays + balloon:** early payments are pinned to `min_payment_cents` while
the token budget allows; once exhausted, each subsequent minimum rises to
`min_payment_cents + 1` (or a tier floor if higher). The balloon absorbs whatever
is left on the final payment.

**Tiers + staircase:** tier floors apply from the given 1-based payment number
onward. With `max_segments = 2`, we step from the low segment (at base/token
floors) to a single higher level no earlier than the tier start.

### Assumptions

- Draft credits in the ledger are the authoritative deposit schedule; we do not
  regenerate drafts independently.
- When multiple lump-sum dates yield the same minimum amount, the earliest date
  wins (weakly more useful per the spec).
- For staircase generation, we prefer the schedule with the lowest
  lexicographic payment vector among valid candidates (keeps early creditor
  payments as small as possible, aligned with the fee objective).
- The offer balance field is `current_balance_cents` in the provided loaders
  (the assignment text names it `creditor_balance_cents`).

### Alternatives considered

- **Mixed-integer programming (e.g. OR-Tools):** would model fee splits and
  payment levels jointly, but adds dependency weight for a 5-hour scope. A
  structured search over `k` plus greedy fee placement is sufficient for the
  provided cases and is easier to test incrementally.
- **Exhaustive partition search:** enumerating all non-decreasing partitions of
  the offer total is correct but exponential; the segment-bounded generators
  cover the intended shapes directly.

### Known edge cases / limitations

- Fee allocation is greedy per date; if a non-greedy split were ever required
  for feasibility, this implementation would miss it. None of the provided or
  custom tests require that.
- Staircase search tries flat suffix levels rather than arbitrary multi-step
  patterns beyond `max_segments`; this matches the spec's segment cap.
- Same-day ordering is only exercised between ledger credits and scheduled
  debits, which is the relevant case for draft vs. EOM payment timing.
