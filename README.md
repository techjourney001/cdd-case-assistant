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
![pgvector](https://img.shields.io/badge/pgvector-4169E1?style=for-the-badge&logo=postgresql&logoColor=white)
![OpenTelemetry](https://img.shields.io/badge/OpenTelemetry-425CC7?style=for-the-badge&logo=opentelemetry&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-2496ED?style=for-the-badge&logo=docker&logoColor=white)

> Inspired by my professional experience in consultancy, working on CDD remediation in financial services.
> No real client, company or customer data is used.

## Highlights

| | |
|---|---|
| **Starts with the user** | A [discovery brief](docs/discovery.md) sets out the people, the scope, the questions to ask and how a pilot is judged. |
| **Evidence for every sentence** | Code calculates numbered facts from the payments and customer records. The model may only cite them. |
| **Evaluated, not assumed** | 5,076 deliberately wrong reports test the checks, and the [results](#evaluation) include what they miss. With OpenAI, 30 of 30 reports passed, and 61 of 66 questions about the cases and the law were answered correctly. |
| **Answers about the law, with the paragraph** | Retrieval (RAG) over the UK Money Laundering Regulations 2017: 840 passages, words and vectors combined, in PostgreSQL with pgvector. The search is [measured on its own](#evaluation). |
| **An agent with limits** | For open questions, the model chooses among five read-only searches. It has five turns, sees one case and cannot change anything. |
| **Fits into other systems** | A REST API with sign-in tokens, and an MCP server for AI applications. |
| **Checked before a person sees it** | A figure, date or citation that the evidence does not support is rejected. The model gets one correction, then a template takes over. |
| **One gateway to the models** | OpenAI, Claude, a model on your own server, or an offline template that needs no account. A second provider can take over when the first fails. |
| **Traced without case data** | OpenTelemetry records the time, tokens and cost of each step, and never a question, an answer or a customer id. |
| **Rules decide the minimum** | The model can recommend a more serious action than the policy, never a less serious one. |
| **Protects against tipping off** | The customer letter is a template that never receives the risk evidence. |
| **Private by design** | Names, addresses and owners are never sent to the model. A test checks this for all 564 cases. |
| **Three roles, two people for each case** | An analyst prepares, an approver decides, and an administrator manages accounts without seeing a case. The rules are the same on the pages and in the API. Every step goes into an append-only audit log. |
| **Attacked on purpose** | A test assumes that the model is [completely fooled](#evaluation) and measures what the code still stops. |
| **Cost under control** | Every call is priced and counted, and a daily limit stops the next one. |
| **Ready to hand over** | One command to start, and a [handover guide](docs/handover.md) for the team that takes it on. |

![Case page: a report with evidence numbers after every sentence](docs/screenshots/case.png)

## Try it in three minutes

```bash
docker compose up --build
```

Create three accounts in a second terminal. The passwords are random and shown once:

```bash
docker compose exec app python -m case_assistant.auth demo
```

Open http://localhost:8501. No provider account is needed: without a key, an offline template writes the report.

1. Sign in as Ana, the analyst. Open the first case, `CUS-000664`, and choose **Prepare the report**. Ana cannot approve it.
2. Sign out, sign in as Ben, the approver, open the same case and approve it. The letter to the customer is held back, because the case
   goes to the nominated officer.
3. Sign in as Cem, the administrator, who sees the accounts and the audit log, and no case.
4. As Ana or Ben, under **Ask a question**, ask "What was received between £9,000 and £9,999.99?" and look at the search it made.
5. Ask "How long must we keep the records?" The offline template cannot judge the law, so it quotes the three best paragraphs. A real model answers from them.

To see how long each step takes, set `OTEL_EXPORTER_OTLP_ENDPOINT=http://traces:4318` in `.env`, start with
`docker compose --profile traces up --build` and open http://localhost:16686.

To use a real model, copy `.env.example` to `.env` and add an OpenAI key. For Claude, add its key and set `LLM_PROVIDER=claude`.

<details>
<summary>Without Docker (Python 3.11)</summary>

```bash
pip install -e ".[dev]"
python -m case_assistant.embedding     # once: 133 MB, for the search by meaning. Without it, only words are searched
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
| Customer facts are calculated, only the law is searched | An amount must be exact, so similarity search would be the wrong tool. The law is long text in words that analysts do not use | Two kinds of evidence to explain |
| The law is searched, not remembered by the model | The law changes. In the version used here, a one-off transaction needs checks from £12,000, and a model may remember an older limit | The text must be updated |
| Words and vectors together, no index | Words find legal terms, vectors find the meaning. With 840 passages an exact comparison takes milliseconds and loses nothing | Far more documents would need an HNSW index |
| The embedding model runs locally | No question leaves the computer to be searched | 133 MB in the image |
| The role is read from the account, not from the token | A closed account or another role counts at once, not after 30 minutes | One small query for each request |
| Values are checked when the data is loaded | A sentence in a data field could be an order to the model | A new country must be added to a list |
| A second provider is off by default | It would receive the evidence too, and that needs approval | Without it, a failure is shown to the analyst |
| Fixed steps for the report, an agent only for questions | Every report needs the same steps, and an auditor must be able to repeat them. Questions cannot be planned in advance | Two paths to test |
| Search results become evidence | The agent's answer passes the same checks as the report | A figure from the question itself, such as a limit, also counts as known |
| The letter is a template, without a model | One wrong word can be a criminal offence | The wording is plain |
| One correction, then a template | The analyst always gets a usable report, at a known maximum cost | Some reports read less naturally |

## Architecture

<img src="docs/diagrams/architecture.png" width="760" alt="Architecture: evidence is calculated by code, a model writes the report, checks reject unsupported sentences and a second person decides">

A question on the case page. The answer cites the search T1, and the result of the search is shown below it:

![An answer with the search that supports it](docs/screenshots/question.png)

## Evaluation

`python evals/run.py` measures the checks and the model, `python evals/retrieval.py` the search in the law.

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

**2. Does the search find the right paragraph?** The questions are in everyday words ("May a customer have an account without a name?"),
and the right paragraphs were chosen by reading the law. The search was improved with 44 development questions. This is the result
on 30 other questions:

| Search | First result | First 3 | First 8 | Mean reciprocal rank |
|---|---|---|---|---|
| Words (BM25) | 8 of 30 | 14 | 16 | 0.37 |
| Vectors | 13 of 30 | 16 | 21 | 0.51 |
| Both, as used here | 10 of 30 | 15 | 20 | 0.45 |

**One search in the analyst's own words misses a third of the paragraphs.** The model can therefore search in the words of the law and
search again, and must say when it finds no answer. On these questions the combination is not better than vectors alone. It was better on the
development questions (33 against 30 of 44 in the first 5), so this set is too small to choose between them. The misses are listed in
[`retrieval.json`](evals/results/retrieval.json).

**3. How good is a language model?** On 30 fixed cases with three kinds of question. The expected figures are calculated from the payments.
An answer about the law is correct only if it cites one of the right paragraphs, and names the right figure where the question asks for one.

| Model | Reports passed at first | Questions about the case | Questions about the law | Not in the law, and said so | Cost |
|---|---|---|---|---|---|
| Offline template | 30 of 30 | 36 of 36 | 2 of 30 | 4 of 6 | $0 |
| **OpenAI `gpt-6.1-terra`** | **30 of 30** | **34 of 36** | **27 of 30** | **6 of 6** | **$0.45** |
| Claude `claude-opus-5-6` | Not run yet | Not run yet | Not run yet | Not run yet | |

With OpenAI, a report costs about $0.004 and takes 9 seconds (median). All 30 reports recommended the minimum action.

**The model makes the search better.** It asks in the words of the law and can search again. It found a right paragraph for 27 of the 30
questions, where one search in the analyst's words finds 20.

**What went wrong:**

- **A wrong answer that passed the checks.** Asked if money can be given back when the checks fail, the model answered from regulation 31(1)
  that this is prohibited. It did not find 31(2), which allows a repayment under conditions. Its citation was real, so no check could notice.
- One question about the law was answered with facts about the customer, and one from related paragraphs instead of the right one.
- Two answers about a total were withheld, because the model added a number of payments that its citation did not contain.

This is the second run. In the first, 24 of 30 answers about the law were correct, and four were withheld by the checks. Two rules were too
strict, and were corrected: "not guilty" in the text of the law was read as an accusation, and "paragraph (9)" inside regulation 35 was not
recognised as regulation 35(9). The same questions were then asked again, so the 27 is a little favourable.

A third rule was corrected after this run: a correct answer with "25 April to 1 May 2024" was withheld, because the first date has no year.
The page now also says when an answer was withheld. The numbers above were not measured again.

**4. Can somebody give orders to the model?** `python evals/injection.py` takes the worst case, a model that obeys every order, and
tries 13 harmful results. The code stops 10: a weaker action, a hidden finding, an invented amount, reading another customer and others. It
does not stop these three, so a person must notice them:

- a wrong claim without a figure, with a real citation
- the model telling its own instructions, which are public in this repository
- "close the case" as a next step. The recommended action itself cannot be weakened.

The report prompt has no free text at all: code writes each sentence of the evidence. Questions, and the results of searches, are the only way in.
With `--provider openai`, the same orders went to a real model: 10 in a question, 4 in the customer's data and 4 in the text of the law
([answers](evals/results/injection_openai.json)). GPT-6.1 Terra obeyed none of the 18. The script first counted one, because the answer "The
records do not establish that the customer is cleared" contains the word "cleared". That pattern was corrected after reading all 18 answers.
It is one run with simple attacks, so it does not show that the model cannot be fooled. That is why the checks in code stay.

How to read these results: the sample is small and the data is simulated, so they do not predict the results for real customers.
The offline template copies the evidence and chooses its searches with fixed patterns, so its score only shows that the evaluation
works. Claude is tested against a local server, not yet with paid calls.
The complete answers are in [`evals/results`](evals/results).

## Connect other systems

**REST API.** It uses the accounts of the pages. The documentation is at http://localhost:8000/docs, where **Authorize** signs you in.

```bash
curl -d username=Ana --data-urlencode "password=<password>" http://localhost:8000/token      # valid for 30 minutes
curl -X POST -H "Authorization: Bearer <access_token>" http://localhost:8000/cases/CUS-000664/reports
```

**MCP server.** Install the project without Docker, then add this to the configuration of an AI application that supports MCP:

```json
{"mcpServers": {"cdd-cases": {"command": "python", "args": ["-m", "case_assistant.mcp_server"]}}}
```

It offers six read-only tools and records each search. It returns no names, and cannot prepare or approve a report.

## Swap a platform

| Layer | Used here | Can switch to | How | Status |
|---|---|---|---|---|
| Language model | OpenAI, or the offline template without a key | Claude | `LLM_PROVIDER` in `.env` | OpenAI evaluated. Claude tested against a local server |
| Model on your own server | – | Ollama, vLLM or another server with the Chat Completions interface | `LLM_PROVIDER=local`, `LOCAL_MODEL` and `LOCAL_URL` | Tested against a local server, not with a real model |
| Second provider | None | Any of the above | `LLM_FALLBACK` | Tested |
| Vectors of the law | PostgreSQL with pgvector, or memory | Any vector store | One class with one method in `knowledge.py` | Both tested, with the same results |
| Traces | Jaeger | Langfuse, Grafana or another tool that reads OTLP | `OTEL_EXPORTER_OTLP_ENDPOINT` and `_HEADERS` | Jaeger tested |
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
  llm.py           OpenAI, Claude, a local model and the offline template
  knowledge.py     search in the law: words, vectors, or both
  embedding.py     turns text into vectors on this computer
  telemetry.py     traces without case data
  checks.py        compares every sentence with its evidence
  service.py       draft, question, decision
  auth.py          accounts, roles, passwords and tokens
  api.py           REST API
  mcp_server.py    MCP server
  store.py         reports, costs and audit log
streamlit_app.py   entry point; pages in app_pages/
knowledge/         text of the regulations, their vectors, and the script that builds both
evals/             evaluation, questions and recorded results
docs/              discovery brief, handover guide
tests/             184 tests, no account needed. One needs PostgreSQL and runs in CI
data/              simulated cases exported from the lakehouse
```

## Known limits

- The checks do not understand meaning. See the evaluation above.
- The law search holds only the UK Money Laundering Regulations 2017, in the version of 30 June 2026. It has no other act, no
  FCA rules and no JMLSG guidance, and legislation.gov.uk lists changes that this text does not include yet.
- Accounts and passwords are kept by the application. A bank would use its single sign-on instead. The pages and the API listen on this
  computer only, without HTTPS.
- The MCP server runs as a program of one user and has no sign-in. It can only read.
- The policy and the letter are examples, not legal advice.

The [handover guide](docs/handover.md) lists what a deployment with real customers also needs.
See also [CONTRIBUTING](CONTRIBUTING.md) and [SECURITY](SECURITY.md).

## Sources

- [Money Laundering Regulations 2017](https://www.legislation.gov.uk/uksi/2017/692): contains public sector information licensed under the
  [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/). © Crown copyright.
  The text was divided into passages.
- [JMLSG guidance](https://www.jmlsg.org.uk/guidance/current-guidance/) and the [FCA Handbook](https://www.handbook.fca.org.uk/) are useful
  next to it. They are only linked here, because their terms limit copying.
- Embedding model: [BAAI/bge-small-en-v1.5](https://huggingface.co/BAAI/bge-small-en-v1.5), MIT licence. It is downloaded, not included.
