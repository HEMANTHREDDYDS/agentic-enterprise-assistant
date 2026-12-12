"""Streamlit interface for the enterprise assistant.

    streamlit run frontend/app.py

Talks only to the API (API_BASE_URL). The login token is
kept in this browser session's server-side state and is
never put in the URL or a cookie by this app.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import streamlit as st  # noqa: E402

from frontend.api_client import ApiClient, ApiError  # noqa: E402


st.set_page_config(page_title="Enterprise Assistant", layout="wide")

api = ApiClient()


# ---------------------------------------------------------------
# helpers
# ---------------------------------------------------------------

def session():
    return st.session_state.get("session")


def call(fn, *args, **kwargs):
    """Run an API call; show errors; log out on 401."""

    try:
        return fn(session().token, *args, **kwargs)
    except ApiError as error:
        if error.status == 401:
            st.session_state.clear()
            st.warning("Your session has ended. Please log in again.")
            st.rerun()
        st.error(f"{error.message} ({error.code})")
        return None


def render_report(pending: dict):

    report = pending.get("report") or {}

    st.markdown(f"#### {report.get('title', 'Draft report')}")
    st.markdown(report.get("executive_summary", ""))

    for heading, key in (
        ("Key findings", "key_findings"),
        ("Recommendations", "recommendations"),
        ("Limitations", "limitations"),
    ):
        items = report.get(key) or []
        if items:
            st.markdown(f"**{heading}**")
            st.markdown("\n".join(f"- {item}" for item in items))

    st.caption(
        f"Evidence: {', '.join(pending.get('evidence_ids') or []) or 'none'}"
        f" · Request {pending['request_id']}"
        f" · Digest {pending['digest'][:16]}…"
    )


def decision_form(thread_id: str, pending: dict, key: str):

    if not pending.get("can_decide", True):
        st.info("Waiting for an approver to review this report.")
        return

    reason = st.text_input("Reason (optional)", key=f"reason-{key}",
                           max_chars=1000)

    approve, reject = st.columns(2)

    choice = None

    if approve.button("Approve and export", key=f"approve-{key}",
                      type="primary"):
        choice = "approved"

    if reject.button("Reject", key=f"reject-{key}"):
        choice = "rejected"

    if choice:
        with st.spinner("Recording decision…"):
            result = call(api.decide, thread_id, pending, choice, reason)
        if result:
            st.success(f"Report {choice}. Status: {result['status']}")
            st.rerun()


# ---------------------------------------------------------------
# login
# ---------------------------------------------------------------

if not session():

    st.title("Enterprise Assistant")

    with st.form("login"):
        user_id = st.text_input("User id")
        password = st.text_input("Password", type="password")
        submitted = st.form_submit_button("Log in")

    if submitted:
        try:
            st.session_state["session"] = api.login(user_id, password)
            st.rerun()
        except ApiError as error:
            st.error(error.message)

    st.stop()


# ---------------------------------------------------------------
# sidebar: user, threads, memories
# ---------------------------------------------------------------

me = session()

with st.sidebar:

    st.markdown(f"**{me.user_id}** · {me.role}")

    if st.button("Log out"):
        st.session_state.clear()
        st.rerun()

    st.divider()

    if st.button("New conversation", use_container_width=True):
        thread_id = call(api.create_thread, "")
        if thread_id:
            st.session_state["thread_id"] = thread_id
            st.rerun()

    threads = call(api.threads) or []

    if threads:
        labels = {
            t["thread_id"]: (
                (t.get("title") or "Conversation")
                + f" · {t['updated_at'][:16].replace('T', ' ')}"
            )
            for t in threads
        }
        ids = list(labels)
        current = st.session_state.get("thread_id")
        st.session_state["thread_id"] = st.radio(
            "Conversations",
            ids,
            index=ids.index(current) if current in ids else 0,
            format_func=labels.get,
        )

    st.divider()

    with st.expander("Saved memories"):

        for item in call(api.memories) or []:
            cols = st.columns([5, 1])
            cols[0].caption(f"{item['kind']}: {item['content']}")
            if cols[1].button("✕", key=f"forget-{item['memory_id']}"):
                call(api.delete_memory, item["memory_id"])
                st.rerun()

        with st.form("memory", clear_on_submit=True):
            kind = st.selectbox("Type", ["preference", "project_context"])
            content = st.text_area("Remember", max_chars=2000)
            if st.form_submit_button("Save") and content.strip():
                call(api.save_memory, kind, content.strip())
                st.rerun()


# ---------------------------------------------------------------
# main area
# ---------------------------------------------------------------

queue = call(api.approvals) or []

chat_tab, approvals_tab, reports_tab = st.tabs([
    "Conversation",
    f"Approvals ({len(queue)})",
    "Reports",
])

thread_id = st.session_state.get("thread_id")

with chat_tab:

    if not thread_id:
        st.info("Start a new conversation from the sidebar.")

    else:

        for message in call(api.messages, thread_id) or []:
            with st.chat_message(message["role"]):
                st.markdown(message["content"])

        pending = call(api.pending, thread_id)

        if pending:
            with st.container(border=True):
                st.markdown("**Draft report awaiting approval**")
                render_report(pending)
                decision_form(thread_id, pending, "chat")

        question = st.chat_input(
            "Ask about customers, churn risk, revenue, support or policy",
            max_chars=4000,
            disabled=bool(pending),
        )

        if question:
            with st.spinner("Planning, querying and drafting… "
                            "this can take a few minutes"):
                try:
                    view = api.ask(me.token, thread_id, question)
                except ApiError as error:
                    view = None
                    if error.code == "RECOVERY_NEEDED":
                        st.session_state["needs_recovery"] = thread_id
                    st.error(f"{error.message} ({error.code})")
            if view:
                st.rerun()

        if st.session_state.get("needs_recovery") == thread_id:
            if st.button("Recover the unfinished run"):
                with st.spinner("Recovering…"):
                    if call(api.recover, thread_id):
                        st.session_state.pop("needs_recovery", None)
                        st.rerun()

with approvals_tab:

    if not queue:
        st.info("No reports are waiting for your decision.")

    for item in queue:
        title = item.get("question") or item.get("title") or "Report"
        with st.expander(f"{item['owner_id']}: {title[:80]}"):
            pending = call(api.pending, item["thread_id"])
            if pending:
                render_report(pending)
                decision_form(item["thread_id"], pending, item["request_id"])

with reports_tab:

    if not thread_id:
        st.info("Select a conversation.")

    else:

        exports = call(api.exports, thread_id) or []

        if not exports:
            st.info("No approved reports in this conversation yet.")

        for item in exports:
            st.markdown(
                f"**Report {item['request_id'][:8]}** · approved by "
                f"{item['approved_by']} · {item['exported_at'][:16]}"
            )
            cols = st.columns(2)
            for col, fmt, mime in (
                (cols[0], "pdf", "application/pdf"),
                (cols[1], "md", "text/markdown"),
            ):
                data = call(api.download, thread_id, item["request_id"], fmt)
                if data:
                    col.download_button(
                        f"Download {fmt.upper()}",
                        data,
                        file_name=f"report_{item['request_id']}.{fmt}",
                        mime=mime,
                        key=f"{fmt}-{item['request_id']}",
                    )
