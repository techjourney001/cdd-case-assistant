"""Export the case files from the CDD lakehouse to data/*.csv. Read-only.

    python -m case_assistant.export_data --profile <databricks-profile> --warehouse <warehouse-id>

Uses the Databricks CLI, so no token is handled here. Only the customers in the two highest priority tiers are exported.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import subprocess

from case_assistant.config import DATA

QUEUE = "(SELECT customer_id FROM {s}.gold_customer_review_priority WHERE priority_score >= 4)"
QUERIES = {
    "cases": """SELECT p.customer_id, p.customer_type, p.name, c.address_line1, c.town, c.postcode, p.risk_rating,
                p.last_review_date, p.review_overdue, p.mdr_gap_count, p.mdr_gaps, p.flag_structuring,
                p.high_risk_country_txns, p.large_txns, p.priority_score, p.priority_tier
                FROM {s}.gold_customer_review_priority p JOIN {s}.silver_customers c USING (customer_id)
                WHERE p.priority_score >= 4 ORDER BY p.customer_id""",
    "transactions": """SELECT transaction_id, customer_id, txn_date, amount_gbp, direction, counterparty_country
                FROM {s}.silver_transactions WHERE customer_id IN {q} ORDER BY transaction_id""",
    "owners": """SELECT customer_id, owner_name, ownership_pct FROM {s}.silver_beneficial_owners
                WHERE customer_id IN {q} ORDER BY customer_id, owner_name""",
    "links": """SELECT from_id, to_id, link_type FROM {s}.gold_entity_links
                WHERE from_id IN {q} OR (link_type = 'shared_address' AND to_id IN {q}) ORDER BY from_id, to_id, link_type""",
}


def api(profile: str, method: str, path: str, body: dict | None = None) -> dict:
    command = [shutil.which("databricks") or "databricks", "api", method, path, "-p", profile]
    if body:
        command += ["--json", json.dumps(body)]
    result = subprocess.run(command, check=True, capture_output=True, text=True, encoding="utf-8",
                            env={**os.environ, "MSYS_NO_PATHCONV": "1"})
    return json.loads(result.stdout)


def query(profile: str, warehouse: str, sql: str) -> tuple[list[str], list[list]]:
    answer = api(profile, "post", "/api/2.0/sql/statements",
                 {"warehouse_id": warehouse, "wait_timeout": "50s", "statement": " ".join(sql.split())})
    if answer["status"]["state"] != "SUCCEEDED":
        raise RuntimeError(answer["status"])
    columns = [c["name"] for c in answer["manifest"]["schema"]["columns"]]
    chunk, rows = answer["result"], []
    while True:
        rows += chunk.get("data_array") or []
        if not chunk.get("next_chunk_internal_link"):
            break
        chunk = api(profile, "get", chunk["next_chunk_internal_link"])
    if len(rows) != answer["manifest"]["total_row_count"]:
        raise RuntimeError(f"expected {answer['manifest']['total_row_count']} rows, received {len(rows)}")
    return columns, rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--profile", required=True)
    parser.add_argument("--warehouse", required=True)
    parser.add_argument("--schema", default="workspace.cdd")
    args = parser.parse_args()
    DATA.mkdir(exist_ok=True)
    for name, sql in QUERIES.items():
        columns, rows = query(args.profile, args.warehouse, sql.format(s=args.schema, q=QUEUE.format(s=args.schema)))
        with (DATA / f"{name}.csv").open("w", encoding="utf-8", newline="") as file:
            writer = csv.writer(file, lineterminator="\n")
            writer.writerow(columns)
            writer.writerows(rows)
        print(f"{name}: {len(rows):,} rows")


if __name__ == "__main__":
    main()
