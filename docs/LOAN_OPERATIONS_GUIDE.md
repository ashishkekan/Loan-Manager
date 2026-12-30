# NexusLoan Loan Operations Guide

This guide explains the latest repayment, collection and borrower-service workflows.

## Who can use what

| Workflow | Borrower | Collection officer | Loan/credit officer | Finance officer | Auditor/admin |
|---|---:|---:|---:|---:|---:|
| View loan status and statement | Yes | Scoped | Scoped | Scoped | Yes |
| Request closure/NOC or renewal | Yes | No | Review | Review | Yes |
| Record EMI bounce/retry | No | Yes | Yes | Yes | Yes |
| Reverse a payment | No | No | No | Yes | Yes |
| Configure allocation priority | No | No | No | Yes | Yes |
| Create subsidy/rebate request | Yes | No | Review | Approve | Yes |
| Collection strategy and DPD sync | No | Execute | Configure | Review | Yes |
| Settlement policy and write-off recovery | No | No | Review | Approve | Yes |
| Complaint linked to loan | Create | Respond | Respond | Respond | Manage |

## Repayment servicing

Open a loan and choose **Loan servicing**.

- **EMI bounce:** enter the bounce charge and retry date. The payment becomes `Bounced`, a retry event is stored, and an in-app borrower notification/activity is created.
- **Payment reversal:** use only for a confirmed operational reversal. The payment is marked `Reversed` and the loan balance is recalculated.
- **Allocation priority:** finance/admin users can save penalty, interest and principal order per loan. New payment allocation uses the saved order; default order is penalty → interest → principal.
- **Statement and receipt:** use `Statement CSV` for the full repayment ledger and `Receipt PDF` beside a payment for a receipt containing amount and components.
- **Subsidy/rebate:** submit an adjustment from servicing. It remains a controlled adjustment record until reviewed/approved by operations.
- **Closure/NOC:** borrower requests closure; authorized staff review and issue the NOC number after settlement/ledger checks.
- **Renewal:** borrower enters the requested amount. The system stores an eligibility score based on DPD/default state for staff review.
- **Consent:** borrower can grant or revoke EMI notification, collection contact and statement delivery consent.

## Collection operations

Run the following from the canonical project directory after migrations:

```bash
../venv/bin/python manage.py sync_collections
../venv/bin/python manage.py escalate_promises
```

`sync_collections` recalculates DPD buckets, outstanding amount, escalation level and default status, then applies the matching active `CollectionStrategy` rule. `escalate_promises` finds overdue promise-to-pay dates, reopens the case, increases escalation and records a failed-promise activity.

Collection strategies are managed in Django Admin and can target a risk grade, DPD bucket, action and escalation level.

## Settlement and write-off controls

Create settlement estimates from the loan settlement screen. `SettlementPolicy` controls the maximum discount percentage and the approval threshold. The settlement approval workflow must make a quote official before it can be applied.

After a write-off is approved/applied, authorized staff can record recovery-after-write-off with recovery date, amount, reference and remarks. The recovery is visible in the servicing ledger and Django Admin.

## Complaints and borrower tracking

Use **Support → New ticket** and select the related loan. The borrower, staff replies, status, priority and linked loan remain in one complaint timeline. The borrower dashboard and loan servicing page expose current loan status, DPD, payment history, closure/renewal requests and consent state.

## Important limits

- These workflows update the internal NexusLoan ledger; they do not transfer money through a bank.
- SMS, WhatsApp, email and Web Push provider delivery require provider credentials and are not enabled by the local workflow.
- Statements and settlement values are internal ledger outputs. Official lender/bank certificates require accounting validation.
- Always back up the database before applying migrations or correcting financial records.
