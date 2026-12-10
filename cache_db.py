"""Локальное кэширование данных Wikidata в SQLite."""

import json
import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from config import CACHE_TTL_SECONDS, DB_PATH


class CacheDB:
    """Обёртка над SQLite для кэширования поиска, исполнителей и связей P737."""

    def __init__(self, db_path: Path = DB_PATH, ttl_seconds: int = CACHE_TTL_SECONDS) -> None:
        self.db_path = db_path
        self.ttl_seconds = ttl_seconds
        self.init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=15)
        conn.row_factory = sqlite3.Row
        return conn

    def init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS search_cache (
                    query_key TEXT PRIMARY KEY,
                    results_json TEXT NOT NULL,
                    updated_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS artists (
                    qid TEXT PRIMARY KEY,
                    label TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    genres TEXT NOT NULL DEFAULT '',
                    country TEXT NOT NULL DEFAULT '',
                    start_year TEXT NOT NULL DEFAULT '',
                    wikipedia_url TEXT NOT NULL DEFAULT '',
                    metadata_complete INTEGER NOT NULL DEFAULT 0,
                    updated_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS fetched_nodes (
                    qid TEXT PRIMARY KEY,
                    fetched_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS influences (
                    source_qid TEXT NOT NULL,
                    target_qid TEXT NOT NULL,
                    statement_url TEXT NOT NULL DEFAULT '',
                    references_json TEXT NOT NULL DEFAULT '[]',
                    updated_at REAL NOT NULL,
                    PRIMARY KEY (source_qid, target_qid)
                );

                CREATE INDEX IF NOT EXISTS idx_influences_source ON influences(source_qid);
                CREATE INDEX IF NOT EXISTS idx_influences_target ON influences(target_qid);
                """
            )

    def _is_fresh(self, timestamp: float) -> bool:
        return (time.time() - timestamp) < self.ttl_seconds

    def clear_all(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                DELETE FROM search_cache;
                DELETE FROM artists;
                DELETE FROM fetched_nodes;
                DELETE FROM influences;
                """
            )

    def get_search_results(self, query_key: str) -> Optional[List[Dict[str, Any]]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT results_json, updated_at FROM search_cache WHERE query_key = ?",
                (query_key,),
            ).fetchone()
        if row and self._is_fresh(row["updated_at"]):
            return json.loads(row["results_json"])
        return None

    def save_search_results(self, query_key: str, results: List[Dict[str, Any]]) -> None:
        now = time.time()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO search_cache (query_key, results_json, updated_at)
                VALUES (?, ?, ?)
                """,
                (query_key, json.dumps(results, ensure_ascii=False), now),
            )

    def upsert_artist_stub(self, qid: str, label: str, description: str = "") -> None:
        now = time.time()
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT qid, metadata_complete FROM artists WHERE qid = ?",
                (qid,),
            ).fetchone()
            if existing is None:
                conn.execute(
                    """
                    INSERT INTO artists (qid, label, description, metadata_complete, updated_at)
                    VALUES (?, ?, ?, 0, ?)
                    """,
                    (qid, label, description, now),
                )
            elif existing["metadata_complete"] == 0:
                conn.execute(
                    """
                    UPDATE artists
                    SET label = COALESCE(NULLIF(?, ''), label),
                        description = COALESCE(NULLIF(?, ''), description),
                        updated_at = ?
                    WHERE qid = ?
                    """,
                    (label, description, now, qid),
                )

    def save_artist_metadata(self, artist: Dict[str, Any]) -> None:
        now = time.time()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO artists (
                    qid, label, description, genres, country,
                    start_year, wikipedia_url, metadata_complete, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (
                    artist["qid"],
                    artist.get("label") or artist["qid"],
                    artist.get("description", ""),
                    artist.get("genres", ""),
                    artist.get("country", ""),
                    artist.get("start_year", ""),
                    artist.get("wikipedia_url", ""),
                    now,
                ),
            )

    def get_artists(self, qids: List[str], require_complete: bool = False) -> Dict[str, Dict[str, Any]]:
        if not qids:
            return {}
        placeholders = ",".join("?" for _ in qids)
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM artists WHERE qid IN ({placeholders})",
                qids,
            ).fetchall()

        result: Dict[str, Dict[str, Any]] = {}
        for row in rows:
            if not self._is_fresh(row["updated_at"]):
                continue
            if require_complete and not row["metadata_complete"]:
                continue
            result[row["qid"]] = dict(row)
        return result

    def is_node_fetched(self, qid: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT fetched_at FROM fetched_nodes WHERE qid = ?",
                (qid,),
            ).fetchone()
        return bool(row and self._is_fresh(row["fetched_at"]))

    def mark_nodes_fetched(self, qids: List[str]) -> None:
        now = time.time()
        with self._connect() as conn:
            conn.executemany(
                "INSERT OR REPLACE INTO fetched_nodes (qid, fetched_at) VALUES (?, ?)",
                [(qid, now) for qid in qids],
            )

    def save_influences(self, edges: List[Dict[str, Any]]) -> None:
        if not edges:
            return
        now = time.time()
        with self._connect() as conn:
            for edge in edges:
                src = edge["source_qid"]
                tgt = edge["target_qid"]
                new_refs = edge.get("references", [])
                stmt_url = edge.get("statement_url", "")

                existing = conn.execute(
                    "SELECT references_json, statement_url FROM influences WHERE source_qid = ? AND target_qid = ?",
                    (src, tgt),
                ).fetchone()

                if existing:
                    old_refs = json.loads(existing["references_json"])
                    merged_refs = _merge_references(old_refs, new_refs)
                    final_stmt_url = stmt_url or existing["statement_url"]
                else:
                    merged_refs = _merge_references([], new_refs)
                    final_stmt_url = stmt_url

                conn.execute(
                    """
                    INSERT OR REPLACE INTO influences (
                        source_qid, target_qid, statement_url, references_json, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (src, tgt, final_stmt_url, json.dumps(merged_refs, ensure_ascii=False), now),
                )

    def get_node_edges(self, qid: str) -> Dict[str, List[Dict[str, Any]]]:
        with self._connect() as conn:
            incoming_rows = conn.execute(
                "SELECT * FROM influences WHERE target_qid = ?",
                (qid,),
            ).fetchall()
            outgoing_rows = conn.execute(
                "SELECT * FROM influences WHERE source_qid = ?",
                (qid,),
            ).fetchall()

        return {
            "incoming": [_row_to_edge(r) for r in incoming_rows],
            "outgoing": [_row_to_edge(r) for r in outgoing_rows],
        }


def _row_to_edge(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "source_qid": row["source_qid"],
        "target_qid": row["target_qid"],
        "statement_url": row["statement_url"],
        "references": json.loads(row["references_json"]),
    }


def _merge_references(
    refs_a: List[Dict[str, str]], refs_b: List[Dict[str, str]]
) -> List[Dict[str, str]]:
    seen = set()
    merged: List[Dict[str, str]] = []
    for ref in refs_a + refs_b:
        key = (
            ref.get("ref_url", ""),
            ref.get("ref_title", ""),
            ref.get("stated_in_qid", ""),
            ref.get("imported_from_qid", ""),
            ref.get("import_url", ""),
        )
        if any(key) and key not in seen:
            seen.add(key)
            merged.append(ref)
    return merged
