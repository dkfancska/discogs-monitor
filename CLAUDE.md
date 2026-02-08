# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Flask/Python web application for analyzing Discogs music collection statistics by year. Users enter a Discogs username and year to see interactive charts, heatmaps, achievements, and detailed infographics about their collecting habits.

## Tech Stack

- **Backend**: Flask, SQLite (caching), pandas, Pillow, wordcloud
- **Frontend**: Chart.js or Plotly.js, Bootstrap 5 or Tailwind CSS, AOS/GSAP animations
- **Python**: 3.11+
- **Linting**: Ruff (via pre-commit hooks)

## Commands

```bash
# Run the app
flask run
# or: python app.py

# Lint and format
ruff check .
ruff check --fix .
ruff format .

# Install pre-commit hooks
pre-commit install

# Run tests
pytest tests/
pytest tests/test_stats.py          # single test file
pytest tests/test_stats.py::test_name  # single test
```

## Architecture

- `app.py` — Flask routes and application factory
- `config.py` — App configuration
- `models.py` — SQLite models (releases, achievements, user_goals)
- `discogs_api.py` — Discogs API client with rate limiting
- `stats_calculator.py` — Statistics computation engine
- `image_analyzer.py` — Album cover color analysis (Pillow)
- `achievements.py` — Gamification/badge system
- `templates/` — Jinja2 templates (base, index, stats, compare)
- `static/js/charts.js` — Chart rendering logic
- `static/js/animations.js` — Scroll animations
- `static/css/style.css` — Custom styles

## Data Flow

1. User submits username + year on index page
2. `discogs_api.py` fetches collection from Discogs API (respecting rate limits)
3. Results cached in SQLite for subsequent requests
4. `stats_calculator.py` computes all metrics from cached data
5. Stats page renders interactive visualizations

## Git Workflow

- `main` — production/stable
- `dev` — integration branch
- `feature/*`, `bugfix/*`, `hotfix/*` — work branches
- All branches merge into `dev` with `--no-ff`
- Commit prefixes: `feat:`, `fix:`, `refactor:`, `style:`, `docs:`, `test:`, `chore:`

## Ruff Configuration

Defined in `pyproject.toml`: line-length=100, target py311, rules E/F/I/N/W/UP, double quotes, space indent.

## Language

Code comments and commit messages in Russian. UI supports Russian/English.