# Optimisation: reorder quantities and delivery routes

Two small optimisations on IntelliERP's own data (Wide World Importers, see [`../Data/README.md`](../Data/README.md)),
each compared with the simple method a planner would otherwise use.

| Part | Tool | Decides | Baseline |
|---|---|---|---|
| Reorder quantities | PuLP (HiGHS solver) | How much of each product to order at a time, within a budget and a warehouse-space limit | The standard EOQ formula, scaled down until it fits both limits |
| Delivery routes | Google OR-Tools | Which truck visits which customers, in what order, with fewest trucks and kilometres | "Nearest customer next" |

Everything below was produced by `run.py`; the numbers are in [`results/summary.md`](results/summary.md).

## Results

### Reorder quantities

227 products, 2,977,914 units sold in the 12 months to 31 May 2016. Budget limit US$573,100 and space
limit 66,686 kg (50% and 40% of what plain EOQ would need; see the assumptions below).

| Method | Ordering cost / yr | Holding cost / yr | Total / yr | Budget used | Space used | Within limits |
|---|---:|---:|---:|---:|---:|---|
| EOQ, no limits | $143,275 | $143,275 | $286,550 | 200% | 250% | no |
| EOQ scaled to fit (baseline) | $359,174 | $57,176 | $416,350 | 80% | 100% | yes |
| **Optimised (PuLP)** | $296,304 | $71,637 | **$367,942** | 100% | 100% | yes |

The optimised quantities cost **11.6% less** than the scaled EOQ (US$48,408 a year) under the same two
limits. The solver proved the result optimal (53,956 binary variables, about 6 seconds).

![Reorder cost as the space limit tightens](plots/reorder_cost_vs_space.png)

The plot repeats the comparison for space limits from 20% to 100%. The gain grows as space gets tighter
(24.1% at 20%). From about 50% upwards only the budget binds, and then the scaled EOQ is already optimal:
when the limit is on money and the holding cost is a share of money, shrinking every EOQ by the same
factor is exactly the textbook optimum. The optimiser gains when the space limit binds as well, because
space (kg) is not proportional to cost: it cuts heavy, cheap products harder and keeps light, expensive
ones closer to their EOQ, which the uniform scaling cannot do.

### Delivery routes

Truck capacity 2,500 kg. Every delivery weekday of May 2016 (22 days, 1,769 customer stops), with each
day's customers and loads (kg from the dataset's order lines). The customer positions are made up; see
below.

| Case | Method | Trucks | Distance (km) |
|---|---|---:|---:|
| 31 May 2016 (71 customers, 10,330 kg) | Nearest customer next | 5 | 1,092.6 |
| | **Optimised (OR-Tools)** | 5 | **722.2** |
| All 22 days of May 2016 | Nearest customer next | 160 | 31,065.4 |
| | **Optimised (OR-Tools)** | 160 | **20,342.0** |

OR-Tools drove **34.5% fewer kilometres** over the month (33.9% on 31 May; between 21.5% and 43.9% on
single days). It used the same number of trucks as the baseline: with a weight limit the baseline already
reaches the minimum on 21 of the 22 days (total 160 truck-days against a capacity lower bound of 159), so
the saving here is distance, not trucks.

![Routes on 31 May 2016: nearest customer next against OR-Tools](plots/routes_2016-05-31.png)

## Data used

| From IntelliERP | Used for |
|---|---|
| Sales order lines and orders (`Data/cleaned/`) | Annual demand per product; each day's deliveries (customer, quantity, expected delivery date) |
| Products (`Data/processed/erp/products.csv`, `Data/cleaned/products.csv`) | Unit cost paid to the supplier, pack size (units per outer), weight per unit |
| Suppliers | Which supplier each product comes from (in `results/reorder_products.csv`) |
| Customers | The customers of each delivery day |

## Assumptions

These are not in the data and are stated here so the results can be read correctly.

- **Customer locations are made up.** The source records only each customer's city name, spread across
  the United States, with no coordinates. Each customer is given a fixed position, drawn once at random
  (seed 42) from a disc of 50 km around a depot at the centre, and keeps it on every day. Distances are
  straight-line kilometres on that plane, not road distances. The orders, customers and loads come from the dataset;
  the geography is made up.
- **Ordering cost** S = US$40 per order (administration, receiving, inspection) and **holding rate**
  h = 25% of unit cost per year. Neither is in the data.
- **Budget and space limits** are set relative to plain EOQ: budget 50% of the capital EOQ would tie up,
  space 40% of the storage it would need, so that both limits bind. The budget is the textbook
  multi-item form, the stock value if every order arrived at once (sum of unit cost x order quantity).
- **Space is measured in kg** (storage load), because the data has a weight per unit but no volumes.
- **Truck capacity** is 2,500 kg, a light delivery truck; the largest single customer load in the 12
  months is 2,312 kg, so every customer fits on one truck.

## How it works

**Reorder (`intellierp_opt/reorder.py`).** For each product, ordering Q units at a time costs
S x D / Q a year in orders and h x c x Q / 2 in holding. EOQ = sqrt(2 S D / (h c)) minimises this per
product but ignores the shared limits. The baseline shrinks all EOQs by one factor (found by bisection,
rounded down to whole outers) until both limits hold. The optimiser is a mixed-integer program in PuLP:
each product chooses one order quantity from its candidates (whole outers for 1 to 365 orders a year,
plus a fine grid around its EOQ, so every scaled EOQ is also a choice), one binary variable per candidate,
minimising total cost subject to the budget and space limits. HiGHS solves it to proven optimality.

**Routes (`intellierp_opt/routing.py`).** The baseline sends a truck to the nearest customer whose load
still fits, until none fits, then returns and starts the next truck. The optimiser is a capacitated
vehicle routing model in OR-Tools: a fixed cost per truck used (worth 1,000 km) makes it minimise trucks
first and distance second; it starts from a cheapest-arc solution and improves it with guided local
search for 10 seconds per day. This is a heuristic search, so the result is good but not proven optimal,
and repeated runs can differ by a few kilometres.

## Run it

```bash
cd Optimisation
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python run.py            # writes results/ and plots/, about 5 minutes
.venv/bin/python -m pytest -q      # 7 tests
```

| File | Content |
|---|---|
| `results/summary.md`, `results/summary.json` | The two results tables |
| `results/reorder_products.csv` | Per product: demand, cost, pack, EOQ, scaled EOQ, optimised quantity |
| `results/reorder_space_sweep.csv` | The data behind the reorder plot |
| `results/routing_days.csv` | Per day: customers, load, trucks and km for both methods |
| `plots/reorder_cost_vs_space.png`, `plots/routes_2016-05-31.png` | The two plots |

## Limitations

- The routing geography is invented, so the kilometres show how much the method saves on these
  deliveries, not what Wide World Importers' trucks would actually drive. Real coordinates (geocoded
  addresses) and a road-distance matrix would replace `customer_coordinates` and `distance_matrix`.
- Ordering cost, holding rate, limits and truck capacity are assumptions; the size of the reorder saving
  depends on how tight the space limit is (see the plot).
- Demand is treated as steady over the year (the EOQ model); there is no safety stock, lead time or
  quantity discount in the reorder model, and no time windows or driver hours in the routing model.
- This section is separate from the running ERP: it reads the dataset files, not the live database.
