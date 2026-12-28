# Policies behind the retail example

Who decides what. The code does not repeat this.

- **Freight.** Every channel (checkout, quotation, invoice) follows the retail freight contract:
  one fee below an inclusive threshold, none at or above it.
- **Retention.** Billing retention is set by the finance team. Trial duration is set by the growth
  team. The two have changed independently before.
- **Reminders.** Subscription and trial reminders are specified separately by their product owners.
- **Transport.** The export transport allows three attempts, on timeout only.
- **Reports.** The daily and the weekly report are sent to the same accounting system, which parses
  the summary line. Its layout is fixed by that system.
- **Routes.** The deployment scanner finds routes by reading literals in the source.
