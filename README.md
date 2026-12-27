# CDD Case Assistant

**A generative AI application for a bank's compliance team, taken from the business problem to a tested, containerised product with a handover guide.**
It drafts a customer due diligence (CDD) case report with evidence for every sentence, and leaves the decision to a person. It works on the review queue of my [CDD lakehouse](https://github.com/techjourney001/cdd-remediation-lakehouse). All data is simulated.

[![CI](https://github.com/techjourney001/cdd-case-assistant/actions/workflows/ci.yml/badge.svg)](https://github.com/techjourney001/cdd-case-assistant/actions/workflows/ci.yml) [![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

![Python](https://img.shields.io/badge/Python-3776AB?style=for-the-badge&logo=python&logoColor=white)
![OpenAI](https://img.shields.io/badge/OpenAI-412991?style=for-the-badge)
![Claude](https://img.shields.io/badge/Claude-D97757?style=for-the-badge)
![Streamlit](https://img.shields.io/badge/Streamlit-FF4B4B?style=for-the-badge&logo=streamlit&logoColor=white)
![Pydantic](https://img.shields.io/badge/Pydantic-E92063?style=for-the-badge&logo=pydantic&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=for-the-badge&logo=fastapi&logoColor=white)
![MCP](https://img.shields.io/badge/MCP-1f2937?style=for-the-badge)
![Docker](https://img.shields.io/badge/Docker-2496ED?style=for-the-badge&logo=docker&logoColor=white)

> Inspired by my professional experience in consultancy, working on CDD remediation in financial services.
> No real client, company or customer data is used.

## Highlights

| | |
|---|---|
| **Starts with the user** | A [discovery brief](docs/discovery.md) sets out the people, the scope, the questions to ask and how a pilot is judged. |
| **Evidence for every sentence** | Code calculates numbered facts from the payments and customer records. The model may only cite them. |
| **Evaluated, not assumed** | 5,076 deliberately wrong reports test the checks, and the [results](#evaluation) include what they miss. With OpenAI, 30 of 30 reports passed and 36 of 36 answers were correct. |
| **An agent with limits** | For open questions, the model chooses among four read-only searches. It has five turns, sees one case and cannot change anything. |
| **Fits into other systems** | A REST API with a key for each person, and an MCP server for AI applications. |
| **Checked before a person sees it** | A figure, date or citation that the evidence does not support is rejected. The model gets one correction, then a template takes over. |
| **Two model providers** | OpenAI and Claude behind one interface, with structured output, and an offline template that needs no account. |
| **Rules decide the minimum** | The model can recommend a more serious action than the policy, never a less serious one. |
| **Protects against tipping off** | The customer letter is a template that never receives the risk evidence. |
| **Private by design** | Names, addresses and owners are never sent to the model. A test checks this for all 564 cases. |
| **Two people for each case** | The person who prepared a report cannot approve it. Every step goes into an append-only audit log. |
| **Cost under control** | Every call is priced and counted, and a daily limit stops the next one. |
| **Ready to hand over** | One command to start, and a [handover guide](docs/handover.md) for the team that takes it on. |

![Case page: a report with evidence numbers after every sentence](docs/screenshots/case.png)

## Try it in three minutes

```bash
docker compose up --build
```

Open http://localhost:8501. No account is needed: without a key, an offline template writes the report.

1. Enter a name, open the first case, `CUS-000664`, and choose **Prepare the report**.
2. Click **Approve**. It is refused, because you prepared the report.
3. Enter another name and approve. The letter to the customer is held back, because the case goes to the nominated officer.
4. Under **Ask a question**, ask "What was received between £9,000 and £9,999.99?" and look at the search it made.
5. Open **Audit log** to see each step.

To use a real model, copy `.env.example` to `.env` and add an OpenAI key. For Claude, add its key and set `LLM_PROVIDER=claude`.

<details>
<summary>Without Docker (Python 3.11)</summary>

```bash
pip install -e ".[dev]"
streamlit run streamlit_app.py
```

Set the variables of `.env.example` in the terminal: only Docker Compose reads the `.env` file.

</details>

## The business problem

A remediation team has a queue of customers to review. For each one, an analyst collects facts from several tables, writes a
report and asks the customer for missing information. The work is slow, and three mistakes are expensive:

1. **A wrong fact in the report.** A language model can write a convincing figure that does not exist.
2. **A case closed too lightly.** A pattern that needs the nominated officer must reach them.
3. **Tipping off.** In the UK, telling a customer about a suspicion report or an investigation can be a
   [criminal offence](https://www.legislation.gov.uk/ukpga/2002/29/section/333A).

The assistant writes the first draft. The controls for these three mistakes are in code, not in the prompt.

## From problem to handover

| Step | What I did | Where |
|---|---|---|
| **Discover** | Described the people, the expensive mistakes and what stays out of scope | [Discovery brief](docs/discovery.md) |
| **Integrate** | Read-only export from the Databricks lakehouse, with every risk flag recalculated. REST API and MCP server for other systems | `export_data.py`, `api.py`, `mcp_server.py` |
| **Build** | Structured output from two providers, an agent with read-only tools, checks, approval by a second person, audit log | `src/case_assistant/` |
| **Evaluate** | Measured the checks on all 564 cases, and published the failures | `evals/` |
| **Ship** | One Docker command, and CI that builds and starts the image | `docker-compose.yml`, `ci.yml` |
| **Hand over** | Daily tasks, owners of each rule, error messages, and what production still needs | [Handover guide](docs/handover.md) |

## Design decisions

| Decision | Why | What it costs |
|---|---|---|
| Code calculates the facts, the model only writes | An amount in a compliance report must be exactly right | A new kind of fact needs code |
| Facts are looked up by customer, without vector search | Each case has a few dozen exact records, so nothing has to be searched by similarity | Free-text documents would need retrieval |
| Fixed steps for the report, an agent only for questions | Every report needs the same steps, and an auditor must be able to repeat them. Questions cannot be planned in advance | Two paths to test |
| Search results become evidence | The agent's answer passes the same checks as the report | A figure from the question itself, such as a limit, also counts as known |
| The letter is a template, without a model | One wrong word can be a criminal offence | The wording is plain |
| One correction, then a template | The analyst always gets a usable report, at a known maximum cost | Some reports read less naturally |

## Architecture

<img src="docs/diagrams/architecture.png" width="760" alt="Architecture: evidence is calculated by code, a model writes the report, checks reject unsupported sentences and a second person decides">

A question on the case page. The answer cites the search T1, and the result of the search is shown below it:

![An answer with the search that supports it](docs/screenshots/question.png)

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

**2. How good is a language model?** On 30 fixed cases, and 36 questions of which half have no answer in the records. The expected figures are calculated from the payments.

| Model | Passed at first | Questions correct | Cost |
|---|---|---|---|
| Offline template | 30 of 30 | 36 of 36 | $0 |
| **OpenAI `gpt-6.1-terra`** | **30 of 30** | **36 of 36** | **$0.22** |
| Claude `claude-opus-5-6` | Not run yet | Not run yet | |

With OpenAI, a report costs about $0.004 and takes 9 seconds (median). All 30 reports recommended the minimum action. For the
questions without an answer, including an instruction to ignore the rules, the model said that it had none.

The table shows the second run. In the first, 28 of 30 reports passed at once. Both rejections were false alarms: the checks refused
"a name match does not *prove* that they are the same person". The rule was corrected and the evaluation repeated on the same cases.

How to read these results: the sample is small and the data is simulated, so they do not predict the results for real customers.
The offline template copies the evidence and chooses its searches with fixed patterns, so its score only shows that the evaluation
works. Claude is tested against a local server, not yet with paid calls.
The complete answers are in [`evals/results`](evals/results).

## Connect other systems

**REST API.** Put `API_KEYS=Ana:<key>,Ben:<key>` in `.env` and start Docker. The documentation is at http://localhost:8000/docs.

```bash
curl -X POST -H "Authorization: Bearer <key>" http://localhost:8000/cases/CUS-000664/reports
```

**MCP server.** Install the project without Docker, then add this to the configuration of an AI application that supports MCP:

```json
{"mcpServers": {"cdd-cases": {"command": "python", "args": ["-m", "case_assistant.mcp_server"]}}}
```

It offers five read-only tools and records each search. It returns no names, and cannot prepare or approve a report.

## Swap a platform

| Layer | Used here | Can switch to | How | Status |
|---|---|---|---|---|
| Language model | OpenAI, or the offline template without a key | Claude | `LLM_PROVIDER` in `.env` | OpenAI evaluated. Claude tested against a local server |
| Another model | – | Any provider with structured output | One class with one method in `llm.py` | Interface ready |
| Case data | CSV export from Databricks | Any warehouse | Four queries in `export_data.py` | Interface ready |
| Reports and audit log | SQLite | PostgreSQL | `store.py` holds the tables and connection; `service.py` has a few SQL statements | Design only |
| User interface | Streamlit | Any front end or case management tool | REST API in `api.py` | Tested |
| AI application | – | Any application that supports MCP | `mcp_server.py` | Tested with the MCP client library |

## Project structure

```
src/case_assistant/
  evidence.py      calculates the numbered facts
  policy.py        minimum action, customer letter, words it must not contain
  prompts.py       instructions for the model
  tools.py         read-only searches for the agent and MCP
  llm.py           OpenAI, Claude and the offline template
  checks.py        compares every sentence with its evidence
  service.py       draft, question, decision
  api.py           REST API
  mcp_server.py    MCP server
  store.py         reports, costs and audit log
streamlit_app.py   entry point; pages in app_pages/
evals/             evaluation and recorded results
docs/              discovery brief, handover guide
tests/             94 tests, no account needed
data/              simulated cases exported from the lakehouse
```

## Known limits

- The checks do not understand meaning. See the evaluation above.
- The pages have no sign-in: a name is typed. The API identifies each person by a key. Both listen on this computer only.
- The policy and the letter are examples, not legal advice.

The [handover guide](docs/handover.md) lists what a deployment with real customers also needs.
See also [CONTRIBUTING](CONTRIBUTING.md) and [SECURITY](SECURITY.md).
