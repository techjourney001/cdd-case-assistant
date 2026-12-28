import pandas as pd
import streamlit as st

from case_assistant.ui import allowed, service

allowed("audit")
app = service()
rows = app.store.rows("SELECT id, at, person, event, customer_id, detail FROM audit ORDER BY id DESC LIMIT 1000")
with st.container(horizontal=True):
    st.metric("Spent on the language model today", f"${app.store.spent_today():.4f}", border=True)
    st.metric("Daily limit", f"${app.daily_limit:.2f}", border=True)
if app.store.audit_is_intact():
    st.success("The log is complete: each line matches the one before it.")
else:
    st.error("The log was changed outside the application.")
if rows:
    st.dataframe(pd.DataFrame(rows).rename(columns={"id": "Line", "at": "Time (UTC)", "person": "Person", "event": "Event",
                                                    "customer_id": "Customer", "detail": "Detail"}),
                 hide_index=True, alt="Audit log, the newest line first",
                 column_config={"Detail": st.column_config.TextColumn(width="large")})
else:
    st.info("Nothing has been recorded yet.")
