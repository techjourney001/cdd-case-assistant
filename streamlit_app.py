import streamlit as st

from case_assistant.auth import MAY, NotAllowed, SignInFailed
from case_assistant.config import MODELS, PROVIDER
from case_assistant.ui import accounts, sign_in, user

st.set_page_config(page_title="CDD Case Assistant", layout="wide")
person = user()

if person is None:
    st.title("CDD Case Assistant")
    with st.form("sign_in", width=420):
        name = st.text_input("Name", key="name")
        password = st.text_input("Password", type="password", key="password")
        if st.form_submit_button("Sign in", type="primary"):
            try:
                sign_in(accounts().sign_in(name, password))
            except SignInFailed as error:
                st.error(str(error))
    if not accounts().list():
        st.info("There is no account yet. Create one for each role with `python -m case_assistant.auth demo`, or with Docker: "
                "`docker compose exec app python -m case_assistant.auth demo`")
    st.caption("All customers and payments are simulated.")
    st.stop()


def change_password() -> None:
    with st.form("password_form", width=420, clear_on_submit=True):
        old = st.text_input("Current password", type="password", key="old_password")
        new = st.text_input("New password", type="password", key="new_password", help="At least 12 characters")
        again = st.text_input("New password again", type="password", key="again_password")
        if st.form_submit_button("Change the password"):
            try:
                if new != again:
                    raise NotAllowed("The two new passwords are different")
                sign_in(accounts().change_password(person, old, new))
            except (NotAllowed, SignInFailed) as error:
                st.error(str(error))


with st.sidebar:
    st.markdown(f"**{person.name}**  \n{person.role.capitalize()}")
    if st.button("Sign out", icon=":material/logout:"):
        st.session_state.clear()
        st.rerun()
    if not person.must_change:
        with st.expander("Change my password"):
            change_password()
    st.caption(f"Language model: {MODELS[PROVIDER]}")
    st.caption("All customers and payments are simulated.")

if person.must_change:
    st.title("Choose your own password")
    st.write("An administrator set the current one.")
    change_password()
    st.stop()

pages = []
if person.role in MAY["read"]:
    pages += [
        st.Page("app_pages/queue.py", title="Case queue", icon=":material/inbox:", default=True,
                help="Customers in the two highest priority tiers. Filter by tier and status, then open a case."),
        st.Page("app_pages/case.py", title="Case", icon=":material/folder_open:",
                help="One case: the evidence, the drafted report, questions, the customer letter and the decision."),
    ]
if person.role in MAY["accounts"]:
    pages.append(st.Page("app_pages/accounts.py", title="Accounts", icon=":material/group:", default=True,
                         help="Add people, change their role, reset a password or close an account."))
if person.role in MAY["audit"]:
    pages.append(st.Page("app_pages/audit.py", title="Audit log", icon=":material/history:",
                         help="Every sign-in, report, question and decision, with the cost of the language model today."))
page = st.navigation(pages, position="top")
st.title(page.title, icon=page.icon)
page.run()
