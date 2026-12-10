# Система визуализации музыкального влияния исполнителей

Веб-приложение для интерактивного исследования музыкальных влияний между исполнителями на основе открытой базы знаний **Wikidata** (свойство P737 — influenced by) и ориентированного графа.

## Установка и запуск

1. Перейдите в папку проекта:

    cd music_influence_graph

2. Создайте и активируйте виртуальное окружение:

    python -m venv .venv
    # Windows:
    .venv\Scripts\activate
    # Linux / macOS:
    source .venv/bin/activate

3. Установите зависимости:

    pip install -r requirements.txt

4. Запустите приложение:

    streamlit run app.py

5. Опционально проверьте запросы к Wikidata:

    python verify_wikidata.py
