import pandas as pd
import streamlit as st

from case_assistant.policy import ACTION_NAMES, minimum_action
from case_assistant.ui import allowed, service

allowed("read")
app = service()
status = {r["customer_id"]: r["status"] for r in app.store.rows("SELECT customer_id, status FROM reports ORDER BY id")}
rows = pd.DataFrame([{
    "Customer": c.customer_id, "Name": c.name or "(missing)", "Type": c.customer_type, "Risk": c.risk_rating,
    "Tier": c.tier.split(" - ")[1], "Score": c.score, "Minimum action": ACTION_NAMES[minimum_action(c)],
    "Status": status.get(c.customer_id, "new").capitalize(), "Open": ":material/folder_open: Open",
} for c in app.cases.values()]).sort_values(["Score", "Customer"], ascending=[False, True])

with st.container(horizontal=True):
    st.metric("Cases", len(rows), border=True)
    st.metric("Urgent", int((rows["Tier"] == "Urgent").sum()), border=True)
    st.metric("Waiting for a decision", int((rows["Status"] == "Waiting").sum()), border=True)
    st.metric("Approved", int((rows["Status"] == "Approved").sum()), border=True)

with st.container(horizontal=True, vertical_alignment="bottom"):
    tier = st.segmented_control("Tier", ["Urgent", "High"], key="tier", bind="query-params")
    state = st.segmented_control("Status", ["New", "Waiting", "Returned", "Approved"], key="status", bind="query-params")
    find = st.text_input("Customer number or name", key="find", persist_state="session")
if tier:
    rows = rows[rows["Tier"] == tier]
if state:
    rows = rows[rows["Status"] == state]
if find:
    rows = rows[(rows["Customer"] + " " + rows["Name"]).str.contains(find, case=False, regex=False)]


def open_case() -> None:
    st.session_state.customer = rows.iloc[st.session_state.open_row.row]["Customer"]
    st.switch_page("app_pages/case.py")


if rows.empty:
    st.info("No case matches the filters.")
else:
    st.dataframe(rows, hide_index=True, height=520, alt="Cases, the highest priority score first",
                 column_config={"Open": st.column_config.ButtonColumn("Open", key="open_row", on_click=open_case)})
