"""The transport contract allows three attempts on timeout only."""

from typing import TypedDict


class PreviewInvoice(TypedDict):
    number: str
    cents: int


class ExportInvoice(TypedDict):
    number: str
    cents: int


def send_preview(send, row: PreviewInvoice):
    for attempt in range(3):
        try:
            return send("preview", row)
        except TimeoutError:
            if attempt == 2:
                raise


def send_final(send, row: ExportInvoice):
    remaining = 3
    while remaining:
        try:
            return send("final", row)
        except TimeoutError:
            remaining -= 1
            if not remaining:
                raise
