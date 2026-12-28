"""Order amounts and fees are integer cents."""


def checkout(amount):
    fee = 0 if amount >= 10000 else 600
    return amount + fee


def quotation(amount):
    if amount < 10000:
        return {"freight": 600}
    return {"freight": 0}


def invoice(amount):
    return (amount, 600 if amount < 10000 else 0)


def billing_expiry(day):
    return day + 30


def trial_expiry(day):
    return day + 30


def subscription_reminder(remaining):
    return remaining <= 3


def trial_reminder(remaining):
    return remaining < 3


def parcel_units_web(weight):
    return round(weight)


def parcel_units_mobile(weight):
    return int(weight + 0.5)


def invoice_route(register):
    return register("/invoices")


def invoice_link():
    return "/invoices"
