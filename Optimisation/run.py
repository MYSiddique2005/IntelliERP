"""Runs both optimisations on the IntelliERP data and writes results/ and plots/.

    .venv/bin/python run.py            # about 5 minutes (routing: 10 s per delivery day)
"""
from __future__ import annotations

import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from intellierp_opt import data, reorder as R, routing as V

HERE = Path(__file__).resolve().parent
RESULTS, PLOTS = HERE / "results", HERE / "plots"

# ---- assumptions (also in README.md) ----
COSTS = R.Costs(ordering_cost=40.0, holding_rate=0.25)
BUDGET_SHARE = 0.50          # budget limit: 50% of the capital plain EOQ would need
SPACE_SHARE = 0.40           # space limit: 40% of the storage plain EOQ would need
TRUCK_CAPACITY_KG = 2500     # payload of one delivery truck
ROUTING_DAYS = pd.bdate_range("2016-05-02", "2016-05-31")   # every delivery weekday in May 2016
PLOT_DAY = "2016-05-31"      # the last delivery day in the data
SECONDS_PER_DAY = 10         # OR-Tools search time per day


def reorder() -> dict:
    t = R.items(data.products(), data.annual_demand())
    eoq_q = R.eoq_plain(t, COSTS)
    plain = R.evaluate(t, eoq_q, COSTS)
    budget, space = BUDGET_SHARE * plain["budget_used"], SPACE_SHARE * plain["space_used"]
    scaled_q, k = R.eoq_scaled(t, COSTS, budget, space)
    opt_q, info = R.optimise(t, COSTS, budget, space)
    rows = {"EOQ, no limits": plain, "EOQ scaled to fit": R.evaluate(t, scaled_q, COSTS),
            "Optimised (PuLP)": R.evaluate(t, opt_q, COSTS)}
    per_product = t[["id", "name", "supplier_id", "unit_cost", "pack", "kg_per_unit", "demand"]].assign(
        eoq=eoq_q.round(1), eoq_scaled=scaled_q, optimised=opt_q)
    per_product.to_csv(RESULTS / "reorder_products.csv", index=False)

    # how the two methods compare as the space limit tightens (budget fixed)
    sweep = []
    for share in np.arange(0.20, 1.001, 0.05):
        w = share * plain["space_used"]
        s_q, _ = R.eoq_scaled(t, COSTS, budget, w)
        o_q, _ = R.optimise(t, COSTS, budget, w)
        sweep.append({"space_share": round(share, 2), "eoq_scaled": R.evaluate(t, s_q, COSTS)["total"],
                      "optimised": R.evaluate(t, o_q, COSTS)["total"]})
    sweep = pd.DataFrame(sweep)
    sweep.to_csv(RESULTS / "reorder_space_sweep.csv", index=False)
    return {"products": len(t), "annual_units": int(t["demand"].sum()), "budget": budget, "space": space,
            "scale_factor": k, "solver": info, "rows": rows, "plain_cost": plain["total"], "sweep": sweep}


def routing() -> dict:
    lines = data.sales_lines()
    days, routes_for_plot = [], None
    for day in ROUTING_DAYS:
        load_df = data.daily_deliveries(day, lines)
        if load_df.empty:
            continue
        xy = data.customer_coordinates(load_df["customer_id"])
        points = np.vstack([[0.0, 0.0], xy[["x_km", "y_km"]].to_numpy()])
        load = np.concatenate([[0.0], load_df["kg"].to_numpy()])
        dist = V.distance_matrix(points)
        nn = V.nearest_neighbour(dist, load, TRUCK_CAPACITY_KG)
        opt = V.optimise(dist, load, TRUCK_CAPACITY_KG, max_trucks=len(nn) + 2, seconds=SECONDS_PER_DAY)
        a, b = V.summary(nn, dist, load), V.summary(opt, dist, load)
        days.append({"day": day.date().isoformat(), "customers": len(load_df), "load_kg": round(load.sum(), 1),
                     "min_trucks": int(np.ceil(load.sum() / TRUCK_CAPACITY_KG)),
                     "nn_trucks": a["trucks"], "nn_km": round(a["km"], 1),
                     "opt_trucks": b["trucks"], "opt_km": round(b["km"], 1)})
        if day == pd.Timestamp(PLOT_DAY):
            routes_for_plot = (points, nn, opt, days[-1])
    days = pd.DataFrame(days)
    days.to_csv(RESULTS / "routing_days.csv", index=False)
    return {"days": days, "plot": routes_for_plot}


def plot_reorder(r: dict) -> None:
    s = r["sweep"]
    fig, ax = plt.subplots(figsize=(6.4, 4.0))
    ax.plot(s["space_share"] * 100, s["eoq_scaled"] / 1000, "o-", color="#888888", label="EOQ scaled to fit (baseline)")
    ax.plot(s["space_share"] * 100, s["optimised"] / 1000, "s-", color="#1f4e79", label="Optimised (PuLP)")
    ax.axhline(r["plain_cost"] / 1000, ls="--", color="#c0392b", lw=1, label="EOQ with no limits (breaks both limits)")
    ax.axvline(SPACE_SHARE * 100, ls=":", color="black", lw=1)
    ax.text(SPACE_SHARE * 100 + 1, ax.get_ylim()[1] * 0.97, "main case", va="top", fontsize=8)
    ax.set_xlabel("Warehouse space limit (% of the space plain EOQ needs)")
    ax.set_ylabel("Ordering + holding cost (US$ thousand / year)")
    ax.set_title(f"Reorder cost under a budget limit ({BUDGET_SHARE:.0%} of EOQ capital) and a space limit", fontsize=10)
    ax.grid(alpha=0.3)
    ax.legend(fontsize=8, frameon=False)
    fig.tight_layout()
    fig.savefig(PLOTS / "reorder_cost_vs_space.png", dpi=200)
    plt.close(fig)


def plot_routes(r: dict) -> None:
    points, nn, opt, row = r["plot"]
    fig, axes = plt.subplots(1, 2, figsize=(11, 5.4), sharex=True, sharey=True)
    cmap = plt.get_cmap("tab10")
    for ax, routes, title, trucks, km in ((axes[0], nn, "Nearest customer next (baseline)", row["nn_trucks"], row["nn_km"]),
                                          (axes[1], opt, "Optimised (OR-Tools)", row["opt_trucks"], row["opt_km"])):
        for k, route in enumerate(routes):
            path = points[[0, *route, 0]]
            ax.plot(path[:, 0], path[:, 1], "-", color=cmap(k % 10), lw=1.2)
        ax.scatter(points[1:, 0], points[1:, 1], s=10, color="black", zorder=3)
        ax.scatter([0], [0], marker="*", s=220, color="#c0392b", zorder=4, label="depot")
        ax.set_title(f"{title}\n{trucks} trucks, {km:,.0f} km", fontsize=10)
        ax.set_aspect("equal")
        ax.set_xlabel("km (made-up coordinates)")
        ax.grid(alpha=0.2)
    axes[0].set_ylabel("km (made-up coordinates)")
    axes[0].legend(loc="lower left", fontsize=8, frameon=False)
    fig.suptitle(f"Deliveries on {row['day']}: {row['customers']} customers, {row['load_kg']:,.0f} kg, "
                 f"truck capacity {TRUCK_CAPACITY_KG:,} kg", fontsize=11)
    fig.tight_layout()
    fig.savefig(PLOTS / f"routes_{row['day']}.png", dpi=200)
    plt.close(fig)


def write_summary(r: dict, v: dict) -> None:
    rows = r["rows"]
    lines = ["# Optimisation results", "",
             f"Generated by `run.py`. Reorder: {r['products']} products, {r['annual_units']:,} units sold in the 12 months "
             f"to 31 May 2016; budget limit US${r['budget']:,.0f}, space limit {r['space']:,.0f} kg. "
             f"Solver: {r['solver']['status']}, {r['solver']['variables']:,} binary variables, {r['solver']['seconds']} s.", "",
             "## Reorder quantities", "",
             "| Method | Ordering cost / yr | Holding cost / yr | Total / yr | Budget used | Space used | Within limits |",
             "|---|---:|---:|---:|---:|---:|---|"]
    for name, x in rows.items():
        ok = x["budget_used"] <= r["budget"] * 1.000001 and x["space_used"] <= r["space"] * 1.000001
        lines.append(f"| {name} | ${x['ordering']:,.0f} | ${x['holding']:,.0f} | ${x['total']:,.0f} | "
                     f"{x['budget_used'] / r['budget']:.0%} | {x['space_used'] / r['space']:.0%} | {'yes' if ok else 'no'} |")
    base, opt = rows["EOQ scaled to fit"]["total"], rows["Optimised (PuLP)"]["total"]
    lines += ["", f"Optimised against EOQ scaled to fit: **{(base - opt) / base:.1%} lower cost** (${base - opt:,.0f} a year).", ""]
    d = v["days"]
    one = d[d["day"] == PLOT_DAY].iloc[0]
    tot = d[["customers", "nn_trucks", "nn_km", "opt_trucks", "opt_km", "min_trucks"]].sum()
    lines += ["## Delivery routes", "",
              "| Case | Method | Trucks | Distance (km) |", "|---|---|---:|---:|",
              f"| {PLOT_DAY} ({one['customers']} customers) | Nearest customer next | {one['nn_trucks']} | {one['nn_km']:,.1f} |",
              f"| | Optimised (OR-Tools) | {one['opt_trucks']} | {one['opt_km']:,.1f} |",
              f"| All {len(d)} delivery days of May 2016 ({int(tot['customers']):,} customer stops) | Nearest customer next | {int(tot['nn_trucks'])} | {tot['nn_km']:,.1f} |",
              f"| | Optimised (OR-Tools) | {int(tot['opt_trucks'])} | {tot['opt_km']:,.1f} |", "",
              f"Distance saved: {(one['nn_km'] - one['opt_km']) / one['nn_km']:.1%} on {PLOT_DAY}, "
              f"{(tot['nn_km'] - tot['opt_km']) / tot['nn_km']:.1%} over May 2016 "
              f"(range {((d['nn_km'] - d['opt_km']) / d['nn_km']).min():.1%} to {((d['nn_km'] - d['opt_km']) / d['nn_km']).max():.1%} per day). "
              f"Truck-days: {int(tot['nn_trucks'])} against {int(tot['opt_trucks'])}; the capacity lower bound is {int(tot['min_trucks'])}.", ""]
    (RESULTS / "summary.md").write_text("\n".join(lines))
    js = {"reorder": {k: v2 for k, v2 in r.items() if k not in ("sweep", "rows")} | {"rows": rows},
          "routing": {"days": d.to_dict("records")}}
    (RESULTS / "summary.json").write_text(json.dumps(js, indent=2, default=float))
    print("\n".join(lines))


if __name__ == "__main__":
    RESULTS.mkdir(exist_ok=True)
    PLOTS.mkdir(exist_ok=True)
    r = reorder()
    plot_reorder(r)
    v = routing()
    plot_routes(v)
    write_summary(r, v)
