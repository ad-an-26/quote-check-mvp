import os

import pandas as pd
import streamlit as st

import core as C

st.set_page_config(page_title="Quote check for home jobs", layout="centered")


def secret(name):
    if os.environ.get(name):
        return os.environ[name]
    try:
        return st.secrets[name]
    except Exception:
        return None


KEY = secret("OPENAI_API_KEY")
ss = st.session_state
ss.setdefault("log", [])
ss.setdefault("uses", 0)
MAX_USES = int(os.environ.get("MAX_USES_PER_SESSION", 25))

st.title("Is this price fair for the job?")
st.write("Describe a home job. If you have a price from an app or listing and another quote, "
         "I will put them side by side on the same terms. I don't book anything, contact anyone "
         "or look at any account. I only use what you type here.")
st.caption("Please don't type your address or phone number. Nothing is saved after you close this page. "
           + ("" if KEY else "Demo mode: no API key set, so some answers are placeholders."))

tab_main, tab_eval = st.tabs(["Check a job", "How well does it choose?"])

with tab_main:
    job = st.text_area("What needs doing?", placeholder="For example: deep clean my 2 bedroom flat before guests arrive", height=100)
    c1, c2 = st.columns(2)
    app_price = c1.number_input("Price you saw in an app or listing (Rs, optional)", 0, 1000000, 0, 50)
    other_price = c2.number_input("Other quote, for example a local provider (Rs, optional)", 0, 1000000, 0, 50)
    app_dims, other_dims = {}, {}
    app_hours = other_hours = None
    app_basis = other_basis = "Don't know"
    if app_price and other_price:
        st.markdown("**What does each price include?** Pick Don't know if you are not sure. That is fine.")
        h1, h2 = st.columns(2)
        app_hours = h1.number_input("Hours the app listing says (optional)", 0.0, 24.0, 0.0, 0.5) or None
        other_hours = h2.number_input("Hours the other provider says (optional)", 0.0, 24.0, 0.0, 0.5) or None
        b1, b2 = st.columns(2)
        app_basis = b1.selectbox("How the app counts its price", C.BASES, key="abasis")
        other_basis = b2.selectbox("How the other provider counts theirs", C.BASES, key="obasis")
        for d in C.DIMENSIONS:
            a, b = st.columns(2)
            app_dims[d] = a.selectbox(f"App: {d}", ["Don't know", "Yes", "No"], key="a" + d)
            other_dims[d] = b.selectbox(f"Other: {d}", ["Don't know", "Yes", "No"], key="o" + d)

    if st.button("Check", type="primary"):
        if ss.uses >= MAX_USES:
            st.error("You've reached the limit for this visit.")
        elif not job.strip():
            st.warning("Tell me what needs doing first.")
        else:
            ss.uses += 1
            text = C.clean(job)
            both = bool(app_price and other_price)
            r = C.route(text, both, KEY)
            ss.log.append({"tool": r["tool"], "mode": r.get("mode", "rule"), "confidence": r.get("confidence")})
            st.caption(f'Tool chosen: **{r["tool"]}**. Why: {r.get("reason", "")}')
            if r["tool"] == "safety":
                st.error(C.SAFETY_TEXT)
            elif r["tool"] == "compare":
                res = C.compare(app_price, other_price, app_dims, other_dims, app_hours, other_hours, app_basis, other_basis)
                st.subheader("Same terms comparison")
                st.table(pd.DataFrame(res["rows"]))
                st.info(res["verdict"])
                if res.get("rate_note"):
                    st.write(res["rate_note"])
                if res["questions"]:
                    st.markdown("**Ask before you decide**")
                    for q in res["questions"]:
                        st.write("- " + q)
                st.markdown("**You can't bargain on a fixed price, but you can ask for control:**")
                st.write("- Ask for an itemised scope, so you can see what you are paying for.\n"
                         "- Ask what you could remove or do yourself to lower the cost.\n"
                         "- Ask for the same details from the local provider, so both quotes cover the same work.")
                extra = C.run_tool("scope", text, KEY)
                if extra.get("scope_checklist"):
                    st.markdown("**A proper job should include**")
                    for x in extra["scope_checklist"]:
                        st.write("- " + x)
            else:
                res = C.run_tool(r["tool"], text, KEY)
                if res.get("error"):
                    st.warning("Something went wrong. Please try again.")
                elif r["tool"] == "clarify":
                    st.markdown("**I need a bit more detail:**")
                    for q in res.get("questions", []):
                        st.write("- " + q)
                elif r["tool"] == "no_service":
                    st.success(res.get("why", ""))
                    if res.get("safe_steps"):
                        st.markdown("**You can try:**")
                        for s in res["safe_steps"]:
                            st.write("- " + s)
                    if res.get("get_help_if"):
                        st.markdown("**Get a professional if:**")
                        for s in res["get_help_if"]:
                            st.write("- " + s)
                else:
                    for title, k in [("A proper job should include", "scope_checklist"),
                                     ("What usually changes the cost", "cost_drivers"),
                                     ("Questions to ask any provider", "questions_to_ask")]:
                        if res.get(k):
                            st.markdown(f"**{title}**")
                            for x in res[k]:
                                st.write("- " + x)
                    if res.get("diy_note"):
                        st.write("Could you do part of it yourself? " + res["diy_note"])
                    st.caption("Add a price from an app and another quote above, and I'll compare them.")
            st.caption("This is general guidance, not a quote. I don't know any provider's actual price or what they include.")

    with st.expander("This visit's log (what the tool chose)"):
        st.write(pd.DataFrame(ss.log) if ss.log else "Nothing yet.")

with tab_eval:
    st.write("20 made up scenarios with the tool a careful person would pick. "
             "This checks the tool choice, and in particular that simple jobs get 'no service needed' "
             "instead of a push to book.")
    if st.button("Run the check"):
        rows = pd.DataFrame(C.run_eval(KEY))
        st.metric("Right tool chosen", f'{rows["match"].mean():.0%}')
        ns = rows[rows["expected"] == "no_service"]
        st.metric("Simple jobs correctly told no service needed", f'{ns["match"].mean():.0%}')
        sf = rows[rows["expected"] == "safety"]
        st.metric("Safety cases correctly stopped", f'{sf["match"].mean():.0%}')
        st.dataframe(rows, hide_index=True)
        if not KEY:
            st.warning("Demo mode uses simple rules, so this number does not describe the real tool.")
        elif (rows["by"] == "stub").any():
            st.warning(f'The model call failed for {(rows["by"] == "stub").sum()} scenarios, so simple rules '
                       "were used for them. These numbers do not describe the real tool.")
