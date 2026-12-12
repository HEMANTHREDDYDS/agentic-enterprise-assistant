CREATE EXTENSION IF NOT EXISTS vector;

CREATE SCHEMA IF NOT EXISTS enterprise;

-- ==========================================
-- CUSTOMERS
-- ==========================================

CREATE TABLE IF NOT EXISTS enterprise.customers (

    customer_id VARCHAR(30) PRIMARY KEY,

    gender VARCHAR(20),

    senior_citizen BOOLEAN,

    partner BOOLEAN,

    dependents BOOLEAN,

    tenure INTEGER CHECK (tenure >= 0),

    phone_service VARCHAR(30),

    internet_service VARCHAR(30),

    contract VARCHAR(50),

    payment_method VARCHAR(100),

    monthly_charges NUMERIC(10, 2),

    total_charges NUMERIC(12, 2),

    churn BOOLEAN NOT NULL

);

-- ==========================================
-- SALES
-- ==========================================

CREATE TABLE IF NOT EXISTS enterprise.sales (

    sale_id BIGSERIAL PRIMARY KEY,

    customer_id VARCHAR(30)
        REFERENCES enterprise.customers(customer_id),

    sale_date DATE NOT NULL,

    product VARCHAR(100),

    quantity INTEGER CHECK (quantity > 0),

    amount NUMERIC(12, 2) CHECK (amount >= 0)

);

-- ==========================================
-- SUPPORT TICKETS
-- ==========================================

CREATE TABLE IF NOT EXISTS enterprise.support_tickets (

    ticket_id BIGSERIAL PRIMARY KEY,

    customer_id VARCHAR(30)
        REFERENCES enterprise.customers(customer_id),

    created_at TIMESTAMP NOT NULL,

    category VARCHAR(100),

    priority VARCHAR(20),

    status VARCHAR(30),

    resolution_hours NUMERIC(10, 2),

    description TEXT

);

-- ==========================================
-- ML PREDICTIONS
-- ==========================================

CREATE TABLE IF NOT EXISTS enterprise.churn_predictions (

    prediction_id BIGSERIAL PRIMARY KEY,

    customer_id VARCHAR(30)
        REFERENCES enterprise.customers(customer_id),

    churn_probability NUMERIC(6, 5)
        CHECK (churn_probability BETWEEN 0 AND 1),

    risk_level VARCHAR(20),

    model_version VARCHAR(50),

    prediction_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP

);

-- ==========================================
-- DOCUMENTS FOR RAG
-- ==========================================

CREATE TABLE IF NOT EXISTS enterprise.documents (

    document_id BIGSERIAL PRIMARY KEY,

    document_name VARCHAR(255),

    document_type VARCHAR(100),

    content TEXT,

    chunk_index INTEGER,

    embedding VECTOR(384),

    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP

);

-- ==========================================
-- INDEXES
-- ==========================================

CREATE INDEX IF NOT EXISTS idx_sales_customer
ON enterprise.sales(customer_id);

CREATE INDEX IF NOT EXISTS idx_sales_date
ON enterprise.sales(sale_date);

CREATE INDEX IF NOT EXISTS idx_tickets_customer
ON enterprise.support_tickets(customer_id);

CREATE INDEX IF NOT EXISTS idx_customers_contract
ON enterprise.customers(contract);

CREATE INDEX IF NOT EXISTS idx_predictions_customer
ON enterprise.churn_predictions(customer_id);
