# Job Hunter NL 🎯

A production-ready Python automation toolkit for job searching, filtering, CV optimization, and cover letter generation targeting the **Dutch labor market**.

## Philosophy

Designed for workers who want **maximum autonomy and strong pay** — independent, operational roles (warehouse, logistics, production, back-office) with minimal customer-facing interaction. The system hard-excludes customer service, sales, and hospitality roles.

## Features

- 🔍 **Multi-source job collection** — Indeed NL, Nationale Vacaturebank, Jobbird, Werk.nl (+ optional LinkedIn)
- 💰 **Salary parsing** — monthly, hourly, yearly, ranges, Dutch number formats → EUR/month
- 🛡️ **Scam detection** — 8 transparent heuristic rules with explanations
- 🎯 **Smart filtering** — keyword exclusions, salary floor, employment type, customer-contact scoring
- 🤖 **Autonomy scoring** — boosts rankings for independent/flexible roles
- 📊 **Multi-factor ranking** — 9-factor weighted score, configurable weights
- 📄 **ATS-optimized CVs** — master + tailored per job, in Markdown/HTML/plain text
- ✉️ **Cover letter generation** — 250–400 words, Dutch or English, human tone
- 📈 **HTML report** — sortable, filterable job table with scores
- ⚙️ **Fully configurable** — via `config/filters.yaml` and `.env`

## Project Structure

```
job_hunter_nl/
├── config/
│   ├── settings.py          # Pydantic settings
│   ├── logging_config.py    # Structured logging
│   └── filters.yaml         # All tunable parameters
├── data/
│   ├── templates/           # Example profile + CV
│   ├── raw/                 # Scraped job data
│   ├── processed/           # Filtered/ranked data
│   └── outputs/             # Final exports
├── src/
│   ├── models/              # Pydantic data models
│   ├── utils/               # Salary parser, text, dates, etc.
│   ├── sources/             # Job board adapters
│   ├── pipeline/            # Collection, filtering, ranking, export
│   ├── documents/           # CV + cover letter generation
│   └── cli/                 # Typer CLI commands
├── tests/                   # pytest test suite
├── main.py                  # Entry point
├── requirements.txt
└── pyproject.toml
```

## Installation (Ubuntu)

```bash
# 1. Clone the repository
git clone https://github.com/Decipheredmedia/Job-builder.git
cd Job-builder

# 2. Create and activate a virtual environment (Python 3.11+)
python3.11 -m venv .venv
source .venv/bin/activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Configure environment
cp .env.example .env
# Edit .env as needed (LOG_LEVEL, optional API keys)

# 5. Verify installation
python main.py --help
```

## Usage

### Collect jobs
```bash
python main.py collect-jobs --query "productiemedewerker" --location "Rotterdam"
python main.py collect-jobs --query "magazijnmedewerker,orderpicker" --max-results 100
```

### Filter and rank
```bash
python main.py filter-jobs --input data/raw/jobs_raw.json
```

### Export to HTML report + CSV
```bash
python main.py export-jobs
```

### Generate CV
```bash
python main.py update-cv --profile data/templates/candidate_profile_example.yaml
```

### Tailor CV for a specific job
```bash
python main.py tailor-cv --job data/processed/job_123.json
```

### Generate cover letter
```bash
python main.py generate-cover-letter \
  --job data/processed/job_123.json \
  --profile data/templates/candidate_profile_example.yaml
```

### Run full pipeline
```bash
python main.py run-all \
  --query "logistiek,warehouse,productiemedewerker,backoffice" \
  --profile data/templates/candidate_profile_example.yaml
```

## Configuration

Edit `config/filters.yaml` to tune:

| Parameter | Default | Description |
|---|---|---|
| `minimum_salary` | 2500 | EUR/month gross floor |
| `salary_missing_behavior` | `keep_low_rank` | `reject` or `keep_low_rank` |
| `max_scam_score` | 60 | Reject jobs above this scam risk (0–100) |
| `max_customer_contact_score` | 40 | Reject customer-facing roles (0–100) |
| `min_autonomy_score` | 20 | Minimum autonomy score required (0–100) |
| `ranking_weights` | see file | 9-factor ranking weights (must sum to 1.0) |
| `sources` | see file | Enable/disable individual job boards |

## How to customize for your own CV and jobs

1. **Copy the example profile:**
   ```bash
   cp data/templates/candidate_profile_example.yaml data/my_profile.yaml
   ```
2. **Edit `data/my_profile.yaml`** with your real name, experience, skills, certifications, and target roles.
3. **Adjust `config/filters.yaml`** — set your `minimum_salary`, preferred keywords, and `preferred_locations`.
4. **Run:**
   ```bash
   python main.py run-all --profile data/my_profile.yaml --query "YOUR ROLE KEYWORDS"
   ```
5. **Check outputs** in `data/outputs/`:
   - `jobs_report.html` — open in browser, sortable table
   - `jobs_filtered.csv` — import into spreadsheet
   - `master_cv_updated.md` — your ATS-optimized CV
   - `cover_letter_<jobid>.md` — per-job cover letter

## How to add a new job board adapter

1. Create `src/sources/your_board.py`
2. Implement `class YourBoardSource(BaseSource):`
   - Set `SOURCE_NAME = "your_board"` and `RELIABILITY_SCORE`
   - Implement `async def search(self, query, location, max_results) -> list[JobPosting]:`
   - Implement `async def parse_listing(self, url) -> Optional[JobPosting]:`
3. Register it in `src/sources/__init__.py`
4. Add enable flag in `config/filters.yaml` under `sources:`
5. Add rate limits under `rate_limit:`

## Running Tests

```bash
pytest tests/ -v
pytest tests/test_salary_parser.py -v   # salary parsing only
pytest tests/test_scam_detector.py -v   # scam detection only
```

## Source Adapter Limitations

| Source | Status | Notes |
|---|---|---|
| Indeed NL | ⚠️ May block | Respects robots.txt; fails gracefully on 403/429 |
| Nationale Vacaturebank | ✅ Stable | Most reliable free source |
| Jobbird | ✅ Stable | Good coverage |
| Werk.nl | ✅ Government | Most reliable; official UWV platform |
| LinkedIn Jobs | ❌ Fragile | Actively blocks scraping; use official API |

## Legal / Compliance Notes

- All scrapers check and respect `robots.txt` before scraping
- Configurable rate limiting prevents server overload
- Exponential backoff with tenacity on failures
- No credential theft, no login bypassing, no CAPTCHA solving
- If a source returns 403/429, the adapter logs a warning and returns an empty list
- For LinkedIn, the official [LinkedIn Jobs API](https://developer.linkedin.com/product-catalog/jobs) is strongly recommended over scraping

## Known Limitations

- Salary parsing may miss non-standard formats; `salary_confidence` reflects this
- Job board DOM structures change; selectors may need updates after site redesigns
- Cover letter generation is template-based (no LLM); quality depends on profile completeness
- Dutch province inference is heuristic based on city name matching

