"""Checks for the two optimisations: small made-up cases (fast) and one check on the real data."""
import math

import numpy as np
import pandas as pd
import pytest

from intellierp_opt import data, reorder as R, routing as V

COSTS = R.Costs(ordering_cost=40.0, holding_rate=0.25)


def small_items() -> pd.DataFrame:
    # cheap-but-heavy and expensive-but-light products, so a weight limit binds unevenly
    return pd.DataFrame({"id": ["A", "B", "C", "D"], "demand": [5000, 12000, 800, 3000],
                         "unit_cost": [2.0, 1.5, 120.0, 40.0], "kg_per_unit": [5.0, 8.0, 0.2, 0.5],
                         "pack": [10, 12, 1, 5]})


def test_eoq_balances_ordering_and_holding():
    q = R.eoq(10000, 5.0, COSTS)
    assert q == pytest.approx(math.sqrt(2 * 40 * 10000 / (0.25 * 5)))
    ordering, holding = R.annual_cost(q, 10000, 5.0, COSTS)
    assert ordering == pytest.approx(holding)


def test_optimised_respects_limits_and_beats_scaled_eoq():
    t = small_items()
    plain = R.evaluate(t, R.eoq_plain(t, COSTS), COSTS)
    budget, space = 0.6 * plain["budget_used"], 0.3 * plain["space_used"]
    q_opt, info = R.optimise(t, COSTS, budget, space)
    q_scaled, _ = R.eoq_scaled(t, COSTS, budget, space)
    opt, scaled = R.evaluate(t, q_opt, COSTS), R.evaluate(t, q_scaled, COSTS)
    assert info["status"] == "Optimal"
    assert opt["budget_used"] <= budget + 1e-6 and opt["space_used"] <= space + 1e-6
    assert scaled["budget_used"] <= budget + 1e-6 and scaled["space_used"] <= space + 1e-6
    assert all(q % p == 0 for q, p in zip(q_opt, t["pack"]))          # whole outers
    assert opt["total"] <= scaled["total"] + 1e-6
    assert opt["total"] >= plain["total"]                               # limits can only cost more


def random_instance(n=25, seed=1):
    rng = np.random.default_rng(seed)
    points = np.vstack([[0, 0], rng.uniform(-30, 30, size=(n, 2))])
    load = np.concatenate([[0], rng.uniform(50, 400, size=n)])
    return V.distance_matrix(points), load


@pytest.mark.parametrize("method", ["nn", "opt"])
def test_routes_visit_everyone_once_within_capacity(method):
    dist, load = random_instance()
    cap = 1200
    routes = V.nearest_neighbour(dist, load, cap) if method == "nn" else V.optimise(dist, load, cap, max_trucks=8, seconds=2)
    visited = [c for r in routes for c in r]
    assert sorted(visited) == list(range(1, len(load)))
    assert all(load[r].sum() <= cap + 1 for r in routes)


def test_optimised_routes_not_longer_than_baseline():
    dist, load = random_instance()
    nn = V.summary(V.nearest_neighbour(dist, load, 1200), dist, load)
    opt = V.summary(V.optimise(dist, load, 1200, max_trucks=8, seconds=2), dist, load)
    assert opt["trucks"] <= nn["trucks"]
    assert opt["km"] <= nn["km"] + 1e-6


def test_overweight_customer_is_rejected():
    dist, load = random_instance(n=3)
    load[2] = 5000
    with pytest.raises(ValueError):
        V.nearest_neighbour(dist, load, 1200)


def test_real_data_day_and_made_up_coordinates():
    d = data.daily_deliveries("2016-05-31")
    assert len(d) == 71 and (d["kg"] > 0).all()
    xy = data.customer_coordinates(d["customer_id"])
    assert np.hypot(xy["x_km"], xy["y_km"]).max() <= 50.0
    assert xy.equals(data.customer_coordinates(d["customer_id"]))      # same positions every time
