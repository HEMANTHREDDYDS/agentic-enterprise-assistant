import random

from datetime import datetime, timedelta

import pandas as pd

from sqlalchemy import text

from database.connection import engine


random.seed(42)

REFERENCE_DATE = datetime(2026, 12, 1)


def get_customer_ids():

    df = pd.read_sql(
        """
        SELECT customer_id
        FROM enterprise.customers
        ORDER BY customer_id
        """,
        engine
    )

    if df.empty:

        raise ValueError(
            "Load customer data first"
        )

    return df["customer_id"].tolist()


def generate_sales(customer_ids, records=50000):

    products = {

        "Broadband": 45.00,
        "Mobile Plan": 25.00,
        "Premium Internet": 75.00,
        "TV Subscription": 30.00,
        "Security Package": 15.00

    }

    sales = []

    for _ in range(records):

        product = random.choice(
            list(products.keys())
        )

        quantity = random.randint(1, 3)

        sale_date = REFERENCE_DATE - timedelta(
            days=random.randint(0, 730)
        )

        sales.append({

            "customer_id": random.choice(customer_ids),

            "sale_date": sale_date.date(),

            "product": product,

            "quantity": quantity,

            "amount": round(
                products[product] * quantity,
                2
            )

        })

    return pd.DataFrame(sales)


def generate_support_tickets(
    customer_ids,
    records=15000
):

    categories = [

        "Billing Issue",
        "Internet Outage",
        "Slow Internet",
        "Technical Support",
        "Contract Cancellation",
        "Payment Failure"

    ]

    priorities = ["Low", "Medium", "High"]

    statuses = [
        "Open",
        "In Progress",
        "Resolved"
    ]

    tickets = []

    for _ in range(records):

        category = random.choice(categories)

        status = random.choices(
            statuses,
            weights=[15, 20, 65],
            k=1
        )[0]

        created_at = REFERENCE_DATE - timedelta(
            days=random.randint(0, 365),
            hours=random.randint(0, 23)
        )

        resolution_hours = (

            round(random.uniform(1, 72), 2)

            if status == "Resolved"

            else None

        )

        tickets.append({

            "customer_id": random.choice(customer_ids),

            "created_at": created_at,

            "category": category,

            "priority": random.choice(priorities),

            "status": status,

            "resolution_hours": resolution_hours,

            "description":
                f"Customer reported: {category}"

        })

    return pd.DataFrame(tickets)


def main():

    customer_ids = get_customer_ids()

    sales = generate_sales(customer_ids)

    tickets = generate_support_tickets(
        customer_ids
    )

    with engine.begin() as connection:

        # Reset only synthetic demo tables
        # to avoid duplicates on repeated runs

        connection.execute(text(
            """
            TRUNCATE TABLE
                enterprise.sales,
                enterprise.support_tickets
            RESTART IDENTITY
            """
        ))

        sales.to_sql(
            "sales",
            connection,
            schema="enterprise",
            if_exists="append",
            index=False,
            chunksize=1000
        )

        tickets.to_sql(
            "support_tickets",
            connection,
            schema="enterprise",
            if_exists="append",
            index=False,
            chunksize=1000
        )

    print("Sales records:", len(sales))

    print("Support tickets:", len(tickets))

    print("Enterprise data generated successfully")


if __name__ == "__main__":

    main()