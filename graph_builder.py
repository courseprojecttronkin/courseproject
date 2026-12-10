"""Построение ориентированного графа музыкальных влияний на базе NetworkX."""

from collections import deque
from typing import Any, Dict, Set, Tuple

import networkx as nx

from cache_db import CacheDB
from wikidata_client import WikidataClient


def build_influence_graph(
    root_qid: str,
    depth: int,
    direction_mode: str,
    max_nodes: int,
    client: WikidataClient,
    db: CacheDB,
) -> Tuple[nx.DiGraph, Dict[str, Any]]:
    visited_nodes: Set[str] = {root_qid}
    frontier_in: Set[str] = set()
    frontier_out: Set[str] = set()

    if direction_mode in ("both", "incoming"):
        frontier_in.add(root_qid)
    if direction_mode in ("both", "outgoing"):
        frontier_out.add(root_qid)

    collected_edges: Dict[Tuple[str, str], Dict[str, Any]] = {}
    api_stats = {"requested": 0, "from_cache": 0, "fetched": 0}
    limit_reached = False

    for _ in range(depth):
        to_expand = list(frontier_in | frontier_out)
        if not to_expand:
            break

        batch_stats = client.ensure_neighbourhood(to_expand)
        api_stats["requested"] += batch_stats["requested"]
        api_stats["from_cache"] += batch_stats["from_cache"]
        api_stats["fetched"] += batch_stats["fetched"]

        next_in: Set[str] = set()
        next_out: Set[str] = set()

        for qid in to_expand:
            node_edges = db.get_node_edges(qid)

            if qid in frontier_in:
                for edge in node_edges["incoming"]:
                    src = edge["source_qid"]
                    if src not in visited_nodes:
                        if len(visited_nodes) >= max_nodes:
                            limit_reached = True
                            continue
                        visited_nodes.add(src)
                        next_in.add(src)
                    collected_edges[(src, edge["target_qid"])] = edge

            if qid in frontier_out:
                for edge in node_edges["outgoing"]:
                    tgt = edge["target_qid"]
                    if tgt not in visited_nodes:
                        if len(visited_nodes) >= max_nodes:
                            limit_reached = True
                            continue
                        visited_nodes.add(tgt)
                        next_out.add(tgt)
                    collected_edges[(edge["source_qid"], tgt)] = edge

        frontier_in = next_in
        frontier_out = next_out

    for qid in list(visited_nodes):
        node_edges = db.get_node_edges(qid)
        for edge in node_edges["incoming"] + node_edges["outgoing"]:
            src, tgt = edge["source_qid"], edge["target_qid"]
            if src in visited_nodes and tgt in visited_nodes:
                collected_edges[(src, tgt)] = edge

    metadata_map = client.ensure_artists_metadata(list(visited_nodes))

    graph = nx.DiGraph()
    for qid in visited_nodes:
        meta = metadata_map.get(qid, {"qid": qid, "label": qid})
        graph.add_node(qid, **meta)

    for (src, tgt), edge in collected_edges.items():
        if src in graph and tgt in graph:
            graph.add_edge(
                src,
                tgt,
                statement_url=edge.get("statement_url", f"https://www.wikidata.org/wiki/{tgt}#P737"),
                references=edge.get("references", []),
            )

    ancestors = _bfs_reachable(graph, root_qid, reverse=True)
    descendants = _bfs_reachable(graph, root_qid, reverse=False)

    for qid in graph.nodes:
        if qid == root_qid:
            role = "root"
        elif qid in ancestors and qid in descendants:
            role = "both"
        elif qid in ancestors:
            role = "influencer"
        elif qid in descendants:
            role = "follower"
        else:
            role = "other"
        graph.nodes[qid]["role"] = role

    for src, tgt in graph.edges:
        if tgt == root_qid or (src in ancestors and (tgt in ancestors or tgt == root_qid)):
            edge_role = "influencer"
        elif src == root_qid or (tgt in descendants and (src in descendants or src == root_qid)):
            edge_role = "follower"
        else:
            edge_role = "other"
        graph.edges[src, tgt]["edge_role"] = edge_role

    build_info = {
        "node_count": graph.number_of_nodes(),
        "edge_count": graph.number_of_edges(),
        "direct_influencers": graph.in_degree(root_qid),
        "direct_followers": graph.out_degree(root_qid),
        "limit_reached": limit_reached,
        "api_stats": api_stats,
    }
    return graph, build_info


def _bfs_reachable(graph: nx.DiGraph, start: str, reverse: bool = False) -> Set[str]:
    visited: Set[str] = set()
    queue = deque([start])
    while queue:
        curr = queue.popleft()
        neighbors = graph.predecessors(curr) if reverse else graph.successors(curr)
        for nxt in neighbors:
            if nxt != start and nxt not in visited:
                visited.add(nxt)
                queue.append(nxt)
    return visited
