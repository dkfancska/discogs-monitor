# Response Rules (ALWAYS FOLLOW)
- Отвечай кратко, сразу код
- Не повторяй задание обратно
- Без вступлений ("Конечно!", "Давайте...", "Отличный вопрос!")
- Комментарии в коде — только где неочевидная логика
- Не предлагай улучшения/рефакторинг если не просили
- Не читай файлы которые не указаны в задаче
- Не трогай соседний код при фиксе бага
- Коммиты и комментарии на русском

# Project: Discogs Year Stats
Flask-приложение для анализа музыкальной коллекции Discogs по годам. Пользователь вводит username + год → интерактивные графики, хитмапы, ачивки, инфографика.

## Stack
- Python 3.11+, Flask, SQLite (кэш), pandas, Pillow, wordcloud
- Frontend: Chart.js/Plotly.js, Bootstrap 5/Tailwind, AOS/GSAP
- Lint: ruff (pyproject.toml: line-length=100, py311, rules E/F/I/N/W/UP)

## Architecture
```
app.py              — роуты + app factory
config.py           — конфигурация
models.py           — SQLite модели (releases, achievements, user_goals)
discogs_api.py      — Discogs API клиент + rate limiting
stats_calculator.py — движок статистики
image_analyzer.py   — анализ обложек (Pillow)
achievements.py     — система ачивок/бейджей
templates/          — Jinja2 (base, index, stats, compare)
static/js/charts.js — рендер графиков
static/js/animations.js — анимации
static/css/style.css    — стили
tests/              — pytest
```

## Data Flow
1. User → username + year на index
2. `discogs_api.py` → fetch коллекции (rate limited)
3. Кэш в SQLite
4. `stats_calculator.py` → метрики из кэша
5. Рендер визуализаций в шаблоне

## Common Patterns

### Новый роут:
1. Роут в `app.py`
2. Логика в `stats_calculator.py` (или новый сервис)
3. Шаблон в `templates/`
4. Тест в `tests/`

### Новая статистика:
1. Метод в `stats_calculator.py`
2. Вызов в роуте `app.py`
3. Визуал в `templates/` + `static/js/charts.js`

### Новая ачивка:
1. Логика в `achievements.py`
2. Вызов из `stats_calculator.py`

## DO NOT TOUCH (без явной просьбы)
- config.py
- migrations/
- .github/
- .pre-commit-config.yaml
- alembic/env.py

## Git
- `main` → stable, `dev` → integration
- Ветки: `feature/*`, `bugfix/*`, `hotfix/*`
- Merge в `dev` с `--no-ff`
- Префиксы: `feat:`, `fix:`, `refactor:`, `style:`, `docs:`, `test:`, `chore:`

## Commands
```bash
python app.py          # запуск
pytest tests/          # тесты
ruff check . && ruff format .  # линт
```# Response Rules (ALWAYS FOLLOW)
- Отвечай кратко, сразу код
- Не повторяй задание обратно
- Без вступлений ("Конечно!", "Давайте...", "Отличный вопрос!")
- Комментарии в коде — только где неочевидная логика
- Не предлагай улучшения/рефакторинг если не просили
- Не читай файлы которые не указаны в задаче
- Не трогай соседний код при фиксе бага
- Коммиты и комментарии на русском

# Project: Discogs Year Stats
Flask-приложение для анализа музыкальной коллекции Discogs по годам. Пользователь вводит username + год → интерактивные графики, хитмапы, ачивки, инфографика.

## Stack
- Python 3.11+, Flask, SQLite (кэш), pandas, Pillow, wordcloud
- Frontend: Chart.js/Plotly.js, Bootstrap 5/Tailwind, AOS/GSAP
- Lint: ruff (pyproject.toml: line-length=100, py311, rules E/F/I/N/W/UP)

## Architecture
```
app.py              — роуты + app factory
config.py           — конфигурация
models.py           — SQLite модели (releases, achievements, user_goals)
discogs_api.py      — Discogs API клиент + rate limiting
stats_calculator.py — движок статистики
image_analyzer.py   — анализ обложек (Pillow)
achievements.py     — система ачивок/бейджей
templates/          — Jinja2 (base, index, stats, compare)
static/js/charts.js — рендер графиков
static/js/animations.js — анимации
static/css/style.css    — стили
tests/              — pytest
```

## Data Flow
1. User → username + year на index
2. `discogs_api.py` → fetch коллекции (rate limited)
3. Кэш в SQLite
4. `stats_calculator.py` → метрики из кэша
5. Рендер визуализаций в шаблоне

## Common Patterns

### Новый роут:
1. Роут в `app.py`
2. Логика в `stats_calculator.py` (или новый сервис)
3. Шаблон в `templates/`
4. Тест в `tests/`

### Новая статистика:
1. Метод в `stats_calculator.py`
2. Вызов в роуте `app.py`
3. Визуал в `templates/` + `static/js/charts.js`

### Новая ачивка:
1. Логика в `achievements.py`
2. Вызов из `stats_calculator.py`

## DO NOT TOUCH (без явной просьбы)
- config.py
- migrations/
- .github/
- .pre-commit-config.yaml
- alembic/env.py

## Git
- `main` → stable, `dev` → integration
- Ветки: `feature/*`, `bugfix/*`, `hotfix/*`
- Merge в `dev` с `--no-ff`
- Префиксы: `feat:`, `fix:`, `refactor:`, `style:`, `docs:`, `test:`, `chore:`

## Commands
```bash
python app.py          # запуск
pytest tests/          # тесты
ruff check . && ruff format .  # линт
```