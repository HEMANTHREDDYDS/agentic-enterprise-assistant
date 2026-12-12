import pandas as pd

from sqlalchemy import MetaData, Table
from sqlalchemy.dialects.postgresql import insert

from database.connection import engine


FILE_PATH = "data/raw/customer_churn.csv"


def extract_data():

    df = pd.read_csv(FILE_PATH)

    print("Extracted records:", len(df))

    return df


def transform_data(df):

    column_mapping = {

        "customerID": "customer_id",
        "gender": "gender",
        "SeniorCitizen": "senior_citizen",
        "Partner": "partner",
        "Dependents": "dependents",
        "tenure": "tenure",
        "PhoneService": "phone_service",
        "InternetService": "internet_service",
        "Contract": "contract",
        "PaymentMethod": "payment_method",
        "MonthlyCharges": "monthly_charges",
        "TotalCharges": "total_charges",
        "Churn": "churn"

    }

    df = df.rename(columns=column_mapping)

    df = df[list(column_mapping.values())].copy()

    # Clean customer IDs

    df["customer_id"] = (
        df["customer_id"].astype("string").str.strip()
    )

    df = df.dropna(subset=["customer_id"])

    df = df[df["customer_id"] != ""]

    # Remove duplicate customers

    df = df.drop_duplicates(
        subset=["customer_id"]
    )

    # Convert numeric columns

    numeric_columns = [
        "tenure",
        "monthly_charges",
        "total_charges"
    ]

    for column in numeric_columns:

        df[column] = pd.to_numeric(
            df[column],
            errors="coerce"
        )

    # Convert Yes/No into Boolean

    boolean_columns = [
        "partner",
        "dependents",
        "churn"
    ]

    for column in boolean_columns:

        df[column] = df[column].map({
            "Yes": True,
            "No": False
        })

    df["senior_citizen"] = (
        df["senior_citizen"].map({
            1: True,
            0: False
        })
    )

    # Customers with zero tenure may have
    # missing total charges

    mask = (
        df["total_charges"].isna()
        & (df["tenure"] == 0)
    )

    df.loc[mask, "total_charges"] = 0

    # Validate mandatory fields

    required_columns = [
        "customer_id",
        "tenure",
        "monthly_charges",
        "churn"
    ]

    if df[required_columns].isna().any().any():

        raise ValueError(
            "Missing values in required columns"
        )

    if (df["tenure"] < 0).any():

        raise ValueError("Invalid tenure values")

    if (df["monthly_charges"] < 0).any():

        raise ValueError("Invalid monthly charges")

    print("Transformed records:", len(df))

    return df


def load_data(df):

    metadata = MetaData()

    customers = Table(
        "customers",
        metadata,
        schema="enterprise",
        autoload_with=engine
    )

    # Convert Pandas missing values into None

    records = (
        df.astype(object)
        .where(pd.notna(df), None)
        .to_dict(orient="records")
    )

    with engine.begin() as connection:

        for start in range(0, len(records), 500):

            batch = records[start:start + 500]

            statement = insert(customers).values(batch)

            update_columns = {

                column.name:
                    statement.excluded[column.name]

                for column in customers.columns

                if column.name != "customer_id"

            }

            statement = (
                statement.on_conflict_do_update(
                    index_elements=["customer_id"],
                    set_=update_columns
                )
            )

            connection.execute(statement)

    print("Customer data loaded successfully")


def main():

    df = extract_data()

    df = transform_data(df)

    load_data(df)


if __name__ == "__main__":

    main()