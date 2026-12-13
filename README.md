# Quote check for home jobs

Streamlit app. The customer describes a job and optionally enters an app price and another quote. The agent picks one tool (safety, clarify, scope, compare or no_service). The price comparison verdict is computed in code, not by the model.

Secrets (set in the host, never in the repo): OPENAI_API_KEY
Optional: OPENAI_MODEL (default gpt-4o-mini), MAX_USES_PER_SESSION (default 25)

Run locally: pip install -r requirements.txt && streamlit run app.py
Without a key it runs in demo mode with simple rules.
