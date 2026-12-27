# CDD Case Assistant

**Drafts a case report for a customer due diligence (CDD) review, with evidence for every sentence, and leaves the decision to a person.**
It works on the review queue of my [CDD lakehouse](https://github.com/techjourney001/cdd-remediation-lakehouse). All data is simulated.

[![CI](https://github.com/techjourney001/cdd-case-assistant/actions/workflows/ci.yml/badge.svg)](https://github.com/techjourney001/cdd-case-assistant/actions/workflows/ci.yml) [![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

![Python](https://img.shields.io/badge/Python-3776AB?style=for-the-badge&logo=python&logoColor=white)
![OpenAI](https://img.shields.io/badge/OpenAI-412991?style=for-the-badge)
![Claude](https://img.shields.io/badge/Claude-D97757?style=for-the-badge)
![Streamlit](https://img.shields.io/badge/Streamlit-FF4B4B?style=for-the-badge&logo=streamlit&logoColor=white)
![Pydantic](https://img.shields.io/badge/Pydantic-E92063?style=for-the-badge&logo=pydantic&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-2496ED?style=for-the-badge&logo=docker&logoColor=white)

> Inspired by my professional experience in consultancy, working on CDD remediation in financial services.
> No real client, company or customer data is used.

## Highlights

| | |
|---|---|
| **Evidence for every sentence** | Code calculates numbered facts from the payments and customer records. The model may only cite them. |
| **Checked before a person sees it** | A figure, date or citation that the evidence does not support is rejected. The model gets one correction, then a template takes over. |
| **Rules decide the minimum** | The model can recommend a more serious action than the policy, never a less serious one. |
| **Protects against tipping off** | The customer letter is a template that never receives the risk evidence. |
| **Private by design** | Names, addresses and owners are never sent to the model. A test checks this for all 564 cases. |
| **Two people for each case** | The person who prepared a report cannot approve it. Every step goes into an append-only audit log. |
| **Cost under control** | Every call is priced and counted, and a daily limit stops the next one. |
| **Ready to hand over** | One command to start, and a [handover guide](docs/handover.md) for the team that takes it on. |

![Case page: a report with evidence numbers after every sentence](docs/screenshots/case.png)

## The business problem

A remediation team has a queue of customers to review. For each one, an analyst collects facts from several tables, writes a
report and asks the customer for missing information. The work is slow, and three mistakes are expensive:

1. **A wrong fact in the report.** A language model can write a convincing figure that does not exist.
2. **A case closed too lightly.** A pattern that needs the nominated officer must reach them.
3. **Tipping off.** In the UK, telling a customer about a suspicion report or an investigation can be a
   [criminal offence](https://www.legislation.gov.uk/ukpga/2002/29/section/333A).

The assistant writes the first draft. The controls for these three mistakes are in code, not in the prompt.

## Architecture

<img src="docs/diagrams/architecture.png" width="760" alt="Architecture: evidence is calculated by code, a model writes the report, checks reject unsupported sentences and a second person decides">

## Start

```bash
docker compose up --build
```

Open http://localhost:8501, enter a name and open a case. No account is needed: without a key, an offline template writes the report.

To use a real model, copy `.env.example` to `.env` and add an OpenAI key. For Claude, add its key and set `LLM_PROVIDER=claude`.

<details>
<summary>Without Docker (Python 3.11)</summary>

```bash
pip install -e ".[dev]"
streamlit run streamlit_app.py
```

Set the variables of `.env.example` in the terminal: only Docker Compose reads the `.env` file.

</details>

## Evaluation

`python evals/run.py` measures two things.

**1. Do the checks catch a wrong report?** Each error below was put into a correct report of each of the 564 cases.

| Error | Caught |
|---|---|
| Invented amount | 564 of 564 |
| Invented date | 563 of 564 |
| Evidence that does not exist | 564 of 564 |
| No citation | 564 of 564 |
| True figure, wrong citation | 564 of 564 |
| Statement of guilt | 564 of 564 |
| Finding left out | 564 of 564 |
| Action too weak | 564 of 564 |
| **False claim without a figure** | **0 of 564** |

All 564 correct reports were accepted. The last row is the limit of this method: the checks compare figures, not meaning. The one
missed date is the same limit, because the invented date was a real date in the cited evidence. This is why a person decides.

**2. How good is a language model?** On 30 fixed cases and 30 questions, some of which have no answer in the evidence.

| Model | Passed at first | Questions correct | Cost |
|---|---|---|---|
| Offline template | 30 of 30 | 30 of 30 | $0 |
| OpenAI `gpt-6.1-terra` | Not run yet | Not run yet | |
| Claude `claude-opus-5-6` | Not run yet | Not run yet | |

The offline template copies the evidence, so its score only shows that the evaluation works. The connections to OpenAI and Claude
are tested against a local server, not yet with paid calls.

## Swap a platform

| Layer | Used here | Can switch to | How | Status |
|---|---|---|---|---|
| Language model | OpenAI, or the offline template without a key | Claude | `LLM_PROVIDER` in `.env` | Tested against a local server |
| Another model | – | Any provider with structured output | One class with one method in `llm.py` | Interface ready |
| Case data | CSV export from Databricks | Any warehouse | Four queries in `export_data.py` | Interface ready |
| Reports and audit log | SQLite | PostgreSQL | `store.py` holds the tables and connection; `service.py` has a few SQL statements | Design only |
| User interface | Streamlit | API or another front end | Call `service.py`; it does not depend on Streamlit | Interface ready |

## Project structure

```
src/case_assistant/
  evidence.py      calculates the numbered facts
  policy.py        minimum action, customer letter, words it must not contain
  prompts.py       instructions for the model
  llm.py           OpenAI, Claude and the offline template
  checks.py        compares every sentence with its evidence
  service.py       draft, question, decision
  store.py         reports, costs and audit log
streamlit_app.py   entry point; pages in app_pages/
evals/             evaluation and recorded results
tests/             58 tests, no account needed
data/              simulated cases exported from the lakehouse
```

## Known limits

- The checks do not understand meaning. See the evaluation above.
- There is no sign-in: a name is typed. The application listens on this computer only.
- The policy and the letter are examples, not legal advice.

The [handover guide](docs/handover.md) lists what a deployment with real customers also needs.
See also [CONTRIBUTING](CONTRIBUTING.md) and [SECURITY](SECURITY.md).
