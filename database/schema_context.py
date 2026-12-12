SCHEMA_CONTEXT = """
PostgreSQL database schema: enterprise

Approved tables:

enterprise.customers
- customer_id: VARCHAR, primary key
- gender: VARCHAR
- senior_citizen: BOOLEAN
- partner: BOOLEAN
- dependents: BOOLEAN
- tenure: INTEGER, months
- phone_service: VARCHAR
- internet_service: VARCHAR
- contract: VARCHAR
- payment_method: VARCHAR
- monthly_charges: NUMERIC
- total_charges: NUMERIC
- churn: BOOLEAN

enterprise.sales
- sale_id: BIGINT
- customer_id: VARCHAR
- sale_date: DATE
- product: VARCHAR
- quantity: INTEGER
- amount: NUMERIC

enterprise.support_tickets
- ticket_id: BIGINT
- customer_id: VARCHAR
- created_at: TIMESTAMP
- category: VARCHAR
- priority: VARCHAR
- status: VARCHAR
- resolution_hours: NUMERIC
- description: TEXT

enterprise.churn_predictions
- prediction_id: BIGINT
- customer_id: VARCHAR
- churn_probability: NUMERIC, 0 to 1
- risk_level: VARCHAR, one of 'High', 'Medium', 'Low'
- model_version: VARCHAR, for example 'churn_classifier:v1'
- prediction_date: TIMESTAMP

Approved views:

enterprise.v_churn_summary
- contract
- total_customers
- churned_customers
- churn_rate
- avg_monthly_charges

enterprise.v_monthly_revenue
- revenue_month
- total_transactions
- units_sold
- total_revenue

enterprise.v_support_summary
- category
- total_tickets
- resolved_tickets
- unresolved_tickets
- avg_resolution_hours

enterprise.v_customer_360
- customer_id
- tenure
- contract
- monthly_charges
- churn
- total_purchases
- total_revenue
- total_tickets
- unresolved_tickets

enterprise.v_churn_risk_summary
- model_version
- contract
- risk_level
- active_customers
- avg_churn_probability_pct
- monthly_charges_at_risk

Business definitions:

1. Churn rate is churned customers divided by
   total customers multiplied by 100.

2. Revenue is SUM(sales.amount).

3. Unresolved tickets have status other
   than 'Resolved'.

4. Prefer existing analytics views for per-group
   figures. The summary views have one row per group
   (v_churn_summary: one row per contract), so for an
   overall total or overall rate either aggregate the
   base table or SUM the view's counts, never return a
   view column on its own. Example, overall churn rate:
   SELECT ROUND(100.0 * COUNT(*) FILTER (WHERE churn)
          / COUNT(*), 2) FROM enterprise.customers

5. Sales and support records are synthetic.

6. churn_predictions holds model-estimated churn
   probabilities for active (not yet churned)
   customers, all from one model version. They are
   predictions, not observed churn. Always report
   the model_version used.

   churn_predictions has no contract column. For
   risk counts by contract or risk level, query
   v_churn_risk_summary. Its rows are already
   grouped, so count customers with
   SUM(active_customers), never COUNT(*). Example:

   SELECT model_version, contract,
          SUM(active_customers) AS high_risk_customers
   FROM enterprise.v_churn_risk_summary
   WHERE risk_level = 'High'
   GROUP BY model_version, contract

   To "identify" or "find" high-risk customers,
   return these counts, not individual customers.
   Select customer_id rows only when the request
   explicitly asks for a list of specific
   customers, and then use LIMIT 20.

7. Sales data uses a synthetic reference date
   of December 1, 2026.

8. Column aliases must be single words (use
   underscores), for example AS churned_customers.
"""


ALLOWED_TABLES = {

    "customers",
    "sales",
    "support_tickets",
    "churn_predictions",
    "v_churn_summary",
    "v_monthly_revenue",
    "v_support_summary",
    "v_customer_360",
    "v_churn_risk_summary"

}