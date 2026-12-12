from sqlalchemy import text

from database.connection import engine


checks = {

    "Customers available": """
        SELECT COUNT(*) > 0
        FROM enterprise.customers
    """,

    "No duplicate customers": """
        SELECT COUNT(*) = COUNT(DISTINCT customer_id)
        FROM enterprise.customers
    """,

    "No invalid tenure": """
        SELECT COUNT(*) = 0
        FROM enterprise.customers
        WHERE tenure < 0 OR tenure IS NULL
    """,

    "No negative monthly charges": """
        SELECT COUNT(*) = 0
        FROM enterprise.customers
        WHERE monthly_charges < 0
    """,

    "Sales records available": """
        SELECT COUNT(*) = 50000
        FROM enterprise.sales
    """,

    "Support tickets available": """
        SELECT COUNT(*) = 15000
        FROM enterprise.support_tickets
    """,

    "No orphan sales records": """
        SELECT COUNT(*) = 0
        FROM enterprise.sales s

        LEFT JOIN enterprise.customers c
            ON s.customer_id = c.customer_id

        WHERE c.customer_id IS NULL
    """,

    "No orphan support tickets": """
        SELECT COUNT(*) = 0
        FROM enterprise.support_tickets t

        LEFT JOIN enterprise.customers c
            ON t.customer_id = c.customer_id

        WHERE c.customer_id IS NULL
    """,

    "Customer 360 record count correct": """
        SELECT

            (SELECT COUNT(*)
             FROM enterprise.v_customer_360)

            =

            (SELECT COUNT(*)
             FROM enterprise.customers)
    """

}


def validate():

    passed = 0

    with engine.connect() as connection:

        for name, query in checks.items():

            result = connection.execute(
                text(query)
            ).scalar()

            if result:

                print(f"PASS: {name}")

                passed += 1

            else:

                print(f"FAIL: {name}")

    print(
        f"\nPassed {passed}/{len(checks)} checks"
    )

    if passed != len(checks):

        raise RuntimeError(
            "Data quality validation failed"
        )


if __name__ == "__main__":

    validate()