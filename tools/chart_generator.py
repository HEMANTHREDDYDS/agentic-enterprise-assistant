from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import pandas as pd


REPORT_DIRECTORY = Path("reports/charts")

REPORT_DIRECTORY.mkdir(
    parents=True,
    exist_ok=True
)


def generate_churn_chart(analysis):

    df = pd.DataFrame(
        analysis["contract_breakdown"]
    )

    fig, ax = plt.subplots(figsize=(9, 5))

    bars = ax.bar(
        df["contract"],
        df["churn_rate"]
    )

    ax.bar_label(
        bars,
        fmt="%.2f%%",
        padding=4
    )

    ax.set_title("Customer Churn by Contract")

    ax.set_ylabel("Churn Rate (%)")

    ax.set_ylim(
        0,
        max(df["churn_rate"]) * 1.2
    )

    fig.tight_layout()

    path = REPORT_DIRECTORY / "churn_analysis.png"

    fig.savefig(path, dpi=150)

    plt.close(fig)

    return str(path)


def generate_revenue_chart(analysis):

    df = pd.DataFrame(
        analysis["monthly_breakdown"]
    )

    fig, ax = plt.subplots(figsize=(12, 5))

    ax.plot(
        df["revenue_month"],
        df["total_revenue"],
        marker="o"
    )

    ax.set_title("Monthly Revenue Trend")

    ax.set_ylabel("Revenue")

    ax.tick_params(
        axis="x",
        labelrotation=60
    )

    fig.tight_layout()

    path = REPORT_DIRECTORY / "revenue_analysis.png"

    fig.savefig(path, dpi=150)

    plt.close(fig)

    return str(path)


def generate_support_chart(analysis):

    df = pd.DataFrame(
        analysis["category_breakdown"]
    )

    fig, ax = plt.subplots(figsize=(10, 6))

    ax.barh(
        df["category"],
        df["total_tickets"]
    )

    ax.set_title("Support Tickets by Category")

    ax.set_xlabel("Total Tickets")

    fig.tight_layout()

    path = REPORT_DIRECTORY / "support_analysis.png"

    fig.savefig(path, dpi=150)

    plt.close(fig)

    return str(path)


def generate_chart(analysis, suffix=None):

    handlers = {

        "churn": generate_churn_chart,

        "revenue": generate_revenue_chart,

        "support": generate_support_chart

    }

    analysis_type = analysis["analysis_type"]

    if analysis_type not in handlers:
        raise ValueError("Unsupported chart type")

    path = Path(handlers[analysis_type](analysis))

    if suffix:

        if not all(c.isalnum() or c in "-_" for c in suffix):
            raise ValueError("Invalid chart suffix")

        unique = path.with_name(
            f"{path.stem}_{suffix}{path.suffix}"
        )

        path.replace(unique)

        path = unique

    return str(path)


if __name__ == "__main__":

    from agents.analytics_agent import AnalyticsAgent

    agent = AnalyticsAgent()

    for analysis_type in [
        "churn", "revenue", "support"
    ]:

        analysis = agent.run(analysis_type)

        path = generate_chart(analysis)

        print("Chart saved:", path)