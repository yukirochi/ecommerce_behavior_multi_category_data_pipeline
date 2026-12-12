CREATE ROLE ai_reader WITH LOGIN PASSWORD 'strong_readonly_password';
GRANT CONNECT ON DATABASE department_store TO ai_reader;
GRANT USAGE ON SCHEMA marts TO ai_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA marts TO ai_reader;

-- Automatically grant SELECT on future dbt mart models
ALTER DEFAULT PRIVILEGES IN SCHEMA marts GRANT SELECT ON TABLES TO ai_reader;

-- Kill runaway queries after 15 seconds so 15GB scans cannot freeze your ThinkPad
ALTER ROLE ai_reader SET statement_timeout = '15s';



SELECT rolname FROM pg_roles WHERE rolname = 'ai_reader';


CREATE INDEX IF NOT EXISTS idx_fct_events_date ON marts.fct_events(event_date);
CREATE INDEX IF NOT EXISTS idx_fct_events_product ON marts.fct_events(product_id);
CREATE INDEX IF NOT EXISTS idx_fct_events_user ON marts.fct_events(user_id);
CREATE INDEX IF NOT EXISTS idx_fct_events_type ON marts.fct_events(event_type);

SELECT indexname FROM pg_indexes WHERE tablename = 'fct_events' AND schemaname = 'marts';



-- 1. dim_date join & time-filter indexes (fixes slow year/month filtering)
CREATE INDEX IF NOT EXISTS idx_dim_date_full_date ON marts.dim_date(full_date);
CREATE INDEX IF NOT EXISTS idx_dim_date_year_month ON marts.dim_date(year, month);

-- 2. dim_products join & brand-filter indexes
CREATE INDEX IF NOT EXISTS idx_dim_products_product_id ON marts.dim_products(product_id);
CREATE INDEX IF NOT EXISTS idx_dim_products_category_id ON marts.dim_products(category_id);
CREATE INDEX IF NOT EXISTS idx_dim_products_brand ON marts.dim_products(brand);

-- 3. dim_category join & category-filter indexes
CREATE INDEX IF NOT EXISTS idx_dim_category_category_id ON marts.dim_category(category_id);
CREATE INDEX IF NOT EXISTS idx_dim_category_cat1 ON marts.dim_category(category_1);

-- 4. dim_users join & buyer-filter indexes
CREATE INDEX IF NOT EXISTS idx_dim_users_user_id ON marts.dim_users(user_id);
CREATE INDEX IF NOT EXISTS idx_dim_users_is_buyer ON marts.dim_users(is_buyer);


SELECT 
    d.year,
    d.month_name,
    c.category_1,
    p.brand,
    COUNT(DISTINCT f.user_id) AS unique_buyers,
    COUNT(f.event_key) AS total_orders,
    ROUND(SUM(f.price_usd), 2) AS total_revenue_usd
FROM marts.fct_events f
JOIN marts.dim_date d 
    ON f.event_date = d.full_date
JOIN marts.dim_products p 
    ON f.product_id = p.product_id
JOIN marts.dim_category c 
    ON p.category_id = c.category_id
WHERE f.event_type = 'purchase'
  AND p.brand IS NOT NULL
GROUP BY d.year, d.month, d.month_name, c.category_1, p.brand
ORDER BY d.year, d.month, total_revenue_usd DESC
LIMIT 20;


-- Give analytical queries 60 seconds instead of 15
ALTER ROLE ai_reader SET statement_timeout = '60s';

-- Refresh planner statistics so Postgres chooses fast hash/index joins
ANALYZE marts.fct_events;
ANALYZE marts.dim_date;
ANALYZE marts.dim_products;
ANALYZE marts.dim_category;
ANALYZE marts.dim_users;