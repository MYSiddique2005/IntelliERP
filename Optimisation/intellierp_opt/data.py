"""Loads the IntelliERP dataset (Wide World Importers, see ../Data/README.md) for the two optimisations.

Source data used: sales order lines and orders (demand, delivery days, customers), products (unit cost
paid to the supplier, pack size, weight) and suppliers. The source has no customer coordinates, so
`customer_coordinates` makes them up (see that function).
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

DATA = Path(__file__).resolve().parents[2] / "Data"

# The last 12 months of the data, the same window the IntelliERP system loads.
WINDOW_START = pd.Timestamp("2015-06-01")
WINDOW_END = pd.Timestamp("2016-05-31")


def products() -> pd.DataFrame:
    """One row per product: id, name, supplier, unit cost, pack size (units per outer), weight per unit."""
    erp = pd.read_csv(DATA / "processed/erp/products.csv")[["id", "name", "supplier_id", "unit_cost"]]
    src = pd.read_csv(DATA / "cleaned/products.csv")[["product_id", "quantity_per_outer", "typical_weight_per_unit_kg"]]
    src["id"] = src["product_id"].map(lambda n: f"P{n:03d}")
    out = erp.merge(src.drop(columns="product_id"), on="id", how="inner")
    return out.rename(columns={"quantity_per_outer": "pack", "typical_weight_per_unit_kg": "kg_per_unit"})


def suppliers() -> pd.DataFrame:
    return pd.read_csv(DATA / "processed/erp/suppliers.csv")[["id", "name"]]


def sales_lines() -> pd.DataFrame:
    """Every sales order line with its customer, order date and expected delivery date."""
    lines = pd.read_csv(DATA / "cleaned/sales_order_lines.csv", usecols=["order_id", "product_id", "quantity"])
    orders = pd.read_csv(DATA / "cleaned/sales_orders.csv", usecols=["order_id", "customer_id", "order_date", "expected_delivery_date"],
                         parse_dates=["order_date", "expected_delivery_date"])
    out = lines.merge(orders, on="order_id", how="inner")
    out["product"] = out["product_id"].map(lambda n: f"P{n:03d}")
    return out


def annual_demand(lines: pd.DataFrame | None = None) -> pd.Series:
    """Units sold per product over the 12-month window (orders dated in the window)."""
    lines = sales_lines() if lines is None else lines
    window = lines[(lines["order_date"] >= WINDOW_START) & (lines["order_date"] <= WINDOW_END)]
    return window.groupby("product")["quantity"].sum().rename("annual_demand")


def daily_deliveries(day: str | pd.Timestamp, lines: pd.DataFrame | None = None) -> pd.DataFrame:
    """The load in kg each customer receives on one delivery day (from the dataset's order lines due that day)."""
    lines = sales_lines() if lines is None else lines
    weight = products().set_index("id")["kg_per_unit"]
    due = lines[lines["expected_delivery_date"] == pd.Timestamp(day)].copy()
    due["kg"] = due["quantity"] * due["product"].map(weight)
    return due.groupby("customer_id", as_index=False)["kg"].sum()


def customer_coordinates(customer_ids, radius_km: float = 50.0, seed: int = 42) -> pd.DataFrame:
    """MADE-UP coordinates in km around a depot at (0, 0).

    The source records only each customer's city name (customers are spread across the United States),
    with no latitude or longitude. To plan a day's van deliveries, every customer is given a fixed,
    reproducible position, uniformly spread over a disc of `radius_km` around the depot. A customer
    keeps the same position on every day. Distances are straight-line km on this plane.
    """
    all_ids = sorted(pd.read_csv(DATA / "cleaned/customers.csv", usecols=["customer_id"])["customer_id"])
    rng = np.random.default_rng(seed)
    r = radius_km * np.sqrt(rng.random(len(all_ids)))
    a = 2 * np.pi * rng.random(len(all_ids))
    table = pd.DataFrame({"customer_id": all_ids, "x_km": r * np.cos(a), "y_km": r * np.sin(a)}).set_index("customer_id")
    return table.loc[list(customer_ids)].reset_index()
