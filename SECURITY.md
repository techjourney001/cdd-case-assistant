# Security

Please report a vulnerability privately with **Report a vulnerability** on the
[Security tab](https://github.com/techjourney001/cdd-case-assistant/security), not in a public issue.

- All data in this repository is simulated. It must never contain real personal or company data.
- Credentials are never committed. They come from environment variables or GitHub secrets, and secret scanning with push protection is on.
- Customer names, addresses and owners are never sent to a language model. A test checks this for every case.
- A second provider receives the evidence only if `LLM_FALLBACK` is set. The search in the law runs on this computer.
- Traces contain names of steps, times, tokens and cost. Tests check that they hold no question, answer, name or customer id.
- The agent and the MCP server can only read. They see one case and the customers linked to it, and each search is recorded.
- Everybody signs in. Passwords are stored as scrypt hashes, five wrong ones lock an account for 15 minutes, and tokens end after 30 minutes
  or as soon as the account, its role or its password changes. Each change by an administrator is recorded.
- Each value that reaches the model is checked when the data is loaded. `evals/injection.py` shows what a fooled model could still do.
- The pages and the API listen on this computer only, without HTTPS. Read [the handover guide](docs/handover.md) before sharing it.
