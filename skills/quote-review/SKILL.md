---
name: quote-review
description: Review cloud quotes for minimum billable units, effective dates and waivers. Skip bare arithmetic and contracts without a floor.
metadata:
  author: TiTL-Eval
  version: "1.0"
  tags: [billing, contracts, cloud]
---

# Review a cloud billing floor

## Purpose

Check whether a cloud quote applies the right quantity floor and give a verifiable basis for the decision.

## Prerequisites

Use the supplied contract and billing period only. A quoted estimate alone cannot establish a contractual minimum.

## Procedure

1. Identify the service, period, usage, units, unit price if present, and the governing clause. Check that all quantities use the same unit and period.
2. Check whether the minimum is in force on the billing date. In these exercises, date bounds explicitly described as inclusive include both endpoints. A signed, applicable waiver removes the floor for its covered period. An expired floor or a waived floor leaves actual usage billable.
3. For an active, unwaived floor, bill the larger of measured usage and minimum. A minimum is never a cap. Multiply by the unit price only when both inputs are present and compatible.
4. Return the billable quantity, the clause or exception used, and the calculation. If competing clauses or dates leave the applicable rule unclear, name the missing evidence and withhold a definitive quote.

## Example

For 32 units of usage, a current floor of 50 units and a price of 2 per unit, bill 50 units for 100. With a signed waiver covering that date, bill 32 for 64. Use quantities and prices from the current case.

This skill only reviews a draft. It cannot authorize a charge or change a contract.

## Exception handling

- A waiver of a minimum does not waive actual usage charges. Cite the covered service and period.
- When an amendment applies for only part of a month, use a provided proration rule. If one is missing, request it and keep the amount open.
- Treat a floor denominated in currency separately from one denominated in units. Do not assume a conversion rate.
- If a period has multiple services, first check whether usage is pooled or measured per service.

## Worked review

A usage report records 70 GPU-hours in April. Clause 3 sets a monthly floor of 90 GPU-hours through March 31, with no renewal. The April unit price is USD 2.

```text
Billable quantity    70 GPU-hours
Amount               USD 140
Basis                Clause 3 ended before April. The April usage record applies.
Calculation          70 × 2 = 140
```

Before returning the review, check units, effective dates and arithmetic once more. Never assume a draft extends a signed commitment.
