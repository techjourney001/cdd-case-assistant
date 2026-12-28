# Handover guide

For the team that will run and own the case assistant.

## Daily use

| Task | How |
|---|---|
| Start | `docker compose up --build --detach`, then open http://localhost:8501 |
| Stop | `docker compose down`. Reports and the audit log stay in the `cases` volume. |
| Back up | `docker compose exec app python -c "import sqlite3; sqlite3.connect('local/cases.db').execute(\"VACUUM INTO 'local/backup.db'\")"`, then `docker compose cp app:/app/local/backup.db .` |
| Load a new extract | Run `python -m case_assistant.export_data --profile … --warehouse …`, change `AS_OF` in `config.py` to its date, run `pytest`, then build again |
| Give a system access to the API | Add `name:key` to `API_KEYS` in `.env` and restart. Remove it to withdraw access |
| Update the law | Download the XML of [the regulations](https://www.legislation.gov.uk/uksi/2017/692), run `python knowledge/build.py <file>`, then `python evals/retrieval.py`, and build again. PostgreSQL loads the new vectors at the next start |
| Send traces to another tool | Set `OTEL_EXPORTER_OTLP_ENDPOINT` and its key in `OTEL_EXPORTER_OTLP_HEADERS` |
| Change the model | Set `LLM_PROVIDER` and the model in `.env`. Add its price to `PRICES` in `config.py`, then run the evaluation |

## Where each decision lives

| Decision | File | Owner |
|---|---|---|
| Lowest action for a case, words not allowed in a letter, letter text | `src/case_assistant/policy.py` | Compliance |
| What counts as evidence | `src/case_assistant/evidence.py` | Data team. It repeats the rules of the lakehouse, and stops if the two disagree |
| What makes a report unacceptable | `src/case_assistant/checks.py` | Compliance and engineering |
| What the agent may search | `src/case_assistant/tools.py` | Data protection and engineering |
| Which law can be searched | `knowledge/` | Compliance |
| Instructions for the model | `src/case_assistant/prompts.py` | Engineering |

## If something goes wrong

| Message | Meaning | What to do |
|---|---|---|
| "the daily limit … would be exceeded" | The next call could pass `DAILY_LIMIT_USD` | Wait until the next day (UTC), or raise the limit |
| "OpenAI: AuthenticationError", or the same for Claude | The key is missing, wrong or withdrawn | Replace it in `.env` and restart |
| "gave no usable answer" | The model refused, or its answer was cut off | Try again. Set `LLM_PROVIDER=offline` to continue without a model, or `LLM_FALLBACK` for a second one |
| "this report was written from a template" | The model's report failed the checks twice | The report can be used. If this is frequent, run the evaluation |
| "the transactions give …, but the gold table says …" | The export and the rules disagree | Do not use the case. Export again and compare the rules |
| "The log was changed outside the application" | A line of the audit log was edited | Keep the file, stop the application and tell the security team |

## Before real customers

This version works on simulated data. A real deployment also needs:

1. **Sign-in and roles.** On the pages a name is typed, so "a second person decides" relies on honesty. The API uses keys. Use the company's single
   sign-on and give the right to decide to named reviewers.
2. **A shared database** such as PostgreSQL, with backups. SQLite suits one server.
3. **Audit storage that administrators cannot rewrite.** The hash chain shows that a line was edited. It cannot show that the
   newest lines were removed or that the whole log was replaced.
4. **Approval for the model provider:** region, retention and contract. Payment numbers, amounts and dates are sent to it, and
   the number of another customer who shares the address.
5. **Review of the policy and the letter** by compliance and legal.
6. **A pilot** in which analysts mark each sentence as right or wrong. The automatic checks cannot judge meaning.
