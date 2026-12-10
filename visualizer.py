"""Генерация интерактивного ориентированного графа с помощью PyVis."""

import json
from typing import Any, Dict

import networkx as nx
from pyvis.network import Network

from config import COLORS


def render_pyvis_html(graph: nx.DiGraph, root_qid: str, height_px: int = 640) -> str:
    net = Network(
        height=f"{height_px}px",
        width="100%",
        directed=True,
        bgcolor=COLORS["bg_canvas"],
        font_color=COLORS["text"],
        cdn_resources="remote",
    )

    node_meta: Dict[str, Dict[str, Any]] = {}

    for qid, attrs in graph.nodes(data=True):
        role = attrs.get("role", "other")
        label = attrs.get("label") or qid
        description = attrs.get("description") or "Описание в Wikidata не указано"
        genres = attrs.get("genres") or "Не указаны"
        country = attrs.get("country") or "Не указана"
        start_year = attrs.get("start_year") or "—"
        wiki_url = attrs.get("wikipedia_url") or ""

        in_deg = graph.in_degree(qid)
        out_deg = graph.out_degree(qid)

        if role == "root":
            color = COLORS["root"]
            size = 32
            border_width = 3
            font_size = 17
        elif role == "influencer":
            color = COLORS["influencer"]
            size = 18 + min(in_deg + out_deg, 10)
            border_width = 1.5
            font_size = 13
        elif role == "follower":
            color = COLORS["follower"]
            size = 18 + min(in_deg + out_deg, 10)
            border_width = 1.5
            font_size = 13
        elif role == "both":
            color = COLORS["both"]
            size = 20 + min(in_deg + out_deg, 10)
            border_width = 2
            font_size = 14
        else:
            color = COLORS["edge_other"]
            size = 16
            border_width = 1
            font_size = 12

        role_text = {
            "root": "Выбранный исполнитель (центр)",
            "influencer": "Повлиял на выбранного исполнителя",
            "follower": "На него повлиял выбранный исполнитель",
            "both": "Связан в обоих направлениях",
            "other": "Косвенная связь",
        }.get(role, "Исполнитель")

        tooltip = (
            f"{label} ({qid})\n"
            f"{role_text}\n"
            f"Описание: {description}\n"
            f"Повлияли (вход.): {in_deg} | Повлиял (исход.): {out_deg}"
        )

        net.add_node(
            qid,
            label=label,
            title=tooltip,
            size=size,
            color={
                "background": color,
                "border": "#F8FAFC" if qid == root_qid else "#1F2937",
                "highlight": {"background": "#FDE68A", "border": "#FFFFFF"},
            },
            borderWidth=border_width,
            font={"color": COLORS["text"], "size": font_size, "face": "sans-serif"},
        )

        node_meta[qid] = {
            "qid": qid,
            "label": label,
            "description": description,
            "genres": genres,
            "country": country,
            "start_year": start_year,
            "role_text": role_text,
            "in_deg": in_deg,
            "out_deg": out_deg,
            "wikidata_url": f"https://www.wikidata.org/wiki/{qid}",
            "wikipedia_url": wiki_url,
            "incoming_names": [
                graph.nodes[pred].get("label", pred) for pred in graph.predecessors(qid)
            ][:8],
            "outgoing_names": [
                graph.nodes[succ].get("label", succ) for succ in graph.successors(qid)
            ][:8],
        }

    for src, tgt, attrs in graph.edges(data=True):
        edge_role = attrs.get("edge_role", "other")
        refs = attrs.get("references", [])
        has_external = any(r.get("ref_url") or r.get("stated_in_qid") for r in refs)

        if edge_role == "influencer":
            edge_color = COLORS["influencer"]
        elif edge_role == "follower":
            edge_color = COLORS["follower"]
        else:
            edge_color = COLORS["edge_other"]

        src_label = graph.nodes[src].get("label", src)
        tgt_label = graph.nodes[tgt].get("label", tgt)
        source_note = (
            f"Внешних источников: {len(refs)}"
            if has_external
            else "Без внешнего первоисточника (только запись Wikidata)"
        )
        edge_tooltip = f"{src_label} → {tgt_label}\n({src_label} повлиял на {tgt_label})\n{source_note}"

        net.add_edge(
            src,
            tgt,
            title=edge_tooltip,
            color={"color": edge_color, "highlight": "#FFFFFF", "opacity": 0.85},
            width=2.0 if (src == root_qid or tgt == root_qid) else 1.2,
            arrows={"to": {"enabled": True, "scaleFactor": 0.75}},
            smooth={"enabled": True, "type": "curvedCW", "roundness": 0.12},
            dashes=not has_external,
        )

    options = {
        "physics": {
            "enabled": True,
            "solver": "forceAtlas2Based",
            "forceAtlas2Based": {
                "gravitationalConstant": -65,
                "centralGravity": 0.012,
                "springLength": 145,
                "springConstant": 0.06,
                "damping": 0.55,
                "avoidOverlap": 0.6,
            },
            "stabilization": {"enabled": True, "iterations": 160},
        },
        "interaction": {
            "hover": True,
            "tooltipDelay": 120,
            "navigationButtons": True,
            "keyboard": True,
        },
    }
    net.set_options(json.dumps(options))

    html = net.generate_html(notebook=False)
    return _inject_dark_theme_and_click_panel(html, node_meta, height_px)


def _inject_dark_theme_and_click_panel(
    html: str, node_meta: Dict[str, Dict[str, Any]], height_px: int
) -> str:
    safe_meta_json = json.dumps(node_meta, ensure_ascii=False).replace("</", "<\\/")

    injection = f"""
<style>
  html, body {{
    margin: 0 !important;
    padding: 0 !important;
    background-color: {COLORS["bg_canvas"]} !important;
    color: {COLORS["text"]};
    overflow: hidden;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  }}
  .card, .card-body {{
    background-color: {COLORS["bg_canvas"]} !important;
    border: none !important;
    padding: 0 !important;
    margin: 0 !important;
  }}
  #mynetwork {{
    width: 100% !important;
    height: {height_px}px !important;
    border: 1px solid {COLORS["border"]} !important;
    border-radius: 10px !important;
    background-color: {COLORS["bg_canvas"]} !important;
  }}
  #node-popup {{
    display: none;
    position: absolute;
    top: 14px;
    left: 14px;
    width: 310px;
    max-height: {height_px - 36}px;
    overflow-y: auto;
    background: rgba(22, 27, 34, 0.96);
    border: 1px solid #30363D;
    border-radius: 10px;
    padding: 14px;
    z-index: 9999;
    box-shadow: 0 10px 25px rgba(0, 0, 0, 0.55);
    font-size: 13px;
    line-height: 1.45;
  }}
  #node-popup h4 {{
    margin: 0 0 4px 0;
    font-size: 15px;
    color: #F9FAFB;
    padding-right: 22px;
  }}
  #popup-close {{
    position: absolute;
    top: 10px;
    right: 12px;
    cursor: pointer;
    color: #9CA3AF;
    font-size: 18px;
    line-height: 1;
    border: none;
    background: transparent;
  }}
  #popup-close:hover {{
    color: #FFFFFF;
  }}
  .popup-badge {{
    display: inline-block;
    font-size: 11px;
    padding: 2px 8px;
    border-radius: 999px;
    background: #1F2937;
    color: #D1D5DB;
    margin-bottom: 8px;
  }}
  .popup-row {{
    margin-bottom: 6px;
    color: #D1D5DB;
  }}
  .popup-label {{
    color: #9CA3AF;
    font-size: 11px;
    text-transform: uppercase;
    letter-spacing: 0.04em;
  }}
  .popup-links a {{
    color: #38BDF8;
    text-decoration: none;
    margin-right: 12px;
    font-weight: 500;
  }}
  .popup-links a:hover {{
    text-decoration: underline;
  }}
</style>

<div id="node-popup">
  <button id="popup-close" title="Закрыть">&times;</button>
  <h4 id="popup-title"></h4>
  <div class="popup-badge" id="popup-role"></div>
  <div class="popup-row" id="popup-desc"></div>
  <div class="popup-row"><span class="popup-label">Жанры:</span> <span id="popup-genres"></span></div>
  <div class="popup-row"><span class="popup-label">Страна / Год:</span> <span id="popup-origin"></span></div>
  <div class="popup-row"><span class="popup-label">В графе:</span> <span id="popup-deg"></span></div>
  <div class="popup-row" id="popup-neighbors"></div>
  <div class="popup-links" id="popup-links"></div>
</div>

<script>
(function() {{
  const NODE_META = {safe_meta_json};
  const popup = document.getElementById("node-popup");
  const closeBtn = document.getElementById("popup-close");

  if (typeof network === "undefined" || typeof nodes === "undefined") {{
    return;
  }}

  const originalColors = {{}};
  nodes.get().forEach(function(n) {{
    originalColors[n.id] = n.color;
  }});

  function resetHighlight() {{
    const updates = [];
    nodes.get().forEach(function(n) {{
      updates.push({{ id: n.id, color: originalColors[n.id], opacity: 1 }});
    }});
    nodes.update(updates);
  }}

  function showPopup(qid) {{
    const meta = NODE_META[qid];
    if (!meta) return;

    document.getElementById("popup-title").textContent = meta.label + " (" + meta.qid + ")";
    document.getElementById("popup-role").textContent = meta.role_text;
    document.getElementById("popup-desc").textContent = meta.description;
    document.getElementById("popup-genres").textContent = meta.genres;
    document.getElementById("popup-origin").textContent = meta.country + " • " + meta.start_year;
    document.getElementById("popup-deg").textContent =
      "повлияли: " + meta.in_deg + " | повлиял на: " + meta.out_deg;

    const nbContainer = document.getElementById("popup-neighbors");
    nbContainer.textContent = "";
    if (meta.incoming_names.length > 0) {{
      const p1 = document.createElement("div");
      p1.textContent = "← Повлияли: " + meta.incoming_names.join(", ");
      nbContainer.appendChild(p1);
    }}
    if (meta.outgoing_names.length > 0) {{
      const p2 = document.createElement("div");
      p2.textContent = "→ Повлиял на: " + meta.outgoing_names.join(", ");
      nbContainer.appendChild(p2);
    }}

    const linksDiv = document.getElementById("popup-links");
    linksDiv.textContent = "";
    const wdLink = document.createElement("a");
    wdLink.href = meta.wikidata_url;
    wdLink.target = "_blank";
    wdLink.rel = "noopener noreferrer";
    wdLink.textContent = "Wikidata ↗";
    linksDiv.appendChild(wdLink);

    if (meta.wikipedia_url) {{
      const wpLink = document.createElement("a");
      wpLink.href = meta.wikipedia_url;
      wpLink.target = "_blank";
      wpLink.rel = "noopener noreferrer";
      wpLink.textContent = "Wikipedia ↗";
      linksDiv.appendChild(wpLink);
    }}

    popup.style.display = "block";
  }}

  closeBtn.addEventListener("click", function() {{
    popup.style.display = "none";
    resetHighlight();
    network.unselectAll();
  }});

  network.on("click", function(params) {{
    if (!params.nodes || params.nodes.length === 0) {{
      popup.style.display = "none";
      resetHighlight();
      return;
    }}

    const selectedId = params.nodes[0];
    const connected = new Set(network.getConnectedNodes(selectedId));
    connected.add(selectedId);

    const updates = [];
    nodes.get().forEach(function(n) {{
      if (connected.has(n.id)) {{
        updates.push({{ id: n.id, color: originalColors[n.id] }});
      }} else {{
        updates.push({{
          id: n.id,
          color: {{ background: "#1F2937", border: "#374151" }}
        }});
      }}
    }});
    nodes.update(updates);
    showPopup(selectedId);
  }});
}})();
</script>
</body>
"""
    return html.replace("</body>", injection)
