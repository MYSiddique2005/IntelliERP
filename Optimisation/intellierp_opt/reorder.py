"""Reorder quantities under a budget and a warehouse-space limit.

For each product i with annual demand D_i, unit cost c_i (paid to the supplier), ordering cost S per
order and holding rate h per year, ordering Q_i units at a time costs per year

    ordering   S * D_i / Q_i          (D_i / Q_i orders a year)
    holding    h * c_i * Q_i / 2      (average cycle stock Q_i / 2)

The standard EOQ, Q_i* = sqrt(2 S D_i / (h c_i)), minimises this for each product on its own, but
ignores two shared limits (the textbook multi-item form, e.g. Hadley and Whitin):

    budget   sum_i c_i Q_i <= B      (stock value if every order arrived at once)
    space    sum_i w_i Q_i <= W      (w_i: storage per unit; here kg, as the data has no volumes)

`optimise` solves the constrained problem exactly as a mixed-integer program in PuLP: each product
chooses one order quantity from its candidates (whole outers: from 1 to 365 orders a year, plus a
fine grid around its EOQ), with one binary variable per candidate. `eoq_scaled` is the usual practical fix of the EOQ: shrink every EOQ by
the same factor until both limits hold.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import pandas as pd
import pulp


@dataclass(frozen=True)
class Costs:
    ordering_cost: float = 40.0   # S, US$ per purchase order line (assumption: admin, receiving, inspection)
    holding_rate: float = 0.25    # h, per year, as a share of unit cost (assumption: capital, storage, risk)


def eoq(demand: float, unit_cost: float, costs: Costs) -> float:
    """Economic order quantity, continuous (units)."""
    return math.sqrt(2 * costs.ordering_cost * demand / (costs.holding_rate * unit_cost))


def annual_cost(q: float, demand: float, unit_cost: float, costs: Costs) -> tuple[float, float]:
    """(ordering cost, holding cost) per year for order quantity q."""
    return costs.ordering_cost * demand / q, costs.holding_rate * unit_cost * q / 2


def items(products: pd.DataFrame, demand: pd.Series) -> pd.DataFrame:
    """Products with demand in the window, with their EOQ."""
    t = products.merge(demand.rename("demand"), left_on="id", right_index=True, how="inner")
    return t[t["demand"] > 0].reset_index(drop=True)


def evaluate(t: pd.DataFrame, q: pd.Series, costs: Costs) -> dict:
    """Totals for a set of order quantities."""
    ordering = (costs.ordering_cost * t["demand"] / q).sum()
    holding = (costs.holding_rate * t["unit_cost"] * q / 2).sum()
    return {"ordering": ordering, "holding": holding, "total": ordering + holding,
            "budget_used": (t["unit_cost"] * q).sum(), "space_used": (t["kg_per_unit"] * q).sum()}


def eoq_plain(t: pd.DataFrame, costs: Costs) -> pd.Series:
    return t.apply(lambda r: eoq(r["demand"], r["unit_cost"], costs), axis=1)


def _whole_outers(q: float, pack: int) -> int:
    return max(pack, int(math.floor(q / pack)) * pack)


def eoq_scaled(t: pd.DataFrame, costs: Costs, budget: float, space: float) -> tuple[pd.Series, float]:
    """EOQ for every product, then all scaled by one factor k (and rounded down to whole outers, at
    least one outer) so that both limits hold. Returns the quantities and k."""
    base = eoq_plain(t, costs)
    lo, hi = 0.0, 1.0
    best = None
    for _ in range(60):  # bisection on k
        k = (lo + hi) / 2
        q = pd.Series([_whole_outers(k * b, p) for b, p in zip(base, t["pack"])], index=t.index)
        ok = (t["unit_cost"] * q).sum() <= budget and (t["kg_per_unit"] * q).sum() <= space
        if ok:
            best, lo = (q, k), k
        else:
            hi = k
    if best is None:
        raise ValueError("limits too tight even for one outer of every product")
    return best


def candidates(demand: float, pack: int, eoq_units: float, max_orders: int = 365) -> list[int]:
    """Order quantities in whole outers: those giving 1 to `max_orders` orders a year, and a fine grid
    from 1% to 150% of the product's EOQ (rounded up and down), so every scaled EOQ is also a choice."""
    qs = set()
    for n in range(1, max_orders + 1):
        qs.add(max(pack, math.ceil(demand / n / pack) * pack))
        qs.add(max(pack, math.floor(demand / n / pack) * pack))
    for k in range(1, 151):
        qs.add(max(pack, math.ceil(k / 100 * eoq_units / pack) * pack))
        qs.add(_whole_outers(k / 100 * eoq_units, pack))
    return sorted(qs)


def optimise(t: pd.DataFrame, costs: Costs, budget: float, space: float, time_limit: int = 120) -> tuple[pd.Series, dict]:
    """Exact constrained optimum by mixed-integer programming (PuLP, HiGHS solver)."""
    model = pulp.LpProblem("reorder", pulp.LpMinimize)
    choice: dict[tuple[int, int], pulp.LpVariable] = {}
    for i, r in t.iterrows():
        e = eoq(r["demand"], r["unit_cost"], costs)
        options = [(q, model.add_variable(f"x_{i}_{q}", cat="Binary")) for q in candidates(r["demand"], int(r["pack"]), e)]
        model += pulp.lpSum(v for _, v in options) == 1, f"one_quantity_{i}"   # each product picks one quantity
        choice.update({(i, q): v for q, v in options})
    cost = {key: sum(annual_cost(key[1], t.at[key[0], "demand"], t.at[key[0], "unit_cost"], costs)) for key in choice}
    model += pulp.lpSum(cost[k] * v for k, v in choice.items())
    model += pulp.lpSum(t.at[i, "unit_cost"] * q * v for (i, q), v in choice.items()) <= budget, "budget"
    model += pulp.lpSum(t.at[i, "kg_per_unit"] * q * v for (i, q), v in choice.items()) <= space, "space"
    stats = model.solve(pulp.HiGHS(msg=False, timeLimit=time_limit, gapRel=1e-6))
    if not stats.has_solution:
        raise RuntimeError(f"no solution: {stats.status.name}")
    q = pd.Series({i: qq for (i, qq), v in choice.items() if v.value() > 0.5}).sort_index()
    info = {"status": stats.status.name, "variables": len(choice), "objective": stats.objective,
            "best_bound": stats.best_bound, "seconds": round(stats.time, 2)}
    return q, info
