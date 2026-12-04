# SellOS invoice format (SOS-N15)

The written format of a SellOS invoice and credit note. SOS-P6-06 builds invoices from it, and SOS-P6-06A has the accountant
confirm the GST parts. The designed template is in [`invoice-template/`](invoice-template/invoice.html) and
[`invoice-template/invoice.css`](invoice-template/invoice.css). The structure comes from Jayman's sample invoice, which is not in this
repository. **No real party, bank, PAN or GSTIN value is written anywhere in the docs or the template**: every such value is a
`{{ placeholder }}` read from a company setting. `sellos/billing/test_n15_invoice_format.py` fails the build if one appears.

**To be confirmed by the accountant.** Every GST item below carries this mark: the GSTIN, the tax code (SAC), the place of supply, the
tax split (CGST and SGST, or IGST), the export wording for overseas customers and any reverse charge or zero rating wording. None is
invented here. Until SOS-P6-06A fills them in, they stay placeholders and the platform setting "Invoice format approved" stays Off
(SOS-P6-06).

## 1. Blocks

An invoice has these blocks, in this order, on one A4 page (a long invoice continues on a second page with the header repeated).

| # | Block | What it shows |
| --- | --- | --- |
| 1 | Issuer block | The company that issues the invoice: name, address, contact, PAN and GSTIN |
| 2 | Invoice number and date | The document title, number, date, terms and due date |
| 3 | Terms | The payment terms and the due date (part of the header meta list) |
| 4 | Bill to | The customer's name, address, country and GSTIN |
| 5 | Supply | Place of supply, tax code (SAC) and currency |
| 6 | Particulars | Numbered lines, each with a description, a period, a rate and an amount |
| 7 | Total and amount in words | Sub total, tax lines, round off, total, and the total in words |
| 8 | Bank details | Where to pay |
| 9 | Remarks | Free text from the company, and the export wording for an overseas customer |
| 10 | Computer generated line | "This is a computer generated invoice and needs no signature." |

## 2. Fields and their sources

A source is one of: **setting** (the company's own settings on its site, edited by the Company Admin), **platform setting** (the
control site, edited by the Platform Admin), **subscription** (the company's subscription and plan record), **payment** (the payment
the invoice is for), or **rule** (computed by the rules in this document).

| Block | Field | Placeholder | Source |
| --- | --- | --- | --- |
| Issuer | Name | `{{ issuer_name }}` | platform setting: the legal name of the company that sells SellOS |
| Issuer | Address | `{{ issuer_address }}` | platform setting |
| Issuer | Email and phone | `{{ issuer_email }}`, `{{ issuer_phone }}` | platform setting |
| Issuer | PAN | `{{ issuer_pan }}` | platform setting |
| Issuer | GSTIN | `{{ issuer_gstin }}` | platform setting. **To be confirmed by the accountant** |
| Header | Document title | `{{ document_title }}` | rule: "Tax Invoice" or "Invoice" for an invoice, "Credit Note" for a credit note. **To be confirmed by the accountant** (which title applies) |
| Header | Document title, lower case | `{{ document_title_lower }}` | rule: the title in lower case, for the computer generated line |
| Header | Number | `{{ invoice_number }}` | rule: section 3 |
| Header | Date | `{{ invoice_date }}` | payment: the date the payment was received, or the renewal date for an invoice raised ahead of payment. Shown as `DD Mon YYYY` |
| Header | Terms | `{{ payment_terms }}` | platform setting (for example "Due on receipt") |
| Header | Due date | `{{ due_date }}` | rule: the invoice date plus the days of the terms |
| Header | Against invoice | `{{ original_invoice_number }}` | rule: credit notes only, the number of the invoice being credited |
| Bill to | Customer name | `{{ customer_name }}` | subscription: the company's legal name on its subscription |
| Bill to | Address and country | `{{ customer_address }}`, `{{ customer_country }}` | subscription: the billing address |
| Bill to | GSTIN | `{{ customer_gstin }}` | subscription: the customer's GSTIN, when it has one. **To be confirmed by the accountant** |
| Supply | Place of supply | `{{ place_of_supply }}` | rule: derived from the billing address. **To be confirmed by the accountant** |
| Supply | Tax code (SAC) | `{{ tax_code }}` | platform setting. **To be confirmed by the accountant** |
| Supply | Currency | `{{ currency }}` | subscription: INR for an Indian customer, the agreed currency for an overseas one |
| Particulars | Line number | `{{ line_number }}` | rule: 1, 2, 3 in order |
| Particulars | Description | `{{ line_description }}` | subscription: the plan name, or the add on name |
| Particulars | Period | `{{ line_period_from }}`, `{{ line_period_to }}` | subscription: the billing period the line covers |
| Particulars | Rate | `{{ line_rate }}` | subscription: the plan price for the period |
| Particulars | Amount | `{{ line_amount }}` | rule: rate times quantity, rounded as in section 4 |
| Totals | Sub total | `{{ sub_total }}` | rule: the sum of the line amounts |
| Totals | Tax label and amount | `{{ tax_label }}`, `{{ tax_amount }}` | rule: section 5. **To be confirmed by the accountant** |
| Totals | Round off | `{{ round_off }}` | rule: section 4 |
| Totals | Total | `{{ total }}` | rule: sub total plus tax plus round off |
| Totals | Amount in words | `{{ amount_in_words }}` | rule: section 4 |
| Bank | Account name, number, bank, branch, IFSC, SWIFT | `{{ bank_account_name }}`, `{{ bank_account_number }}`, `{{ bank_name }}`, `{{ bank_branch }}`, `{{ bank_ifsc }}`, `{{ bank_swift }}` | platform setting. The account number is a password field and is never logged. SWIFT is shown for overseas customers only |
| Remarks | Remarks | `{{ remarks }}` | platform setting, editable per invoice before it is issued |
| Remarks | Export wording | `{{ export_wording }}` | platform setting, overseas invoices only. **To be confirmed by the accountant** |

The template holds only these placeholders. Nothing about a real party, amount, bank account or tax number is typed into it.

## 3. Numbering

An invoice number is `<prefix>/<financial year>/<sequence>`, for example `INV/26-27/00001`.

* **Prefix.** One to four letters or digits, a platform setting. Invoices use one prefix (default `INV`) and credit notes another
  (default `CN`), so each has its own series.
* **Financial year.** Derived from the **invoice date**, never typed and never taken from the clock at the moment of issue. The year
  runs **1 April to 31 March**. A date from 1 April 2026 to 31 March 2027 is `26-27`. 31 March 2027 is in `26-27`, and 1 April 2027
  starts `27-28`. The rule is `sellos.billing.invoice_number.financial_year`, and the test covers both ends of the year.
* **Sequence.** Five digits, starting at `00001` in each financial year and each prefix, one step at a time with no gap and no reuse. It
  is taken under a database lock when the invoice is issued, so two invoices never share a number. A draft has no number. A number is
  never changed or reused after issue, and a cancelled invoice keeps its number and is answered by a credit note.
* **Length.** At most 16 characters, with `/` and `-` as the only separators, which keeps the number inside the limit GST rules put on
  an invoice number. **To be confirmed by the accountant** (the limit and the allowed characters).

## 4. Rounding and amount in words

* **Money.** Amounts are held as decimals with two places, never as floating point numbers.
* **Rounding.** Each line amount is rounded to two places, half up. Tax is worked out on the sub total, per tax line, and rounded to two
  places, half up. A tax line is never worked out from rounded lines of another tax.
* **Round off.** The total is rounded to the nearest whole unit of the currency only when the company setting "Round invoice total" is
  On (default Off). The difference, positive or negative, is shown on its own "Round off" line. When Off, the line shows `0.00`.
  **To be confirmed by the accountant** (whether a round off line is allowed).
* **Amount in words.** The total in words, ending with "only".
  * INR uses the Indian system: thousand, lakh, crore. 1,23,456.50 reads "Rupees One Lakh Twenty Three Thousand Four Hundred Fifty Six
    and Fifty Paise only".
  * Another currency uses the international system (thousand, million) with the currency's own name and minor unit, for example
    "US Dollars Three Hundred Forty Five and Fifty Cents only".
  * A zero minor unit is left out ("Rupees Ten only"). The words always agree with the figure in the Total row, which is the rounded
    total when round off is On.

## 5. Tax lines

All items in this section are **To be confirmed by the accountant**. They are named here so SOS-P6-06 has a place for each, and none is
decided.

* **Indian customer.** The tax is shown as CGST and SGST lines, or an IGST line, depending on the place of supply compared with the
  issuer's state. The rates, the split rule and the place of supply rule are **To be confirmed by the accountant**.
* **Overseas customer.** The treatment, the export wording and any zero rating or reverse charge wording are **To be confirmed by the
  accountant**. Until then the tax line reads `{{ tax_label }}` and the wording reads `{{ export_wording }}`.
* **GSTIN and tax code (SAC).** Both are read from settings. **To be confirmed by the accountant**.

## 6. Credit notes

* A credit note reduces or cancels an issued invoice. It is a separate document with the title "Credit Note", its own series
  (prefix `CN`) and the same numbering rule as section 3, with the financial year derived from the credit note's own date.
* It names the invoice it corrects in the header ("Against invoice") and repeats that invoice's customer, currency and place of supply.
* Its lines have the same layout as an invoice and show the credited amounts as positive numbers. The Total row is the amount credited,
  and a line reads "Credit" in its description.
* A credit note never exceeds the unpaid or paid total of its invoice, and the credits on one invoice never add up to more than that total.
* An issued invoice is never edited or deleted. A mistake is fixed by a credit note and a new invoice.
* The tax on a credit note mirrors the invoice's tax lines. **To be confirmed by the accountant** (timing and wording for GST).

## 7. Worked examples

Placeholder data only. Amounts are made up to show the rules and are not prices.

### 7.1 Indian customer

| Field | Value |
| --- | --- |
| Title and number | Tax Invoice `INV/26-27/00001` |
| Date | 14 Apr 2026 (financial year 26-27 because April starts the year) |
| Terms | Due on receipt |
| Issuer | `{{ issuer_name }}`, PAN `{{ issuer_pan }}`, GSTIN `{{ issuer_gstin }}` (To be confirmed by the accountant) |
| Bill to | `{{ customer_name }}`, `{{ customer_address }}`, India, GSTIN `{{ customer_gstin }}` (To be confirmed by the accountant) |
| Place of supply, SAC | `{{ place_of_supply }}`, `{{ tax_code }}` (To be confirmed by the accountant) |
| 1 | `{{ line_description }}`, 01 Apr 2026 to 31 Mar 2027, rate 1,000.00, amount 1,000.00 |
| 2 | Extra users, 01 Apr 2026 to 31 Mar 2027, rate 250.00, amount 500.00 |
| Sub total | 1,500.00 |
| Tax | `{{ tax_label }}` (CGST and SGST, or IGST, To be confirmed by the accountant) |
| Round off | 0.00 (round invoice total Off) |
| Amount in words | "Rupees One Thousand Five Hundred only" before tax. With tax the words are built from the Total |
| Bank | `{{ bank_account_name }}`, `{{ bank_account_number }}`, `{{ bank_ifsc }}` |
| Remarks | `{{ remarks }}` |
| Last line | This is a computer generated invoice and needs no signature. |

### 7.2 Overseas customer

| Field | Value |
| --- | --- |
| Title and number | Invoice `INV/26-27/00002` |
| Date | 31 Mar 2027 (still 26-27, the last day of the year) |
| Terms | Due in 15 days, due date 15 Apr 2027 |
| Bill to | `{{ customer_name }}`, `{{ customer_address }}`, `{{ customer_country }}`, no GSTIN |
| Currency | `{{ currency }}`, for example US dollars |
| 1 | `{{ line_description }}`, 01 Apr 2027 to 31 Mar 2028, rate 120.00, amount 120.00 |
| Sub total | 120.00 |
| Tax | `{{ tax_label }}` (To be confirmed by the accountant) |
| Round off | 0.00 |
| Amount in words | "US Dollars One Hundred Twenty only" (international system) |
| Bank | the account lines, plus `{{ bank_swift }}` |
| Remarks | `{{ remarks }}` and `{{ export_wording }}` (export wording, zero rating or reverse charge wording: To be confirmed by the accountant) |

### 7.3 Credit note

| Field | Value |
| --- | --- |
| Title and number | Credit Note `CN/27-28/00001` |
| Date | 01 Apr 2027 (financial year 27-28, because April starts the year, even though the invoice it credits is in 26-27) |
| Against invoice | `INV/26-27/00001` |
| Bill to | the same as the invoice |
| 1 | Credit: `{{ line_description }}`, 01 Apr 2026 to 31 Mar 2027, amount 500.00 |
| Sub total | 500.00 |
| Tax | mirrors the invoice (To be confirmed by the accountant) |
| Total | 500.00, which reduces what the customer owes |
| Amount in words | "Rupees Five Hundred only" before tax |
| Remarks | `{{ remarks }}`, the reason for the credit |
| Last line | This is a computer generated credit note and needs no signature. |

## 8. The template

`docs/invoice-template/invoice.html` and `invoice.css` are the designed layout. It follows `docs/UI_STYLE.md` and `docs/UI_STANDARD.md`:
Inter (self hosted), the neutral ink, body and muted text, the one card radius, the SellOS green as the only accent, the warning
tone for the "To be confirmed by the accountant" marks, and the faint header band of a table. It uses CSS variables with the token
names and values of `frontend/src/theme/ui-tokens.css` and no other colour or font. It prints on A4 (`@page` size, 210 by 297 mm,
backgrounds kept on print). SOS-P6-06 turns it into the editable template a Platform Admin changes without a code change.
