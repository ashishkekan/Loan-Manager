# NexusLoan Feature Catalog

This catalogue counts product-level capabilities, not individual database fields or screens. “Implemented” means the feature has source code, routes/models where needed, permissions and regression coverage. External integrations are listed separately because they require provider credentials and contracts.

## Implemented features

### 1. Identity, access and workspace — 9

- Registration and login
- Role profiles
- Staff/borrower/investor access
- Branch assignment
- Company assignment and company-scoped operations queries
- Password update
- Logout all devices
- Appearance preferences
- Privacy and notification preferences

### 2. Loan lifecycle and servicing — 17

- Loan creation and editing
- Loan portfolio/list and detail views
- Multi-stage approval workflow
- Approval checklist and history
- Staged disbursements
- EMI schedule
- Periodic reducing-balance interest
- Actual/365 interest
- Rate revision history
- Prepayment and foreclosure estimates
- Partial payments with fee/interest/principal allocation
- Loan closure
- Loan notes and protected documents
- Existing-borrower top-up request
- Balance-transfer/refinance comparison
- New top-up/refinance sanction workflow
- Settlement approval and apply workflow

### 3. Collections, recovery and restructuring — 20

- Late-fee rules and grace period
- Penal interest calculation
- Collection cases and DPD buckets
- Promise-to-pay tracking
- Collection officer assignment
- Escalation levels
- Collection activity remarks
- Collection follow-up calendar
- EMI rescheduling
- Tenure extension
- Moratorium
- Interest revision request
- Combined restructuring
- Maker-review-apply flow
- Restructuring event history
- Revised sanction letter
- Legal cases and demand notice tracking
- Field visits and repossession cases
- Recovery-stage and repossession status tracking
- Legal/recovery operations workspace

### 4. Payments and investor marketplace — 12

- Confirmed EMI payment recording
- Idempotent payment request keys
- Payment ledger
- Auto-debit reminder command
- Prepayment ledger
- Investor marketplace
- Investor portfolio
- Investment cancellation rules
- Investor payouts
- Investor risk-return analytics
- Loan-type diversification
- Investor statement and tax statement

### 5. Dashboards and reports — 21

- Role-based dashboard
- EMI countdown
- Repayment progress
- Recovery chart
- Approval funnel
- Principal/interest chart
- Cash-flow chart
- DPD aging chart
- Maturity forecast
- Payment heatmap
- Saved dashboard filters
- Chart drill-down filters
- Current/previous month comparison
- Role alerts
- Live refresh indicator
- Compact mode
- Dark/light mode
- Portfolio vintage report
- DPD roll-rate report
- Yield and profitability reports
- Write-off report and workflow

### 6. Borrower PWA/mobile workspace — 7

- Installable web-app manifest
- Service-worker shell caching
- Mobile borrower dashboard
- Mobile loan links
- Push-subscription storage endpoint
- Offline collection queue
- Online sync to the confirmed EMI ledger

### 7. Multi-branch and multi-company operations — 6

- Company/tenant isolation for borrower and operations loan queries
- Branch-aware operational permissions
- Branch target records for disbursement, collection and recovery
- Consolidated reporting foundation with scoped advanced reports
- Staff company switcher with session-based active-company isolation
- Branch target-vs-achievement dashboard with employee incentive estimates

### 8. Finance and incentive control — 14

- Employee incentive payout ledger
- Incentive approve/reject/pay lifecycle
- Incentive payout journal posting
- Incentive CSV export
- Company chart of accounts
- Balanced double-entry journal posting
- Bank transaction reconciliation
- GST tax entry and payable reporting
- TDS tax entry and payable reporting
- Finance dashboard totals and journal audit trail
- CSV bank statement import
- XLSX bank statement import
- Duplicate-safe statement fingerprinting
- Date/amount/reference-based reconciliation suggestions

### 9. Loan origination and underwriting — 14

- Step-based loan application wizard with draft save
- Co-applicant management
- Guarantor management
- Application source tracking
- Duplicate application detection
- Income, expense and obligation capture
- Eligibility and maximum sanction calculation
- FOIR/DTI calculation
- LTV calculation
- Risk grade and risk-based rate recommendation
- Loan-type document checklist
- Credit appraisal sheet
- Sanction versioning with maker approval
- Disbursement checklist, tranche maker-checker, release and reversal

### 10. Repayment servicing and recovery controls — 9

- EMI bounce event and retry scheduling
- Payment reversal with balance recalculation
- Configurable payment allocation priority rules
- Loan statement CSV and payment receipt PDF
- Interest subsidy/rebate requests
- Loan closure/NOC and renewal requests
- Automated DPD/collection synchronization command
- Promise-to-pay failure escalation command
- Recovery-after-write-off ledger and settlement discount policy

Current catalogue total: **129 product-level capabilities**.

## Still available for future releases

These are not claimed as complete because they need external contracts, infrastructure or additional compliance decisions:

1. Razorpay/UPI/net-banking payment gateway and verified webhooks
2. Actual Web Push delivery using VAPID credentials
3. SMS, WhatsApp and transactional email provider integrations
4. Automated accounting posting from every EMI/disbursement event
5. Credit-bureau/CIBIL integration and automated risk underwriting
6. OCR and government KYC verification providers
7. Two-factor authentication and authenticator-app recovery
8. Celery/Redis background jobs and scheduled notification workers
9. Cross-company consolidated executive report pack with scheduled delivery
10. Incentive payroll integration and branch target approval workflow
11. Legal notice templates with e-signature and court filing integration
12. Asset valuation, auction bidding and repossession accounting
13. Native Android/iOS application
14. Production observability, audit export and disaster-recovery automation
15. Accessibility audit, localization and regional-language content

The next recommended release is payment webhooks + notifications + automated accounting posting, followed by credit risk and production security.
