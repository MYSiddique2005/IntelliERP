"""One day's deliveries: fewest trucks, then fewest kilometres, with a load limit per truck.

Input: the depot at (0, 0), each customer's position (km) and load (kg). Every truck starts and ends at
the depot and carries at most `capacity_kg`.

`nearest_neighbour` is the simple baseline: a truck leaves the depot, always drives to the nearest
customer whose load still fits, and goes back when no remaining customer fits; then the next truck
starts. `optimise` solves the capacitated vehicle routing problem with Google OR-Tools: a large fixed
cost per truck used makes it minimise the number of trucks first and the distance second; it starts
from a cheapest-arc solution and improves it with guided local search for a fixed time.
"""
from __future__ import annotations

import math

import numpy as np
from ortools.constraint_solver import pywrapcp, routing_enums_pb2


def distance_matrix(xy: np.ndarray) -> np.ndarray:
    """Straight-line km between all points (row 0 is the depot)."""
    d = xy[:, None, :] - xy[None, :, :]
    return np.sqrt((d ** 2).sum(axis=2))


def route_km(route: list[int], dist: np.ndarray) -> float:
    """Length of depot -> route -> depot."""
    path = [0, *route, 0]
    return float(sum(dist[a, b] for a, b in zip(path, path[1:])))


def nearest_neighbour(dist: np.ndarray, load: np.ndarray, capacity: float) -> list[list[int]]:
    """Routes as lists of node indices (1..n), built greedily."""
    unserved = set(range(1, len(load)))
    routes = []
    while unserved:
        here, left, route = 0, capacity, []
        while True:
            fits = [c for c in unserved if load[c] <= left]
            if not fits:
                break
            nxt = min(fits, key=lambda c: (dist[here, c], c))
            route.append(nxt)
            unserved.remove(nxt)
            left -= load[nxt]
            here = nxt
        if not route:
            raise ValueError("a customer's load exceeds the truck capacity")
        routes.append(route)
    return routes


def optimise(dist: np.ndarray, load: np.ndarray, capacity: float, max_trucks: int,
             seconds: int = 10, truck_cost_km: float = 1000.0) -> list[list[int]]:
    """Capacitated vehicle routing with OR-Tools. Distances are handled in metres, loads in whole kg."""
    n = len(load)
    metres = np.rint(dist * 1000).astype(int)
    kg = [int(math.ceil(v)) for v in load]
    manager = pywrapcp.RoutingIndexManager(n, max_trucks, 0)
    routing = pywrapcp.RoutingModel(manager)

    def arc(i, j):
        return int(metres[manager.IndexToNode(i), manager.IndexToNode(j)])

    arc_cb = routing.RegisterTransitCallback(arc)
    routing.SetArcCostEvaluatorOfAllVehicles(arc_cb)
    routing.SetFixedCostOfAllVehicles(int(truck_cost_km * 1000))   # one truck costs more than any km saved
    demand_cb = routing.RegisterUnaryTransitCallback(lambda i: kg[manager.IndexToNode(i)])
    routing.AddDimensionWithVehicleCapacity(demand_cb, 0, [int(capacity)] * max_trucks, True, "load")

    params = pywrapcp.DefaultRoutingSearchParameters()
    params.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    params.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    params.time_limit.seconds = seconds
    solution = routing.SolveWithParameters(params)
    if solution is None:
        raise RuntimeError("OR-Tools found no solution")
    routes = []
    for v in range(max_trucks):
        i, route = routing.Start(v), []
        i = solution.Value(routing.NextVar(i))
        while not routing.IsEnd(i):
            route.append(manager.IndexToNode(i))
            i = solution.Value(routing.NextVar(i))
        if route:
            routes.append(route)
    return routes


def summary(routes: list[list[int]], dist: np.ndarray, load: np.ndarray) -> dict:
    return {"trucks": len(routes), "km": sum(route_km(r, dist) for r in routes),
            "max_load_kg": max(float(load[r].sum()) for r in routes)}
