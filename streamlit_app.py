import streamlit as st

from case_assistant.config import MODELS, PROVIDER

st.set_page_config(layout="wide")
page = st.navigation([
    st.Page("app_pages/queue.py", title="Case queue", icon=":material/inbox:", default=True,
            help="Customers in the two highest priority tiers. Filter by tier and status, then open a case."),
    st.Page("app_pages/case.py", title="Case", icon=":material/folder_open:",
            help="One case: the evidence, the drafted report, questions, the customer letter and the decision."),
    st.Page("app_pages/audit.py", title="Audit log", icon=":material/history:",
            help="Every report, question and decision, with the cost of the language model today."),
], position="top")
with st.sidebar:
    st.text_input("Your name", key="person", persist_state="session", help="Recorded in the audit log")
    st.caption(f"Language model: {MODELS[PROVIDER]}")
    st.caption("All customers and payments are simulated.")
st.title(page.title, icon=page.icon)
page.run()
