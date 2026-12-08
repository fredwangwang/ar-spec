# Requirements: CloudPulse Subscription Billing & API Rate-Limit Service (Verified)

## Glossary
- **BillingEngine**: Service responsible for assigning API rate-limit tiers and calculating subscription discounts.
- **QuotaService**: Service responsible for blocking API requests for suspended accounts.
- **Plan**: Enumerated subscription tier `{FREE, PRO, ENTERPRISE}`.
- **RateLimitTier**: Enumerated API throughput tier `{THROTTLED, STANDARD, TRIAL_BOOST, UNLIMITED}`.
- **ev_request**: Event triggered when an API request arrives (mutually exclusive with `ev_billing_cycle`; exactly one fires per step).
- **ev_billing_cycle**: Event triggered when the billing cycle runs (mutually exclusive with `ev_request`; exactly one fires per step).
- **pastDueDays**: Integer number of days an account invoice is overdue (`>= 0`).
- **trialDaysRemaining**: Integer remaining days in the free trial (`0 <= trialDaysRemaining <= 14`).
- **annualBilling**: Boolean indicating whether the subscription uses annual billing.
- **discountPercent**: Integer percentage discount applied to subscription invoices (`0 <= discountPercent <= 50`).
- **isSuspended**: Boolean indicating whether the account is administratively suspended.
- **overdueNoticeSent**: Boolean output indicating whether an overdue notice is sent to the account owner.
- **requestBlocked**: Boolean output indicating whether incoming API requests are blocked.

## Requirements

### Requirement 1: API Rate-Limit Tier Assignment
1.1 WHEN a request arrives and accountPlan equals ENTERPRISE and pastDueDays is less than 7, THE BillingEngine SHALL assign rateLimitTier to UNLIMITED.
1.2 WHEN a request arrives and pastDueDays is greater than or equal to 7, THE BillingEngine SHALL assign rateLimitTier to THROTTLED.
1.3 WHEN a request arrives and pastDueDays is greater than or equal to 7, THE BillingEngine SHALL set overdueNoticeSent to true.
1.4 WHEN a request does not arrive or pastDueDays is less than 7, THE BillingEngine SHALL set overdueNoticeSent to false.
1.5 WHEN a request arrives and accountPlan is FREE or PRO and pastDueDays is less than 7 and trialDaysRemaining equals 0, THE BillingEngine SHALL assign rateLimitTier to STANDARD.
1.6 WHEN a request arrives and accountPlan is FREE or PRO and pastDueDays is less than 7 and trialDaysRemaining is greater than 0, THE BillingEngine SHALL assign rateLimitTier to TRIAL_BOOST.
1.7 WHILE ev_request is false, THE BillingEngine SHALL keep rateLimitTier at STANDARD.

### Requirement 2: Annual & Volume Discounts
2.1 WHEN billing cycle runs and accountPlan equals PRO and annualBilling is true, THE BillingEngine SHALL set discountPercent to 20.
2.2 WHEN billing cycle runs and accountPlan equals ENTERPRISE, THE BillingEngine SHALL set discountPercent to 25.
2.3 WHEN billing cycle runs and accountPlan equals FREE or accountPlan equals PRO with annualBilling false, THE BillingEngine SHALL set discountPercent to 0.
2.4 WHILE ev_billing_cycle is false, THE BillingEngine SHALL set discountPercent to 0.

### Requirement 3: Suspension Enforcement
3.1 WHILE isSuspended is true, THE QuotaService SHALL set requestBlocked to true.
3.2 WHILE isSuspended is false, THE QuotaService SHALL set requestBlocked to false.
