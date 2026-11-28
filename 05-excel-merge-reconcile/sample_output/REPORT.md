# Reconciliation report

Inputs: orders.xlsx, payments.csv, customers.xlsx. Workbook: `reconciliation.xlsx`.

| Status | Orders | Order total EUR | Received EUR |
|---|---:|---:|---:|
| paid | 187 | 23,415.94 | 23,415.94 |
| unpaid | 8 | 1,349.58 | 0.00 |
| underpaid | 3 | 303.49 | 229.26 |
| overpaid | 1 | 57.00 | 114.00 |
| refunded | 1 | 117.99 | 0.00 |
| total | 200 | 25,244.00 | 23,759.20 |

- 206 of 210 payment rows are linked to an order.
- Every order ID and transaction ID appears in the output exactly as often as in the input: yes.
- The CRM has 150 rows for 143 customers. Duplicates are listed in `customer_duplicates`.

## 9 items to decide (sheet `exceptions`)

1. payment not linked, TX-700036 (EUR 79.00): reference 'INV-7781' is not an order number. Next step: tell us the correct order.
2. payment not linked, TX-700099 (EUR 25.00): reference 'SO-0999': no reconciled order 999. Next step: tell us the correct order.
3. payment not linked, TX-700150 (EUR 141.00): transaction ID TX-700150 already counted. Next step: none, repeated row left out.
4. payment not linked, TX-700167 (EUR 49.90): reference '#1250': no reconciled order 1250. Next step: tell us the correct order.
5. order needs decision, SO-1058: underpaid by EUR 29.80. Next step: collect the rest or write it off.
6. order needs decision, SO-1077: overpaid by EUR 57.00. Next step: refund or keep as credit.
7. order needs decision, SO-1131: underpaid by EUR 0.03. Next step: collect the rest or write it off.
8. order needs decision, SO-1164: underpaid by EUR 44.40. Next step: collect the rest or write it off.
9. order needs decision, SO-1190: customer e-mail 'NEW.CUSTOMER@EXAMPLE.COM' not in CRM. Next step: add the customer to the CRM or fix the e-mail.

Next month: run the same command on the new exports (see HOW_TO_RERUN.md).
