#!/usr/bin/env python3
"""Deterministic layered layout shared by IR validation and SVG construction."""
from __future__ import annotations

import copy
from collections import defaultdict, deque
from typing import Any


def _ranks(ir: dict[str, Any]) -> tuple[dict[str, int], list[str]]:
    nodes = {item["id"]: item for item in ir.get("nodes", []) if isinstance(item, dict) and "id" in item}
    incoming = {node_id: 0 for node_id in nodes}
    outgoing: dict[str, list[str]] = defaultdict(list)
    predecessors: dict[str, list[str]] = defaultdict(list)
    cycle_errors: list[str] = []
    for edge in ir.get("edges", []):
        if not isinstance(edge, dict) or edge.get("loop"):
            continue
        source, target = edge.get("from"), edge.get("to")
        if source not in nodes or target not in nodes or source == target:
            continue
        outgoing[source].append(target)
        predecessors[target].append(source)
        incoming[target] += 1
    queue = deque(sorted(node_id for node_id, degree in incoming.items() if degree == 0))
    order: list[str] = []
    while queue:
        current = queue.popleft()
        order.append(current)
        for target in sorted(outgoing[current]):
            incoming[target] -= 1
            if incoming[target] == 0:
                queue.append(target)
    if len(order) != len(nodes):
        cyclic = sorted(node_id for node_id, degree in incoming.items() if degree > 0)
        cycle_errors.append("Non-loop edges contain a cycle involving: " + ", ".join(cyclic))
        order.extend(cyclic)
    ranks = {
        node_id: int(item["rank"]) for node_id, item in nodes.items()
        if "rank" in item and isinstance(item["rank"], int) and not isinstance(item["rank"], bool)
    }
    for node_id in order:
        if node_id in ranks:
            continue
        previous = [ranks.get(parent, 0) + 1 for parent in predecessors[node_id]]
        ranks[node_id] = max(previous, default=0)
    return ranks, cycle_errors


def compute_layout(ir: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Return a positioned deep copy and non-destructive layout warnings."""
    result = copy.deepcopy(ir)
    canvas = result.setdefault("canvas", {})
    width = float(canvas.get("width", 1600))
    height = float(canvas.get("height", 900))
    nodes = result.setdefault("nodes", [])
    by_id = {item.get("id"): item for item in nodes}
    ranks, cycle_errors = _ranks(result)
    warnings: list[dict[str, Any]] = [
        {"code": "layout_cycle", "message": message} for message in cycle_errors
    ]
    for node in nodes:
        node.setdefault("w", 190)
        node.setdefault("h", 88)
        node["rank"] = ranks.get(node.get("id"), 0)
    automatic = [node for node in nodes if any(key not in node for key in ("x", "y"))]
    max_rank = max(ranks.values(), default=0)
    margin_x = float(canvas.get("margin_x", 90))
    margin_top = float(canvas.get("margin_top", 120 if result.get("title") else 70))
    margin_bottom = float(canvas.get("margin_bottom", 95 if result.get("legends") else 60))
    usable_width = max(100.0, width - 2 * margin_x)
    usable_height = max(100.0, height - margin_top - margin_bottom)
    per_rank: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for node in nodes:
        per_rank[int(node["rank"])].append(node)
    max_node_width = max((float(node["w"]) for node in nodes), default=190)
    for rank, rank_nodes in per_rank.items():
        center_x = (
            margin_x + max_node_width / 2 + (usable_width - max_node_width) * rank / max_rank
            if max_rank else width / 2
        )
        for node in rank_nodes:
            if node in automatic:
                node["x"] = center_x - float(node["w"]) / 2
        ordered = sorted(rank_nodes, key=lambda item: (item.get("y", float("inf")), str(item.get("id"))))
        auto_ordered = [node for node in ordered if node in automatic]
        for index, node in enumerate(auto_ordered):
            slot_height = usable_height / max(1, len(rank_nodes))
            node["y"] = margin_top + slot_height * (index + 0.5) - float(node["h"]) / 2
        if len(rank_nodes) > 8:
            warnings.append({
                "code": "dense_rank",
                "message": f"Rank {rank} contains {len(rank_nodes)} nodes; inspect vertical spacing.",
                "target_ids": [str(node.get("id")) for node in rank_nodes],
            })
    for group in result.setdefault("groups", []):
        if all(key in group for key in ("x", "y", "w", "h")):
            continue
        members = [node for node in nodes if node.get("group") == group.get("id") and node.get("id") in by_id]
        if not members:
            warnings.append({
                "code": "empty_group",
                "message": f"Group {group.get('id')} has no positioned members or explicit bounds.",
                "target_ids": [str(group.get("id"))],
            })
            continue
        padding = float(group.get("padding", 28))
        x0 = min(float(node["x"]) for node in members) - padding
        y0 = min(float(node["y"]) for node in members) - padding - 20
        x1 = max(float(node["x"]) + float(node["w"]) for node in members) + padding
        y1 = max(float(node["y"]) + float(node["h"]) for node in members) + padding
        group.update({"x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0})
    return result, warnings
