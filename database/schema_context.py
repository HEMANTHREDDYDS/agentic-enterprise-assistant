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
- churn_probability: NUMERIC
- risk_level: VARCHAR
- model_version: VARCHAR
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

Business definitions:

1. Churn rate is churned customers divided by
   total customers multiplied by 100.

2. Revenue is SUM(sales.amount).

3. Unresolved tickets have status other
   than 'Resolved'.

4. Prefer existing analytics views.

5. Sales and support records are synthetic.

6. The churn_predictions table may be empty
   until ML integration is completed.

7. Sales data uses a synthetic reference date
   of December 1, 2026.
"""


ALLOWED_TABLES = {

    "customers",
    "sales",
    "support_tickets",
    "churn_predictions",
    "v_churn_summary",
    "v_monthly_revenue",
    "v_support_summary",
    "v_customer_360"

}