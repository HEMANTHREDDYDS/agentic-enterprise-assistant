-- ==========================================
-- CUSTOMER CHURN SUMMARY
-- ==========================================

CREATE OR REPLACE VIEW enterprise.v_churn_summary AS

SELECT

    contract,

    COUNT(*) AS total_customers,

    COUNT(*) FILTER (
        WHERE churn = TRUE
    ) AS churned_customers,

    ROUND(
        100.0 * COUNT(*) FILTER (
            WHERE churn = TRUE
        ) / NULLIF(COUNT(*), 0),
        2
    ) AS churn_rate,

    ROUND(
        AVG(monthly_charges),
        2
    ) AS avg_monthly_charges

FROM enterprise.customers

GROUP BY contract;


-- ==========================================
-- MONTHLY REVENUE
-- ==========================================

CREATE OR REPLACE VIEW enterprise.v_monthly_revenue AS

SELECT

    DATE_TRUNC(
        'month',
        sale_date
    )::DATE AS revenue_month,

    COUNT(*) AS total_transactions,

    SUM(quantity) AS units_sold,

    SUM(amount) AS total_revenue

FROM enterprise.sales

GROUP BY 1;


-- ==========================================
-- SUPPORT TICKET SUMMARY
-- ==========================================

CREATE OR REPLACE VIEW enterprise.v_support_summary AS

SELECT

    category,

    COUNT(*) AS total_tickets,

    COUNT(*) FILTER (
        WHERE status = 'Resolved'
    ) AS resolved_tickets,

    COUNT(*) FILTER (
        WHERE status != 'Resolved'
    ) AS unresolved_tickets,

    ROUND(
        AVG(resolution_hours),
        2
    ) AS avg_resolution_hours

FROM enterprise.support_tickets

GROUP BY category;


-- ==========================================
-- CUSTOMER 360 VIEW
-- ==========================================

CREATE OR REPLACE VIEW enterprise.v_customer_360 AS

WITH sales_summary AS (

    SELECT

        customer_id,

        COUNT(*) AS total_purchases,

        SUM(amount) AS total_revenue

    FROM enterprise.sales

    GROUP BY customer_id

),

ticket_summary AS (

    SELECT

        customer_id,

        COUNT(*) AS total_tickets,

        COUNT(*) FILTER (
            WHERE status != 'Resolved'
        ) AS unresolved_tickets

    FROM enterprise.support_tickets

    GROUP BY customer_id

)

SELECT

    c.customer_id,

    c.tenure,

    c.contract,

    c.monthly_charges,

    c.churn,

    COALESCE(
        s.total_purchases, 0
    ) AS total_purchases,

    COALESCE(
        s.total_revenue, 0
    ) AS total_revenue,

    COALESCE(
        t.total_tickets, 0
    ) AS total_tickets,

    COALESCE(
        t.unresolved_tickets, 0
    ) AS unresolved_tickets

FROM enterprise.customers c

LEFT JOIN sales_summary s
    ON c.customer_id = s.customer_id

LEFT JOIN ticket_summary t
    ON c.customer_id = t.customer_id;

-- ==========================================
-- CHURN RISK SUMMARY (Phase 8 model scores)
-- ==========================================

CREATE OR REPLACE VIEW enterprise.v_churn_risk_summary AS

SELECT

    p.model_version,

    c.contract,

    p.risk_level,

    COUNT(*) AS active_customers,

    ROUND(
        100.0 * AVG(p.churn_probability),
        2
    ) AS avg_churn_probability_pct,

    ROUND(
        SUM(c.monthly_charges),
        2
    ) AS monthly_charges_at_risk

FROM enterprise.churn_predictions AS p

JOIN enterprise.customers AS c
    ON c.customer_id = p.customer_id

GROUP BY p.model_version, c.contract, p.risk_level;
