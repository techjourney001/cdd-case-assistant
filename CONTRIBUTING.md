# Contributing

1. Create a branch: `feature/…`, `fix/…`, `docs/…` or `chore/…`.
2. Run the checks. They need Python 3.11 and no account:
   ```bash
   pip install -e ".[dev]"
   ruff check .
   pytest
   python evals/run.py
   ```
3. Open a pull request and merge when CI is green.

After a change to `prompts.py`, `checks.py` or the model, run the evaluation with that model too. It shows the estimated cost
first and makes paid calls only with `--yes`.

## Diagram

The diagram in the README is a PNG file. To change it, edit its `.mmd` source and export it again:

```bash
npx -p @mermaid-js/mermaid-cli mmdc -i docs/diagrams/architecture.mmd -o docs/diagrams/architecture.png -s 2
```
