import json

import pandas as pd
import streamlit as st

from case_assistant.auth import MAY
from case_assistant.evidence import Evidence, build_evidence
from case_assistant.llm import ModelError
from case_assistant.policy import ACTION_NAMES, minimum_action
from case_assistant.schemas import Action, Report
from case_assistant.service import NotAllowed, letter_status
from case_assistant.ui import allowed, plain, service, show

person = allowed("read")
app = service()
queue = sorted(app.cases, key=lambda k: (-app.cases[k].score, k))
if st.session_state.get("customer") not in app.cases:
    st.session_state.customer = queue[0]
key = st.selectbox("Customer", queue, key="customer", persist_state="session")
case = app.cases[key]
found = app.store.rows("SELECT * FROM reports WHERE customer_id = ? ORDER BY id DESC LIMIT 1", key)
row = found[0] if found else None

st.table({"Name": plain(case.name or "(missing)"), "Address": plain(case.address or "(missing)"),
          "Priority": f"{case.tier.split(' - ')[1]}, score {case.score}",
          "Minimum action": ACTION_NAMES[minimum_action(case)],
          "Status": (row["status"] if row else "new").capitalize()}, border="horizontal", width="content")
notice = st.container()  # always there: without it the tabs move when the message goes, and the first tab opens
if message := st.session_state.pop("message", None):
    notice.success(message)


def attempt(action, message: str) -> None:
    try:
        with st.spinner("Working"):
            action()
    except (NotAllowed, ModelError) as error:
        st.error(str(error))
    else:
        st.session_state.message = message
        st.rerun()


report_tab, evidence_tab, question_tab = st.tabs(["Report", "Evidence", "Ask a question"])
with report_tab:
    if row is None or row["status"] == "returned":
        if row:
            st.warning(plain(row["note"]), title=f"Returned by {plain(row['reviewed_by'])}")
        if person.role not in MAY["prepare"]:
            st.info("An analyst prepares the report.")
        elif st.button("Prepare the report", type="primary", icon=":material/edit_note:"):
            attempt(lambda: app.prepare(key, person), "The report is ready. An approver must decide.")
    if row:
        report = Report.model_validate_json(row["report"])
        st.caption(f"Prepared by {plain(row['prepared_by'])} on {row['created_at'][:16].replace('T', ' ')} UTC with "
                   f"{row['model']}. Every sentence passed the automatic checks.")
        if row["fallback"]:
            st.warning("The language model's report failed the checks twice, so this report was written from a template.")
        st.subheader("Summary")
        show(report.summary)
        st.subheader("Findings")
        show(report.findings)
        st.subheader(f"Recommended action: {ACTION_NAMES[report.recommended_action]}")
        show([report.reason])
        st.subheader("Next steps")
        st.markdown("\n".join(f"- {plain(step)}" for step in report.next_steps))

        if row["status"] == "waiting" and person.role not in MAY["decide"]:
            st.info("This report is waiting for an approver.")
        elif row["status"] == "waiting":
            with st.form("decision"):
                st.subheader("Decision")
                actions = list(Action)[list(Action).index(minimum_action(case)):]
                action = st.selectbox("Final action", actions, index=actions.index(report.recommended_action),
                                      format_func=ACTION_NAMES.get, key=f"action_{row['id']}")
                note = st.text_area("Note", key=f"note_{row['id']}",
                                    help="Required if you change the action or return the report")
                letter = st.text_area("Letter to the customer", row["letter"], height=300, key=f"letter_{row['id']}",
                                      help="It must not mention any risk, report or investigation") if row["letter"] else None
                with st.container(horizontal=True):
                    approve = st.form_submit_button("Approve", type="primary", icon=":material/check:")
                    send_back = st.form_submit_button("Return", icon=":material/undo:")
            if approve or send_back:
                attempt(lambda: app.decide(row["id"], person, approve, Action(action), note, letter),
                        "Approved." if approve else "Returned.")
        elif row["status"] == "approved":
            st.subheader("Decision")
            st.table({"Final action": ACTION_NAMES[Action(row["final_action"])], "Decided by": plain(row["reviewed_by"]),
                      "Note": plain(row["note"] or "None"),
                      "Letter": letter_status("approved", row["final_action"], row["letter"]).capitalize()},
                     border="horizontal", width="content")
            if row["letter"]:
                st.code(row["letter"], language=None, wrap_lines=True)

with evidence_tab:
    waiting = row and row["status"] != "returned"
    evidence = [Evidence(**e) for e in json.loads(row["evidence"])] if waiting else build_evidence(case)
    st.table(pd.DataFrame([{"Id": e.id, "Fact": plain(e.text.split(" Payments: ")[0]), "Source": plain(e.source)}
                           for e in evidence]), hide_index=True, border="horizontal", alt="The numbered evidence of this case")
    records = {i for e in evidence for i in e.records}
    if records:
        st.subheader("Payments behind the evidence")
        st.dataframe(pd.DataFrame([{"Payment": t.id, "Date": t.day, "Amount": float(t.amount), "Direction": t.direction,
                                    "Country": t.country} for t in case.transactions if t.id in records]), hide_index=True,
                     alt="Payments that the evidence refers to",
                     column_config={"Amount": st.column_config.NumberColumn(format="£%,.2f")})

with question_tab:
    with st.form("question"):
        question = st.text_input("Question", max_chars=500, key="question_text",
                                 placeholder="How many payments were just below £10,000? Or: how long must we keep the records?")
        ask = st.form_submit_button("Ask", icon=":material/search:")
    if ask:
        try:
            with st.spinner("Working"):
                answer, tools = app.ask(key, question, person)
        except (NotAllowed, ModelError) as error:
            st.error(str(error))
        else:
            if answer.answered:
                show(answer.statements)
            elif tools.withheld:
                st.warning("An answer was written, but it is not shown: a part of it did not pass the checks. "
                           "Ask in other words, or use the evidence and the search results.")
            else:
                st.info("The evidence does not answer this question.")
            searches = [e for e in tools.evidence if e.id[0] in "TR"]
            if searches:
                with st.expander(f"Search results for this answer: {len(searches)}", expanded=True):
                    st.table(pd.DataFrame([{"Id": e.id, "Result": plain(e.text)} for e in searches]), hide_index=True,
                             border="horizontal", alt="Results of the searches")
