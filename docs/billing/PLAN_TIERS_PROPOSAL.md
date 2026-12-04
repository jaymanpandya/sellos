# SellOS plan tiers: proposal (SOS-P6-02)

Status: proposal. Jayman approves the limits and prices in SOS-P6-02A. Nothing here is final.

## How BuildOS does it

BuildOS (read only reference copy) sells **seats**: an Enterprise Base fee plus a price per user for each seat
kind (Manager, Sales and Calling, Mobile Only). Portal users are free. The platform owner enters the currency
and prices in Billing Settings, none in code, and the plan is written to each client's own Subscription record,
where limits are enforced.

## What SellOS proposes

SellOS keeps the same shape (a named plan, limits written to the company's site, prices set by the platform
owner) but with one flat price per tier, because a SellOS company has one kind of staff user. The Plan record
already has the fields (SOS-P6-01). Limits of 0 mean no limit. Clients and Channel Partners are not counted as users.

| Tier | Users | Listings | Projects | Leads | Storage | Monthly (INR) | Yearly (INR) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Starter | 5 | 100 | 3 | 1,000 | 5 GB | 2,999 | 29,990 |
| Growth | 15 | 500 | 10 | 10,000 | 25 GB | 7,999 | 79,990 |
| Scale | 50 | 2,000 | 40 | 50,000 | 100 GB | 19,999 | 199,990 |

The yearly price is ten months, so two months are free. Prices exclude GST.

## Questions for Jayman (SOS-P6-02A)

1. Are three tiers enough, or is an Enterprise tier (every limit 0, price on request) wanted?
2. Should Pandya Realtors, the first company, sit on Growth or on a free internal plan?
3. Is the yearly discount of two months right?
4. Should extra users be sold on top of a tier, as BuildOS sells extra seats?

## Changing the numbers

The tiers live in one file, `sellos/billing/plan_tiers.json`. Edit it and run `bench --site <control site> migrate`
(or the patch `sellos.patches.p6_02_plan_tiers`). A plan already loaded is updated to match the file, a plan
the file does not name is left alone, and a second run changes nothing. Limit enforcement is SOS-P6-04.
