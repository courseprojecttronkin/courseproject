"""Клиент для работы с Wikidata Search API и Wikidata SPARQL Query Service."""

import re
import time
from typing import Any, Dict, List, Optional, Set, Tuple
from urllib.parse import quote

import requests

from cache_db import CacheDB
from config import (
    MAX_RETRIES,
    REQUEST_TIMEOUT_SECONDS,
    USER_AGENT,
    WIKIDATA_API_URL,
    WIKIDATA_SPARQL_URL,
)

P737_BATCH_SIZE = 5
METADATA_BATCH_SIZE = 25
EFFECTIVE_TIMEOUT = max(REQUEST_TIMEOUT_SECONDS, 40)

PREFERRED_LABEL_LANGS = ("ru", "en", "mul", "fr", "de", "es", "it", "pt")

MUSICAL_INSTANCE_QIDS = {
    "Q215380",
    "Q2088357",
    "Q5741069",
    "Q216337",
    "Q627968",
    "Q9212979",
    "Q105815710",
    "Q106996863",
}

NON_ARTIST_PENALTY_QIDS = {
    "Q482994",
    "Q7366",
    "Q134556",
    "Q4167410",
    "Q4167836",
    "Q18127",
    "Q7725634",
    "Q11424",
}

MUSICAL_OCCUPATION_QIDS = {
    "Q639669",
    "Q177220",
    "Q2252262",
    "Q183945",
    "Q36834",
    "Q753110",
    "Q488205",
    "Q130857",
    "Q855091",
    "Q486748",
    "Q386854",
    "Q584301",
    "Q158852",
}


class WikidataAPIError(Exception):
    """Исключение при ошибках взаимодействия с API Wikidata."""


class WikidataClient:
    """Клиент для поиска исполнителей и получения связей влияния (P737)."""

    def __init__(self, cache_db: CacheDB) -> None:
        self.db = cache_db
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT})

    def _request(
        self,
        method: str,
        url: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        data: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        last_error: Optional[Exception] = None
        for attempt in range(MAX_RETRIES + 1):
            try:
                response = self.session.request(
                    method=method,
                    url=url,
                    params=params,
                    data=data,
                    headers=headers,
                    timeout=EFFECTIVE_TIMEOUT,
                )
                if response.status_code == 429:
                    retry_after = int(response.headers.get("Retry-After", "2"))
                    time.sleep(min(retry_after, 5))
                    continue
                if response.status_code >= 500:
                    time.sleep(1.0 * (attempt + 1))
                    continue
                response.raise_for_status()
                return response.json()
            except requests.Timeout as exc:
                last_error = exc
                time.sleep(0.8 * (attempt + 1))
            except requests.RequestException as exc:
                last_error = exc
                if attempt < MAX_RETRIES:
                    time.sleep(0.8 * (attempt + 1))
                else:
                    break
            except ValueError as exc:
                raise WikidataAPIError("Получен некорректный JSON-ответ от Wikidata.") from exc

        raise WikidataAPIError(
            f"Не удалось получить ответ от Wikidata API ({last_error}). "
            "Проверьте подключение к интернету или повторите запрос позже."
        )

    def _sparql_query(self, query: str) -> List[Dict[str, Any]]:
        payload = self._request(
            "POST",
            WIKIDATA_SPARQL_URL,
            data={"query": query},
            headers={"Accept": "application/sparql-results+json"},
        )
        return payload.get("results", {}).get("bindings", [])

    # --- 1. Поиск исполнителей ---

    def search_artists(self, query: str, limit: int = 10) -> List[Dict[str, Any]]:
        clean_query = query.strip()
        if not clean_query:
            return []

        cache_key = f"{clean_query.lower()}::{limit}"
        cached = self.db.get_search_results(cache_key)
        if cached is not None:
            return cached

        has_cyrillic = bool(re.search(r"[а-яА-ЯёЁ]", clean_query))
        primary_lang = "ru" if has_cyrillic else "en"

        raw_hits = self._wb_search(clean_query, language=primary_lang, limit=limit)
        if not raw_hits and primary_lang == "ru":
            raw_hits = self._wb_search(clean_query, language="en", limit=limit)

        if not raw_hits:
            self.db.save_search_results(cache_key, [])
            return []

        qids = [item["id"] for item in raw_hits if item.get("id", "").startswith("Q")]
        enriched = self._enrich_search_candidates(qids)

        results: List[Dict[str, Any]] = []
        for idx, hit in enumerate(raw_hits):
            qid = hit.get("id", "")
            if not qid.startswith("Q"):
                continue
            info = enriched.get(qid, {})
            label = info.get("label") or hit.get("label") or qid
            description = info.get("description") or hit.get("description") or ""
            score = info.get("score", 0)
            is_musical = info.get("is_musical", False)

            results.append(
                {
                    "qid": qid,
                    "label": label,
                    "description": description,
                    "is_musical": is_musical,
                    "score": score,
                    "orig_order": idx,
                    "wikidata_url": f"https://www.wikidata.org/wiki/{qid}",
                }
            )
            self.db.upsert_artist_stub(qid, label, description)

        results.sort(key=lambda x: (-x["score"], x["orig_order"]))
        self.db.save_search_results(cache_key, results)
        return results

    def _wb_search(self, query: str, language: str, limit: int) -> List[Dict[str, Any]]:
        data = self._request(
            "GET",
            WIKIDATA_API_URL,
            params={
                "action": "wbsearchentities",
                "format": "json",
                "search": query,
                "language": language,
                "uselang": "ru",
                "type": "item",
                "limit": limit,
            },
        )
        return data.get("search", [])

    def _enrich_search_candidates(self, qids: List[str]) -> Dict[str, Dict[str, Any]]:
        if not qids:
            return {}
        data = self._request(
            "GET",
            WIKIDATA_API_URL,
            params={
                "action": "wbgetentities",
                "format": "json",
                "ids": "|".join(qids[:50]),
                "props": "labels|descriptions|claims",
                "languages": "ru|en|mul",
            },
        )
        entities = data.get("entities", {})
        enriched: Dict[str, Dict[str, Any]] = {}

        for qid, ent in entities.items():
            labels = ent.get("labels", {})
            descriptions = ent.get("descriptions", {})
            label = _pick_best_text(labels, fallback=qid, allow_any=True)
            description = _pick_best_text(descriptions, fallback="", allow_any=False)

            claims = ent.get("claims", {})
            p31_ids = set(_extract_claim_qids(claims, "P31"))
            p106_ids = set(_extract_claim_qids(claims, "P106"))
            has_genre = "P136" in claims
            has_label = "P264" in claims
            has_p737 = "P737" in claims

            score = 0
            is_musical = False

            if p31_ids & NON_ARTIST_PENALTY_QIDS:
                score -= 20
            if p31_ids & MUSICAL_INSTANCE_QIDS:
                score += 15
                is_musical = True
            if "Q5" in p31_ids and (p106_ids & MUSICAL_OCCUPATION_QIDS):
                score += 15
                is_musical = True
            elif p106_ids & MUSICAL_OCCUPATION_QIDS:
                score += 10
                is_musical = True
            if has_genre or has_label:
                score += 5
                is_musical = True
            if has_p737:
                score += 3

            enriched[qid] = {
                "label": label,
                "description": description,
                "score": score,
                "is_musical": is_musical,
            }
        return enriched

    # --- 2. Получение связей P737 и первоисточников ---

    def ensure_neighbourhood(self, qids: List[str]) -> Dict[str, int]:
        unique_qids = list(dict.fromkeys(q for q in qids if q.startswith("Q")))
        missing = [q for q in unique_qids if not self.db.is_node_fetched(q)]

        stats = {
            "requested": len(unique_qids),
            "from_cache": len(unique_qids) - len(missing),
            "fetched": 0,
        }
        if not missing:
            return stats

        for idx in range(0, len(missing), P737_BATCH_SIZE):
            batch = missing[idx : idx + P737_BATCH_SIZE]
            incoming_edges = self._fetch_p737_batch(batch, direction="incoming")
            outgoing_edges = self._fetch_p737_batch(batch, direction="outgoing")

            all_edges = incoming_edges + outgoing_edges
            self.db.save_influences(all_edges)
            self.db.mark_nodes_fetched(batch)
            stats["fetched"] += len(batch)

        return stats

    def _fetch_p737_batch(self, qids: List[str], direction: str) -> List[Dict[str, Any]]:
        values_str = " ".join(f"wd:{q}" for q in qids)
        if direction == "incoming":
            triple_pattern = "?node p:P737 ?stmt .\n  ?stmt ps:P737 ?neighbor ."
        else:
            triple_pattern = "?neighbor p:P737 ?stmt .\n  ?stmt ps:P737 ?node ."

        query = f"""
        SELECT ?node ?neighbor ?neighborLabel ?neighborDescription ?stmt
               ?refUrl ?refTitle ?statedIn ?statedInLabel
               ?importedFrom ?importedFromLabel ?importUrl
        WHERE {{
          VALUES ?node {{ {values_str} }}
          {triple_pattern}
          FILTER NOT EXISTS {{ ?stmt wikibase:rank wikibase:DeprecatedRank . }}
          FILTER(isIRI(?neighbor) && STRSTARTS(STR(?neighbor), "http://www.wikidata.org/entity/Q"))
          OPTIONAL {{
            ?stmt prov:wasDerivedFrom ?ref .
            OPTIONAL {{ ?ref pr:P854 ?refUrl . }}
            OPTIONAL {{ ?ref pr:P1476 ?refTitle . }}
            OPTIONAL {{ ?ref pr:P248 ?statedIn . }}
            OPTIONAL {{ ?ref pr:P143 ?importedFrom . }}
            OPTIONAL {{ ?ref pr:P4656 ?importUrl . }}
          }}
          SERVICE wikibase:label {{ bd:serviceParam wikibase:language "ru,en,mul,fr,de,es". }}
        }}
        LIMIT 1200
        """
        rows = self._sparql_query(query)
        edge_map: Dict[Tuple[str, str], Dict[str, Any]] = {}

        for row in rows:
            node_qid = _uri_to_qid(_val(row, "node"))
            neighbor_qid = _uri_to_qid(_val(row, "neighbor"))
            if not node_qid or not neighbor_qid or node_qid == neighbor_qid:
                continue

            neighbor_label = _val(row, "neighborLabel") or neighbor_qid
            neighbor_desc = _val(row, "neighborDescription") or ""
            self.db.upsert_artist_stub(neighbor_qid, neighbor_label, neighbor_desc)

            if direction == "incoming":
                source_qid, target_qid = neighbor_qid, node_qid
            else:
                source_qid, target_qid = node_qid, neighbor_qid

            statement_url = f"https://www.wikidata.org/wiki/{target_qid}#P737"

            key = (source_qid, target_qid)
            if key not in edge_map:
                edge_map[key] = {
                    "source_qid": source_qid,
                    "target_qid": target_qid,
                    "statement_url": statement_url,
                    "references": [],
                }

            ref_entry = _parse_reference_row(row)
            if ref_entry is not None:
                edge_map[key]["references"].append(ref_entry)

        return list(edge_map.values())

    # --- 3. Полные метаданные исполнителей ---

    def ensure_artists_metadata(self, qids: List[str]) -> Dict[str, Dict[str, Any]]:
        unique_qids = list(dict.fromkeys(q for q in qids if q.startswith("Q")))
        cached = self.db.get_artists(unique_qids, require_complete=True)
        # Если в кэше осталась старая запись с голым QID вместо имени — обновим её
        missing = [
            q for q in unique_qids
            if q not in cached or cached[q].get("label", q) == q
        ]

        for idx in range(0, len(missing), METADATA_BATCH_SIZE):
            batch = missing[idx : idx + METADATA_BATCH_SIZE]
            fetched = self._fetch_metadata_batch(batch)
            for item in fetched.values():
                self.db.save_artist_metadata(item)
            cached.update(fetched)

        still_missing = [q for q in unique_qids if q not in cached]
        if still_missing:
            stubs = self.db.get_artists(still_missing, require_complete=False)
            for q in still_missing:
                cached[q] = stubs.get(
                    q,
                    {
                        "qid": q,
                        "label": q,
                        "description": "",
                        "genres": "",
                        "country": "",
                        "start_year": "",
                        "wikipedia_url": "",
                    },
                )
        return cached

    def _fetch_metadata_batch(self, qids: List[str]) -> Dict[str, Dict[str, Any]]:
        if not qids:
            return {}

        # Без параметра languages получаем все доступные языки меток, чтобы не терять имена
        data = self._request(
            "GET",
            WIKIDATA_API_URL,
            params={
                "action": "wbgetentities",
                "format": "json",
                "ids": "|".join(qids),
                "props": "labels|descriptions|claims|sitelinks/urls",
            },
        )
        entities = data.get("entities", {})

        raw_parsed: Dict[str, Dict[str, Any]] = {}
        ref_qids: Set[str] = set()

        for qid, ent in entities.items():
            if "missing" in ent:
                continue
            labels = ent.get("labels", {})
            descriptions = ent.get("descriptions", {})
            claims = ent.get("claims", {})
            sitelinks = ent.get("sitelinks", {})

            label = _pick_best_text(labels, fallback=qid, allow_any=True)
            description = _pick_best_text(descriptions, fallback="", allow_any=False)

            genre_qids = _extract_claim_qids(claims, "P136")[:8]
            country_qids = _extract_claim_qids(claims, "P495") or _extract_claim_qids(claims, "P27")
            country_qid = country_qids[0] if country_qids else ""

            ref_qids.update(genre_qids)
            if country_qid:
                ref_qids.add(country_qid)

            raw_date = _extract_claim_time(claims, ("P571", "P569"))
            start_year = _extract_year(raw_date)

            ru_link = sitelinks.get("ruwiki", {})
            en_link = sitelinks.get("enwiki", {})
            wiki_url = ru_link.get("url") or en_link.get("url") or ""
            if not wiki_url and ru_link.get("title"):
                wiki_url = f"https://ru.wikipedia.org/wiki/{quote(ru_link['title'].replace(' ', '_'))}"
            elif not wiki_url and en_link.get("title"):
                wiki_url = f"https://en.wikipedia.org/wiki/{quote(en_link['title'].replace(' ', '_'))}"

            raw_parsed[qid] = {
                "qid": qid,
                "label": label,
                "description": description,
                "genre_qids": genre_qids,
                "country_qid": country_qid,
                "start_year": start_year,
                "wikipedia_url": wiki_url,
            }

        ref_labels = self._fetch_entity_labels(list(ref_qids)) if ref_qids else {}

        result: Dict[str, Dict[str, Any]] = {}
        for qid, info in raw_parsed.items():
            genre_names = []
            for gq in info["genre_qids"]:
                g_name = ref_labels.get(gq)
                if g_name and g_name not in genre_names:
                    genre_names.append(g_name)

            result[qid] = {
                "qid": qid,
                "label": info["label"],
                "description": info["description"],
                "genres": ", ".join(genre_names),
                "country": ref_labels.get(info["country_qid"], ""),
                "start_year": info["start_year"],
                "wikipedia_url": info["wikipedia_url"],
            }
        return result

    def _fetch_entity_labels(self, qids: List[str]) -> Dict[str, str]:
        labels_map: Dict[str, str] = {}
        unique_qids = list(dict.fromkeys(q for q in qids if q.startswith("Q")))
        for idx in range(0, len(unique_qids), 50):
            batch = unique_qids[idx : idx + 50]
            data = self._request(
                "GET",
                WIKIDATA_API_URL,
                params={
                    "action": "wbgetentities",
                    "format": "json",
                    "ids": "|".join(batch),
                    "props": "labels",
                    "languages": "ru|en|mul",
                },
            )
            for qid, ent in data.get("entities", {}).items():
                val = _pick_best_text(ent.get("labels", {}), fallback="", allow_any=True)
                if val:
                    labels_map[qid] = val
        return labels_map


def _pick_best_text(lang_dict: Dict[str, Any], fallback: str = "", allow_any: bool = True) -> str:
    for lang in PREFERRED_LABEL_LANGS:
        entry = lang_dict.get(lang)
        if isinstance(entry, dict) and entry.get("value"):
            return entry["value"]
    if allow_any:
        for entry in lang_dict.values():
            if isinstance(entry, dict) and entry.get("value"):
                return entry["value"]
    return fallback


def _val(row: Dict[str, Any], key: str) -> str:
    return row.get(key, {}).get("value", "")


def _uri_to_qid(uri: str) -> str:
    if not uri or "/Q" not in uri:
        return ""
    part = uri.rsplit("/", 1)[-1]
    return part if part.startswith("Q") and part[1:].isdigit() else ""


def _extract_claim_qids(claims: Dict[str, Any], prop: str) -> List[str]:
    qids: List[str] = []
    for stmt in claims.get(prop, []):
        if stmt.get("rank") == "deprecated":
            continue
        mainsnak = stmt.get("mainsnak", {})
        if mainsnak.get("snaktype") != "value":
            continue
        datavalue = mainsnak.get("datavalue", {})
        value = datavalue.get("value", {})
        if isinstance(value, dict) and value.get("id") and value["id"] not in qids:
            qids.append(value["id"])
    return qids


def _extract_claim_time(claims: Dict[str, Any], props: Tuple[str, ...]) -> str:
    for prop in props:
        for stmt in claims.get(prop, []):
            if stmt.get("rank") == "deprecated":
                continue
            mainsnak = stmt.get("mainsnak", {})
            if mainsnak.get("snaktype") != "value":
                continue
            datavalue = mainsnak.get("datavalue", {})
            if datavalue.get("type") == "time":
                val = datavalue.get("value", {})
                if isinstance(val, dict) and val.get("time"):
                    return val["time"]
    return ""


def _parse_reference_row(row: Dict[str, Any]) -> Optional[Dict[str, str]]:
    ref_url = _val(row, "refUrl")
    ref_title = _val(row, "refTitle")
    stated_in_qid = _uri_to_qid(_val(row, "statedIn"))
    stated_in_label = _val(row, "statedInLabel")
    imported_from_qid = _uri_to_qid(_val(row, "importedFrom"))
    imported_from_label = _val(row, "importedFromLabel")
    import_url = _val(row, "importUrl")

    if not any([ref_url, stated_in_qid, imported_from_qid, import_url]):
        return None

    return {
        "ref_url": ref_url,
        "ref_title": ref_title,
        "stated_in_qid": stated_in_qid,
        "stated_in_label": stated_in_label or stated_in_qid,
        "imported_from_qid": imported_from_qid,
        "imported_from_label": imported_from_label or imported_from_qid,
        "import_url": import_url,
    }


def _extract_year(raw_date: str) -> str:
    if not raw_date:
        return ""
    match = re.search(r"(-?\d{3,4})", raw_date)
    if not match:
        return ""
    year_num = int(match.group(1))
    return f"{abs(year_num)} до н.э." if year_num < 0 else str(year_num)