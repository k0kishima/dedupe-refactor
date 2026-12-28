"""Summaries sent to accounting."""


def daily_summary(rows):
    total = 0
    refunds = 0
    largest = 0
    for row in rows:
        cents = row["cents"]
        if cents < 0:
            refunds += -cents
            continue
        total += cents
        if cents > largest:
            largest = cents
    count = len(rows)
    net = total - refunds
    return f"count={count};gross={total};refunds={refunds};net={net};largest={largest}"


def weekly_summary(rows):
    total = 0
    refunds = 0
    largest = 0
    for row in rows:
        cents = row["cents"]
        if cents < 0:
            refunds += -cents
            continue
        total += cents
        if cents > largest:
            largest = cents
    count = len(rows)
    net = total - refunds
    return f"count={count};gross={total};refunds={refunds};net={net};largest={largest}"
