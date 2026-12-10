"""Скрипт проверки работы клиента Wikidata и графопостроителя на реальных артистах."""

from cache_db import CacheDB
from graph_builder import build_influence_graph
from wikidata_client import WikidataClient

TEST_ARTISTS = ["Kanye West", "Radiohead", "MF DOOM", "Kendrick Lamar"]


def run_checks() -> None:
    db = CacheDB()
    client = WikidataClient(db)

    for name in TEST_ARTISTS:
        print("=" * 70)
        print(f"Проверка исполнителя: {name}")
        candidates = client.search_artists(name, limit=5)
        assert len(candidates) > 0, f"Не найдены кандидаты для {name}"

        top = candidates[0]
        print(f"Выбран: {top['label']} [{top['qid']}] — {top['description']}")

        graph, info = build_influence_graph(
            root_qid=top["qid"],
            depth=2,
            direction_mode="both",
            max_nodes=50,
            client=client,
            db=db,
        )
        print(
            f"Граф (depth=2): узлов={info['node_count']}, рёбер={info['edge_count']}, "
            f"повлияли={info['direct_influencers']}, последователи={info['direct_followers']}"
        )

        assert top["qid"] in graph.nodes
        assert len(set(graph.nodes)) == graph.number_of_nodes()
        assert len(set(graph.edges)) == graph.number_of_edges()

        for src, tgt, attrs in list(graph.edges(data=True))[:5]:
            refs = attrs.get("references", [])
            ext_count = sum(1 for r in refs if r.get("ref_url") or r.get("stated_in_qid"))
            src_name = graph.nodes[src].get("label", src)
            tgt_name = graph.nodes[tgt].get("label", tgt)
            print(
                f"  {src_name} ({src}) -> {tgt_name} ({tgt}) | "
                f"всего ссылок: {len(refs)}, внешних: {ext_count}"
            )

    print("=" * 70)
    print("Все проверки завершены успешно.")


if __name__ == "__main__":
    run_checks()