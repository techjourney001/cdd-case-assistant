import pandas as pd
import streamlit as st

from case_assistant.auth import NotAllowed, Role, new_password
from case_assistant.ui import accounts, allowed

person, manage = allowed("accounts"), accounts()
if message := st.session_state.pop("message", None):
    st.success(message)
if secret := st.session_state.pop("secret", None):
    st.warning("Give this password to the person. It is shown once, and must be replaced at the first sign-in.")
    st.code(secret, language=None)


def attempt(action, message: str) -> None:
    try:
        st.session_state.secret = action()
    except NotAllowed as error:
        st.error(str(error))
    else:
        st.session_state.message = message
        st.rerun()


def add() -> str:
    password = new_password()
    manage.add(name, role, password, person, must_change=True)
    return password


people = manage.list()
st.dataframe(pd.DataFrame([{"Name": a["name"], "Role": a["role"].capitalize(), "Status": "Open" if a["active"] else "Closed",
                            "Password": "Must be replaced" if a["must_change"] else "Own"} for a in people]),
             hide_index=True, alt="All accounts")

left, right = st.columns(2)
with left, st.form("add", clear_on_submit=True):
    st.subheader("Add a person")
    name = st.text_input("Name", key="new_name", max_chars=80)
    role = st.selectbox("Role", list(Role), format_func=str.capitalize, key="new_role")
    if st.form_submit_button("Add", icon=":material/person_add:"):
        attempt(add, "The account is ready.")

others = [a for a in people if a["name"] != person.name]
with right:
    if others:
        st.subheader("Change an account")
        chosen = st.selectbox("Person", others, format_func=lambda a: a["name"], key="chosen")
        role = st.selectbox("New role", list(Role), index=list(Role).index(chosen["role"]), format_func=str.capitalize,
                            key=f"role_{chosen['name']}")
        with st.container(horizontal=True):
            if st.button("Save the role", disabled=role == chosen["role"]):
                attempt(lambda: manage.set_role(chosen["name"], role, person), "The role was changed.")
            if st.button("Reset the password"):
                attempt(lambda: manage.reset_password(chosen["name"], person), "The password was reset.")
            if chosen["active"]:
                if st.button("Close the account"):
                    attempt(lambda: manage.set_active(chosen["name"], False, person), "The account was closed.")
            elif st.button("Open the account again"):
                attempt(lambda: manage.set_active(chosen["name"], True, person), "The account is open.")
