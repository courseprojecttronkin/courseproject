"""Веб-приложение для визуализации музыкального влияния исполнителей (Streamlit)."""

import html
from typing import Any, Dict, List

import networkx as nx
import streamlit as st
import streamlit.components.v1 as components

from cache_db import CacheDB
from config import COLORS, DEFAULT_DEPTH, DEFAULT_MAX_NODES, MAX_DEPTH, MIN_DEPTH
from graph_builder import build_influence_graph
from visualizer import render_pyvis_html
from wikidata_client import WikidataAPIError, WikidataClient

QUICK_PRESETS = [
    ("The Beatles", "Q1299", "Британская рок-группа (1960–1970)"),
    ("Pink Floyd", "Q2306", "Британская прогрессив-рок-группа"),
    ("David Bowie", "Q5383", "Британский рок-музыкант"),
    ("Joy Division", "Q172763", "Британская пост-панк-группа"),
    ("Radiohead", "Q44190", "Британская альтернативная рок-группа"),
    ("Nirvana", "Q11649", "Американская гранж-группа"),
    ("Beethoven", "Q255", "Немецкий композитор (классика)"),
]

st.set_page_config(
    page_title="Граф музыкального влияния",
    page_icon="🎵",
    layout="wide",
    initial_sidebar_state="collapsed",
)

st.markdown(
    f"""
    <style>
    .block-container {{
        padding-top: 1.4rem;
        padding-bottom: 2rem;
        max-width: 1440px;
    }}
    .info-card {{
        background-color: {COLORS["bg_card"]};
        border: 1px solid {COLORS["border"]};
        border-radius: 10px;
        padding: 1rem 1.15rem;
        margin-bottom: 0.9rem;
    }}
    .legend-bar {{
        display: flex;
        flex-wrap: wrap;
        gap: 14px;
        font-size: 0.85rem;
        color: {COLORS["muted"]};
        margin-bottom: 0.5rem;
    }}
    .legend-dot {{
        display: inline-block;
        width: 11px;
        height: 11px;
        border-radius: 50%;
        margin-right: 6px;
        vertical-align: middle;
    }}
    .warn-text {{
        color: #FBBF24;
        font-size: 0.88rem;
    }}
    .path-box {{
        background-color: {COLORS["bg_card"]};
        border: 1px solid {COLORS["border"]};
        border-radius: 8px;
        padding: 0.85rem 1rem;
        margin-top: 0.5rem;
        font-size: 0.95rem;
    }}
    </style>
    """,
    unsafe_allow_html=True,
)


def init_services() -> tuple[CacheDB, WikidataClient]:
    if "cache_db" not in st.session_state:
        st.session_state.cache_db = CacheDB()
    if "wd_client" not in st.session_state:
        st.session_state.wd_client = WikidataClient(st.session_state.cache_db)
    return st.session_state.cache_db, st.session_state.wd_client


def init_state() -> None:
    defaults = {
        "search_query": "",
        "search_results": [],
        "active_qid": None,
        "last_dropdown_candidate": None,
        "history": [],
        "inspected_qid": None,
        "last_error": "",
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


def clear_search() -> None:
    st.session_state.search_query = ""
    st.session_state.search_results = []
    st.session_state.active_qid = None
    st.session_state.last_dropdown_candidate = None
    st.session_state.history = []
    st.session_state.inspected_qid = None
    st.session_state.last_error = ""
    if "search_input_box" in st.session_state:
        st.session_state.search_input_box = ""


def load_preset(label: str, qid: str, desc: str) -> None:
    st.session_state.last_error = ""
    st.session_state.search_query = label
    st.session_state.search_results = [
        {
            "qid": qid,
            "label": label,
            "description": desc,
            "is_musical": True,
            "score": 20,
            "orig_order": 0,
            "wikidata_url": f"https://www.wikidata.org/wiki/{qid}",
        }
    ]
    st.session_state.active_qid = qid
    st.session_state.last_dropdown_candidate = qid
    st.session_state.inspected_qid = qid
    st.session_state.history = []


def navigate_to_artist(target_qid: str) -> None:
    current = st.session_state.active_qid
    if current and current != target_qid:
        st.session_state.history.append(current)
    st.session_state.active_qid = target_qid
    st.session_state.inspected_qid = target_qid


def navigate_back() -> None:
    if st.session_state.history:
        prev_qid = st.session_state.history.pop()
        st.session_state.active_qid = prev_qid
        st.session_state.inspected_qid = prev_qid


def render_source_badge_and_links(edge_data: Dict[str, Any]) -> None:
    src_label = edge_data["source_label"]
    tgt_label = edge_data["target_label"]
    src_qid = edge_data["source_qid"]
    tgt_qid = edge_data["target_qid"]
    stmt_url = edge_data["statement_url"]
    refs: List[Dict[str, str]] = edge_data["references"]

    external_refs = [r for r in refs if r.get("ref_url") or r.get("stated_in_qid")]
    wiki_imports = [
        r for r in refs
        if not (r.get("ref_url") or r.get("stated_in_qid"))
        and (r.get("imported_from_qid") or r.get("import_url"))
    ]

    with st.container():
        st.markdown(
            f"**{src_label}** (`{src_qid}`) → **{tgt_label}** (`{tgt_qid}`)  "
            f"— *{src_label} повлиял(а) на {tgt_label}*"
        )
        col_wd, col_ext = st.columns([1, 1.8])
        with col_wd:
            st.markdown(
                f"📌 **Запись в Wikidata:** [утверждение P737 в карточке {tgt_qid}]({stmt_url})  \n"
                f"<span style='color:#9CA3AF;font-size:0.82rem;'>"
                f"Ссылка на Wikidata указывает на запись в базе знаний и не является независимым подтверждением."
                f"</span>",
                unsafe_allow_html=True,
            )
        with col_ext:
            if external_refs:
                st.markdown("**Первоисточники утверждения:**")
                for ref in external_refs:
                    parts = []
                    if ref.get("stated_in_label"):
                        parts.append(f"Указано в: **{ref['stated_in_label']}**")
                    if ref.get("ref_title"):
                        parts.append(f"«{ref['ref_title']}»")
                    if ref.get("ref_url"):
                        parts.append(f"[Открыть источник ↗]({ref['ref_url']})")
                    st.markdown("- " + " — ".join(parts))
            elif wiki_imports:
                st.markdown(
                    "<span class='warn-text'>⚠️ Связь взята из записи Wikidata; указан только импорт "
                    "из проекта Викимедиа без отдельного внешнего первоисточника:</span>",
                    unsafe_allow_html=True,
                )
                for ref in wiki_imports:
                    proj = ref.get("imported_from_label") or "Википедия"
                    if ref.get("import_url"):
                        st.markdown(f"- Импортировано из: {proj} ([версия страницы ↗]({ref['import_url']}))")
                    else:
                        st.markdown(f"- Импортировано из: {proj}")
            else:
                st.markdown(
                    "<span class='warn-text'>⚠️ Связь взята из записи Wikidata без указанного внешнего первоисточника.</span>",
                    unsafe_allow_html=True,
                )
        st.divider()


def render_network_analytics(graph: nx.DiGraph, active_qid: str, node_options: List[str]) -> None:
    """Аналитика построенного графа на базе NetworkX: топ узлов и поиск пути влияния."""
    st.markdown("---")
    st.subheader("Анализ графа (NetworkX)")

    col_top, col_path = st.columns([1.05, 1.25], gap="large")

    with col_top:
        st.markdown("**Наиболее связанные исполнители в текущем графе**")
        ranked_nodes = sorted(
            graph.nodes,
            key=lambda q: (
                -(graph.out_degree(q) + graph.in_degree(q)),
                -graph.out_degree(q),
                graph.nodes[q].get("label", q).lower(),
            ),
        )[:6]

        rows_md = [
            "| Исполнитель | Повлияли (вход.) | Повлиял на (исход.) | Всего |",
            "| :--- | :---: | :---: | :---: |",
        ]
        for q in ranked_nodes:
            name = graph.nodes[q].get("label", q)
            if q == active_qid:
                name = f"★ {name}"
            in_d = graph.in_degree(q)
            out_d = graph.out_degree(q)
            rows_md.append(f"| {name} | {in_d} | {out_d} | **{in_d + out_d}** |")
        st.markdown("\n".join(rows_md))

    with col_path:
        st.markdown("**Поиск цепочки влияния между двумя исполнителями**")
        if graph.number_of_nodes() < 2:
            st.caption("Недостаточно узлов для построения пути.")
            return

        # По умолчанию подбираем пару, между которой с высокой вероятностью есть путь
        default_src = next(
            (q for q in node_options if graph.nodes[q].get("role") == "influencer"),
            node_options[0],
        )
        default_tgt = (
            active_qid
            if default_src != active_qid
            else next((q for q in node_options if q != default_src), node_options[0])
        )

        p_col1, p_col2 = st.columns(2)
        with p_col1:
            path_src = st.selectbox(
                "От кого (источник)",
                options=node_options,
                index=node_options.index(default_src),
                format_func=lambda q: graph.nodes[q].get("label", q),
                key="nx_path_src",
            )
        with p_col2:
            path_tgt = st.selectbox(
                "К кому (результат)",
                options=node_options,
                index=node_options.index(default_tgt),
                format_func=lambda q: graph.nodes[q].get("label", q),
                key="nx_path_tgt",
            )

        if path_src == path_tgt:
            st.caption("Выберите двух разных исполнителей.")
        elif nx.has_path(graph, path_src, path_tgt):
            shortest = nx.shortest_path(graph, source=path_src, target=path_tgt)
            chain = " → ".join(
                f"**{html.escape(graph.nodes[q].get('label', q))}**" for q in shortest
            )
            st.markdown(
                f"<div class='path-box'>Цепочка найдена (шагов: {len(shortest) - 1}):<br>"
                f"{' → '.join(html.escape(graph.nodes[q].get('label', q)) for q in shortest)}</div>",
                unsafe_allow_html=True,
            )
            _ = chain
        else:
            msg = "Прямой направленной цепочки влияния от первого ко второму в текущем графе нет."
            if nx.has_path(graph, path_tgt, path_src):
                rev = nx.shortest_path(graph, source=path_tgt, target=path_src)
                rev_str = " → ".join(graph.nodes[q].get("label", q) for q in rev)
                msg += f" Но есть обратный путь: **{rev_str}**."
            st.info(msg)


def main() -> None:
    db, client = init_services()
    init_state()

    st.title("Система визуализации музыкального влияния")
    st.caption("Исследование музыкальных связей между исполнителями на основе свойства Wikidata P737 (influenced by)")

    with st.form("search_form", clear_on_submit=False):
        c_input, c_submit = st.columns([4.5, 1])
        with c_input:
            query_input = st.text_input(
                "Поиск исполнителя",
                placeholder="Введите имя исполнителя, например: Radiohead, Joy Division, David Bowie, The Beatles...",
                key="search_input_box",
                label_visibility="collapsed",
            )
        with c_submit:
            submitted = st.form_submit_button("Найти", use_container_width=True, type="primary")

    st.caption("Быстрый старт (рок-наследие и классика):")
    preset_cols = st.columns(len(QUICK_PRESETS))
    for col, (p_label, p_qid, p_desc) in zip(preset_cols, QUICK_PRESETS):
        with col:
            if st.button(p_label, key=f"preset_{p_qid}", use_container_width=True):
                load_preset(p_label, p_qid, p_desc)
                st.rerun()

    if submitted:
        st.session_state.last_error = ""
        clean_q = query_input.strip()
        if not clean_q:
            st.warning("Введите имя исполнителя для поиска.")
        else:
            st.session_state.search_query = clean_q
            with st.spinner("Поиск исполнителей в Wikidata..."):
                try:
                    hits = client.search_artists(clean_q, limit=10)
                    st.session_state.search_results = hits
                    if hits:
                        first_qid = hits[0]["qid"]
                        st.session_state.active_qid = first_qid
                        st.session_state.last_dropdown_candidate = first_qid
                        st.session_state.inspected_qid = first_qid
                        st.session_state.history = []
                    else:
                        st.session_state.active_qid = None
                        st.session_state.last_dropdown_candidate = None
                        st.session_state.inspected_qid = None
                except WikidataAPIError as exc:
                    st.session_state.last_error = str(exc)

    if st.session_state.last_error:
        st.error(st.session_state.last_error)

    ctrl1, ctrl2, ctrl3, ctrl4, ctrl5, ctrl6 = st.columns([2.4, 1.2, 1.4, 1.0, 0.9, 0.9])

    with ctrl1:
        hits = st.session_state.search_results
        if hits:
            options = [h["qid"] for h in hits]
            labels_map = {
                h["qid"]: (
                    f"{'🎵 ' if h['is_musical'] else ''}{h['label']}"
                    + (f" — {h['description']}" if h["description"] else "")
                    + f" [{h['qid']}]"
                )
                for h in hits
            }
            current_root = st.session_state.active_qid
            default_idx = options.index(current_root) if current_root in options else 0
            selected_candidate = st.selectbox(
                "Результаты поиска (выберите нужного)",
                options=options,
                index=default_idx,
                format_func=lambda q: labels_map[q],
            )
            if selected_candidate != st.session_state.last_dropdown_candidate:
                st.session_state.last_dropdown_candidate = selected_candidate
                if selected_candidate != current_root:
                    st.session_state.active_qid = selected_candidate
                    st.session_state.inspected_qid = selected_candidate
                    st.session_state.history = []
                    st.rerun()
        elif st.session_state.search_query:
            st.info(f"По запросу «{st.session_state.search_query}» подходящие элементы в Wikidata не найдены.")

    with ctrl2:
        depth = st.slider(
            "Глубина графа",
            min_value=MIN_DEPTH,
            max_value=MAX_DEPTH,
            value=DEFAULT_DEPTH,
            help="Количество поколений связей от выбранного исполнителя.",
        )

    with ctrl3:
        direction_label = st.selectbox(
            "Направление связей",
            options=["Оба направления", "Кто повлиял на артиста", "На кого повлиял артист"],
            index=0,
        )
        direction_map = {
            "Оба направления": "both",
            "Кто повлиял на артиста": "incoming",
            "На кого повлиял артист": "outgoing",
        }
        direction_mode = direction_map[direction_label]

    with ctrl4:
        max_nodes = st.slider(
            "Макс. узлов",
            min_value=15,
            max_value=120,
            value=DEFAULT_MAX_NODES,
            step=5,
            help="Ограничение размера графа для быстрой отрисовки.",
        )

    with ctrl5:
        st.write("")
        st.button(
            "← Назад",
            on_click=navigate_back,
            disabled=len(st.session_state.history) == 0,
            use_container_width=True,
            help="Вернуться к предыдущему исследованному исполнителю.",
        )

    with ctrl6:
        st.write("")
        st.button(
            "Очистить",
            on_click=clear_search,
            use_container_width=True,
            help="Очистить поиск и текущий граф.",
        )

    with st.sidebar:
        st.subheader("Настройки кэша SQLite")
        st.caption("Исполнители и связи P737 кэшируются локально для снижения нагрузки на Wikidata API.")
        if st.button("Очистить локальный кэш", use_container_width=True):
            db.clear_all()
            st.success("Кэш SQLite очищен.")
            st.rerun()

    active_qid = st.session_state.active_qid
    if not active_qid:
        st.markdown(
            """
            <div class="info-card">
                <h4>Как пользоваться системой</h4>
                <ol style="margin-bottom: 0; color: #D1D5DB;">
                    <li>Выберите одного из исполнителей в панели <b>Быстрый старт</b> или введите любое имя в поиск.</li>
                    <li>Изучайте стрелки влияния: <b>B → A</b> всегда означает, что <b>B повлиял на A</b>.</li>
                    <li>Нажмите на любой узел графа для подсветки его связей или выберите исполнителя в правой панели, чтобы сделать его новым центром графа.</li>
                </ol>
            </div>
            """,
            unsafe_allow_html=True,
        )
        return

    with st.spinner("Загрузка связей влияния из Wikidata..."):
        try:
            graph, build_info = build_influence_graph(
                root_qid=active_qid,
                depth=depth,
                direction_mode=direction_mode,
                max_nodes=max_nodes,
                client=client,
                db=db,
            )
        except WikidataAPIError as exc:
            st.error(str(exc))
            return

    root_label = graph.nodes[active_qid].get("label", active_qid)

    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric("Центр графа", root_label)
    m2.metric("Исполнителей в графе", build_info["node_count"])
    m3.metric("Связей (рёбер)", build_info["edge_count"])
    m4.metric("Повлияли на артиста", build_info["direct_influencers"])
    m5.metric("Последователи артиста", build_info["direct_followers"])

    if build_info["limit_reached"]:
        st.info(
            f"Граф ограничен лимитом в {max_nodes} узлов для сохранения читаемости. "
            "Вы можете увеличить лимит или перейти к конкретному исполнителю."
        )

    if build_info["edge_count"] == 0:
        st.warning(
            f"Для «{root_label}» ({active_qid}) в базе Wikidata не найдено связей по свойству P737 (influenced by) "
            "в выбранном направлении. Попробуйте переключить направление или выбрать другого исполнителя."
        )
    elif direction_mode == "both":
        if build_info["direct_influencers"] == 0 and build_info["direct_followers"] > 0:
            st.info(
                f"У «{root_label}» ({active_qid}) в карточке Wikidata не заполнено свойство P737 (кто повлиял на него), "
                "поэтому в графе отображены только исполнители, указавшие его как своё влияние."
            )
        elif build_info["direct_followers"] == 0 and build_info["direct_influencers"] > 0:
            st.info(
                f"В Wikidata пока не отмечены исполнители, на которых повлиял «{root_label}», "
                "поэтому отображены только те, кто повлиял на него."
            )

    st.markdown(
        f"""
        <div class="legend-bar">
            <span><span class="legend-dot" style="background:{COLORS['root']}"></span>Центральный исполнитель</span>
            <span><span class="legend-dot" style="background:{COLORS['influencer']}"></span>Повлияли на него (B → Центр)</span>
            <span><span class="legend-dot" style="background:{COLORS['follower']}"></span>Он повлиял на них (Центр → C)</span>
            <span><span class="legend-dot" style="background:{COLORS['both']}"></span>Двусторонняя/цикличная связь</span>
            <span>| Сплошная линия — есть внешний источник, пунктир — только запись Wikidata</span>
        </div>
        """,
        unsafe_allow_html=True,
    )

    col_graph, col_info = st.columns([2.25, 1.1], gap="medium")

    with col_graph:
        graph_html = render_pyvis_html(graph, root_qid=active_qid, height_px=640)
        components.html(graph_html, height=650, scrolling=False)

    with col_info:
        st.subheader("Информация об исполнителе")

        node_options = sorted(
            graph.nodes,
            key=lambda q: (0 if q == active_qid else 1, graph.nodes[q].get("label", q).lower()),
        )
        current_inspected = st.session_state.inspected_qid
        if current_inspected not in node_options:
            current_inspected = active_qid

        inspected_qid = st.selectbox(
            "Выберите узел графа для просмотра и перехода",
            options=node_options,
            index=node_options.index(current_inspected),
            format_func=lambda q: (
                f"★ {graph.nodes[q].get('label', q)} [{q}]"
                if q == active_qid
                else f"{graph.nodes[q].get('label', q)} [{q}]"
            ),
        )
        st.session_state.inspected_qid = inspected_qid
        node_data = graph.nodes[inspected_qid]

        if inspected_qid != active_qid:
            if st.button("Сделать центром графа (исследовать)", type="primary", use_container_width=True):
                navigate_to_artist(inspected_qid)
                st.rerun()

        safe_label = html.escape(node_data.get("label", inspected_qid))
        safe_qid = html.escape(inspected_qid)
        safe_desc = html.escape(node_data.get("description") or "Описание в Wikidata отсутствует.")
        safe_genres = html.escape(node_data.get("genres") or "не указаны")
        safe_country = html.escape(node_data.get("country") or "не указана")
        safe_year = html.escape(node_data.get("start_year") or "—")

        st.markdown(
            f"""
            <div class="info-card">
                <div style="font-size:1.1rem; font-weight:600; color:#F9FAFB;">
                    {safe_label}
                </div>
                <div style="font-size:0.85rem; color:#9CA3AF; margin-bottom:8px;">
                    Wikidata ID: <code>{safe_qid}</code>
                </div>
                <div style="margin-bottom:8px; color:#E5E7EB;">
                    {safe_desc}
                </div>
                <div style="font-size:0.88rem; color:#D1D5DB;">
                    <b>Жанры:</b> {safe_genres}<br>
                    <b>Страна:</b> {safe_country}<br>
                    <b>Год начала / рождения:</b> {safe_year}
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        link_col1, link_col2 = st.columns(2)
        with link_col1:
            st.link_button(
                "Wikidata ↗",
                f"https://www.wikidata.org/wiki/{inspected_qid}",
                use_container_width=True,
            )
        with link_col2:
            wp_url = node_data.get("wikipedia_url")
            if wp_url:
                st.link_button("Wikipedia ↗", wp_url, use_container_width=True)

        preds = list(graph.predecessors(inspected_qid))
        succs = list(graph.successors(inspected_qid))

        with st.expander(f"Кто повлиял на исполнителя ({len(preds)})", expanded=True):
            if preds:
                for p in preds:
                    st.markdown(f"- **{graph.nodes[p].get('label', p)}** (`{p}`)")
            else:
                st.caption("В текущем графе не найдены.")

        with st.expander(f"На кого повлиял исполнитель ({len(succs)})", expanded=True):
            if succs:
                for s in succs:
                    st.markdown(f"- **{graph.nodes[s].get('label', s)}** (`{s}`)")
            else:
                st.caption("В текущем графе не найдены.")

    if build_info["edge_count"] > 0:
        render_network_analytics(graph, active_qid, node_options)

    st.markdown("---")
    st.subheader("Источники и подтверждения музыкальных связей")
    st.caption(
        "Ниже приведены данные о происхождении каждого утверждения P737 в графе. "
        "Запись в Wikidata и независимые первоисточники разделены намеренно."
    )

    if build_info["edge_count"] > 0:
        filter_mode = st.radio(
            "Показать источники для:",
            options=[
                f"Только связи выбранного исполнителя ({node_data.get('label', inspected_qid)})",
                "Все связи в текущем графе",
            ],
            horizontal=True,
        )

        edges_to_show: List[Dict[str, Any]] = []
        for src, tgt, attrs in graph.edges(data=True):
            if filter_mode.startswith("Только связи") and inspected_qid not in (src, tgt):
                continue
            edges_to_show.append(
                {
                    "source_qid": src,
                    "target_qid": tgt,
                    "source_label": graph.nodes[src].get("label", src),
                    "target_label": graph.nodes[tgt].get("label", tgt),
                    "statement_url": attrs.get("statement_url", f"https://www.wikidata.org/wiki/{tgt}#P737"),
                    "references": attrs.get("references", []),
                }
            )

        if not edges_to_show:
            st.info("Для выбранного узла в графе нет отображаемых связей.")
        else:
            edges_to_show.sort(key=lambda e: (e["source_label"].lower(), e["target_label"].lower()))
            for edge_item in edges_to_show:
                render_source_badge_and_links(edge_item)


if __name__ == "__main__":
    main()