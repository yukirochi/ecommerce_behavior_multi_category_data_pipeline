# E-commerce Behavior Data Pipeline

![Project overview](./image2.png)
![Project overview](./image.png)
This project builds an end-to-end data pipeline and AI-powered analytics dashboard for department store e-commerce behavior data (10–15 GB). It downloads a dataset, loads it into a PostgreSQL warehouse layer, transforms it with dbt into a star/snowflake schema, and exposes an interactive Streamlit dashboard powered by an OpenAI-compatible LLM API that translates natural-language questions into read-only SQL queries and dynamic visualizations.

## Overview

The pipeline is designed to:

- ingest raw e-commerce event data from a Kaggle dataset
- automate ingestion and transformation tasks with Apache Airflow
- stage raw data in a database-friendly structure (`raw` and `staging` schemas)
- model the data with dbt into analytics-ready star/snowflake tables (`marts` schema)
- provide a natural-language-to-SQL dashboard via Streamlit, Plotly, and any OpenAI-compatible LLM API with strict read-only database isolation

## Technology Stack

- **Data Engineering & Storage:** Python, Apache Airflow, DuckDB, PostgreSQL, dbt, KaggleHub, SQL
- **Infrastructure:** Docker / Docker Compose
- **AI & Visualization Layer:** Streamlit, Plotly, Pandas, SQLAlchemy, OpenAI Python SDK (compatible with any OpenAI-format API endpoint)

## Project Structure

- `import_data.py` - downloads the source dataset from Kaggle
- `dags/` - Airflow DAG definitions for scheduling and orchestration
- `data_pipeline_dbt/` - dbt project for transformations and `marts` models
- `raw_files/` - raw CSV files used by the ingestion layer
- `config/` - pipeline configuration files
- `logs/` - runtime logs
- `plugins/` - custom Airflow plugins
- `app.py` - Streamlit + Plotly dynamic Text-to-SQL analytics dashboard
- `docker-compose.yml` and `airflow-compose.yml` - container setup for local orchestration

## Pipeline Flow

1. A dataset is downloaded using KaggleHub.
2. The ingestion script loads the raw CSV into the `raw` database schema.
3. Airflow orchestrates the ingestion and dbt execution process.
4. dbt builds transformed models (`staging` and `marts` schemas) for analysis.
5. Users ask plain-English questions in the Streamlit dashboard; the app sends the prompt along with `marts` DDL context to an OpenAI-compatible LLM API, validates the returned read-only SQL, executes it against PostgreSQL via the `ai_reader` role, and automatically renders the resulting Plotly chart and data table.

## Data Workflow

The project follows a modern analytical pipeline pattern with decoupled AI inference:

- **Source data:** public e-commerce behavioral dataset
- **Raw & Staging layers:** CSV files and PostgreSQL `raw` / `staging` schemas
- **Transformation layer:** dbt models outputting to the `marts` schema
- **AI Analytics layer:** decoupled Text-to-SQL orchestration connecting Streamlit to an external OpenAI-compatible LLM API endpoint and PostgreSQL (`ai_reader` read-only role)

## Dataset

Source dataset:
https://www.kaggle.com/datasets/mkechinov/ecommerce-behavior-data-from-multi-category-store

## Architecture and Star/Snowflake Schema

The warehouse is organized inside the `marts` schema around a central fact table (`fct_events`) surrounded by dimension tables (`dim_date`, `dim_products`, `dim_category`, `dim_users`). Inference is decoupled behind a standard OpenAI-compatible REST API (`/v1/chat/completions`), keeping the dashboard portable across any local or hosted model provider without code changes.

```mermaid
flowchart LR
    A[Source Dataset\nKaggle] --> B[Airflow DAG]
    B --> C[Raw & Staging Layers]
    C --> D[dbt Models\nmarts schema]
    D --> E[(PostgreSQL Warehouse\ndepartment_store)]

    subgraph MartsSchema[Marts Star / Snowflake Schema]
        F[marts.fct_events\nevent_key, user_id, product_id, event_type, price_usd, event_date]
        D1[marts.dim_date\ndate_key, full_date, year, quarter, month, is_weekend]
        D2[marts.dim_products\nproduct_id, brand, category_id, current_price, initial_price]
        D3[marts.dim_category\ncategory_id, category_1, category_2, category_3]
        D4[marts.dim_users\nuser_id, first_seen_at, first_purchase_at, is_buyer]
        F --> D1
        F --> D2
        D2 --> D3
        F --> D4
    end

    E --- MartsSchema

    subgraph AIAnalytics[AI Dynamic Dashboard]
        UI[Streamlit + Plotly App] -- "1. Prompt + Marts DDL" --> LLM["OpenAI-Compatible LLM API\n(/v1/chat/completions)"]
        LLM -- "2. JSON (SQL + Chart Spec)" --> UI
        UI -- "3. Validated SELECT (ai_reader)" --> E
        E -- "4. Aggregated DataFrame" --> UI
    end