import json
import re
import pandas as pd
import plotly.express as px
import streamlit as st
from openai import OpenAI
from sqlalchemy import create_engine, text

# ================= CONFIGURATION =================
LM_STUDIO_URL = "http://192.168.0.11:1234/v1"  # <-- Update if your PC IP changes
DB_URI = "postgresql+psycopg2://ai_reader:strong_readonly_password@localhost:5433/department_store"
# =================================================

st.set_page_config(page_title="Department Store AI Warehouse", layout="wide")
st.title("Department Store — AI Analytics Dashboard")

@st.cache_resource
def get_db_engine():
    return create_engine(DB_URI, pool_pre_ping=True)

@st.cache_resource
def get_llm_client():
    return OpenAI(base_url=LM_STUDIO_URL, api_key="lm-studio")

engine = get_db_engine()
llm_client = get_llm_client()

STAR_SCHEMA_DDL = """
CREATE TABLE marts.fct_events (
    event_key TEXT PRIMARY KEY,
    user_id BIGINT REFERENCES marts.dim_users(user_id),
    product_id BIGINT REFERENCES marts.dim_products(product_id),
    event_timestamp TIMESTAMP WITHOUT TIME ZONE,
    event_type VARCHAR, -- values: 'view', 'cart', 'purchase'
    price_usd NUMERIC,
    user_session VARCHAR,
    event_date DATE REFERENCES marts.dim_date(full_date)
);

CREATE TABLE marts.dim_category (
    category_id BIGINT PRIMARY KEY,
    max TEXT,
    category_1 TEXT,
    category_2 TEXT,
    category_3 TEXT
);

CREATE TABLE marts.dim_date (
    date_key TEXT PRIMARY KEY,
    full_date DATE,
    year INT,
    quarter INT,
    month INT,
    month_name TEXT,
    day INT,
    day_of_week INT,
    day_name TEXT,
    week_of_year INT,
    is_weekend BOOLEAN
);

CREATE TABLE marts.dim_products (
    product_id BIGINT PRIMARY KEY,
    brand VARCHAR,
    category_id BIGINT REFERENCES marts.dim_category(category_id),
    current_price NUMERIC,
    initial_price NUMERIC,
    first_seen_at TIMESTAMP WITHOUT TIME ZONE,
    last_seen_at TIMESTAMP WITHOUT TIME ZONE
);

CREATE TABLE marts.dim_users (
    user_id BIGINT PRIMARY KEY,
    first_seen_at TIMESTAMP WITHOUT TIME ZONE,
    last_seen_at TIMESTAMP WITHOUT TIME ZONE,
    first_purchase_at TIMESTAMP WITHOUT TIME ZONE,
    is_buyer BOOLEAN
);
"""

def parse_llm_output(raw: str) -> dict:
    if not raw or not raw.strip():
        raise ValueError("LLM returned an empty response. Check LM Studio max_tokens or Reasoning Effort.")

    # Strip <think>...</think> reasoning block if present
    if "</think>" in raw:
        raw = raw.split("</think>")[-1].strip()
    elif "<think>" in raw:
        raise ValueError("LLM ran out of tokens while thinking. Set Reasoning Effort to Low in LM Studio.")

    # Strip markdown code fences
    cleaned = re.sub(r"^```(?:json|sql)?\s*|\s*```$", "", raw.strip(), flags=re.IGNORECASE).strip()

    # Case 1: Model returned valid JSON { ... }
    match = re.search(r"\{.*\}", cleaned, re.DOTALL)
    if match:
        try:
            data = json.loads(match.group(0))
            if "sql" in data:
                return data
        except json.JSONDecodeError:
            pass

    # Case 2: Model ignored JSON instructions and returned raw SQL directly
    sql_match = re.search(r"((?:WITH|SELECT)\b.*)", cleaned, re.IGNORECASE | re.DOTALL)
    if sql_match:
        return {
            "sql": sql_match.group(1).strip(),
            "chart_type": "auto",
            "x_col": None,
            "y_col": None,
            "color_col": None
        }

    raise ValueError(f"Could not extract JSON or SQL from output:\n{raw}")

def validate_sql(sql: str) -> str:
    cleaned = sql.strip().rstrip(";")
    upper = cleaned.upper()
    if not (upper.startswith("SELECT") or upper.startswith("WITH")):
        raise ValueError("Blocked: Only SELECT or WITH queries are permitted.")
    forbidden = ("INSERT ", "UPDATE ", "DELETE ", "DROP ", "ALTER ", "TRUNCATE ", "GRANT ", "CREATE ")
    if any(kw in upper for kw in forbidden):
        raise ValueError("Blocked: Query contains restricted write/DDL keywords.")
    if "LIMIT " not in upper and "GROUP BY" not in upper:
        cleaned += " LIMIT 500"
    return cleaned

def render_auto_chart(df: pd.DataFrame, plan: dict):
    chart = plan.get("chart_type", "auto")
    x = plan.get("x_col")
    y = plan.get("y_col")
    color = plan.get("color_col")

    # Fallback auto-detection if LLM returned raw SQL instead of JSON chart specs
    if chart == "auto" or x not in df.columns or y not in df.columns:
        num_cols = df.select_dtypes(include=["number"]).columns.tolist()
        non_num_cols = [c for c in df.columns if c not in num_cols]
        if len(df) > 1 and num_cols:
            y = num_cols[0]
            x = non_num_cols[0] if non_num_cols else df.columns[0]
            time_hints = ("year", "month", "date", "day", "week", "quarter")
            chart = "line" if any(h in x.lower() for h in time_hints) else "bar"
        else:
            chart = "table"

    if chart == "bar" and x and y:
        st.plotly_chart(px.bar(df, x=x, y=y, color=color if color in df.columns else None, barmode="group"), use_container_width=True)
    elif chart == "line" and x and y:
        st.plotly_chart(px.line(df, x=x, y=y, color=color if color in df.columns else None, markers=True), use_container_width=True)
    elif chart == "pie" and x and y:
        st.plotly_chart(px.pie(df, names=x, values=y), use_container_width=True)

user_prompt = st.text_input(
    "Ask a question about your store data:",
    placeholder="e.g., Top 5 main categories (category_1) by total purchase revenue"
)

if user_prompt:
    with st.spinner("Generating SQL via qwen3.5-9b-coder@q6_k & querying Postgres..."):
        try:
            models = llm_client.models.list()
            model_id = models.data[0].id

            system_prompt = f"""You are an expert PostgreSQL star-schema data analyst. Translate the user's request into a read-only PostgreSQL SELECT query using ONLY the `marts` schema below, and choose the best visualization.

### SCHEMA DDL
{STAR_SCHEMA_DDL}

### STRICT COLUMN OWNERSHIP (DO NOT MIX UP TABLES)
- `marts.fct_events` ONLY has: `event_key`, `user_id`, `product_id`, `event_timestamp`, `event_type` ('view', 'cart', 'purchase'), `price_usd`, `user_session`, `event_date`.
- `year`, `quarter`, `month`, `month_name`, `day_name`, `week_of_year`, `is_weekend` are ONLY in `marts.dim_date`.
- `brand`, `current_price`, `initial_price`, `category_id` are ONLY in `marts.dim_products`. (`dim_products` does NOT have `category_1`!)
- `category_1`, `category_2`, `category_3` are ONLY in `marts.dim_category`.
- `is_buyer`, `first_seen_at`, `last_seen_at`, `first_purchase_at` are ONLY in `marts.dim_users`.


### REQUIRED JOIN PATHS
- Date/year/month/weekend columns: `JOIN marts.dim_date d ON f.event_date = d.full_date`
- Brand columns: `JOIN marts.dim_products p ON f.product_id = p.product_id`
- Category columns (`category_1`, `category_2`, `category_3`): `JOIN marts.dim_products p ON f.product_id = p.product_id JOIN marts.dim_category c ON p.category_id = c.category_id`
- User/buyer columns: `JOIN marts.dim_users u ON f.user_id = u.user_id`

### QUERY RULES
- Each row in `marts.fct_events` is a unique event: ALWAYS use `COUNT(*)` or `COUNT(f.event_key)` for event counts — NEVER use `COUNT(DISTINCT f.event_key)`.

### OUTPUT FORMAT
Respond ONLY with a valid JSON object (no markdown, no explanation):
{{
    "sql": "SELECT ...",
    "chart_type": "bar" | "line" | "pie" | "table",
    "x_col": "exact_output_column_name_for_x_axis",
    "y_col": "exact_output_column_name_for_y_axis",
    "color_col": null
}}"""

            response = llm_client.chat.completions.create(
                model=model_id,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt}
                ],
                temperature=0.0,
                max_tokens=2048
            )

            raw_reply = response.choices[0].message.content or ""
            with st.expander("Debug: Raw LLM Output", expanded=False):
                st.text(raw_reply)

            plan = parse_llm_output(raw_reply)
            safe_sql = validate_sql(plan["sql"])

            with st.expander("View Executed SQL", expanded=True):
                st.code(safe_sql, language="sql")

            with engine.connect() as conn:
                df = pd.read_sql(text(safe_sql), conn)

            if df.empty:
                st.warning("Query executed successfully, but returned 0 rows.")
            else:
                render_auto_chart(df, plan)
                st.dataframe(df, use_container_width=True)

        except Exception as e:
            st.error(f"Error: {e}")