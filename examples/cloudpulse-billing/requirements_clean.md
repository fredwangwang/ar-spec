# Requirements: CloudPulse Subscription Billing & API Rate-Limit Service

## Glossary
- **BillingEngine**: Service responsible for assigning API rate-limit tiers and calculating subscription discounts.
- **QuotaService**: Service responsible for blocking API requests for suspended accounts.
- **Plan**: Enumerated subscription tier `{FREE, PRO, ENTERPRISE}`.
- **RateLimitTier**: Enumerated API throughput tier `{THROTTLED, STANDARD, TRIAL_BOOST, UNLIMITED}`.
- **pastDueDays**: Integer number of days an account invoice is overdue (`>= 0`).
- **trialDaysRemaining**: Integer remaining days in the free trial (`0 <= trialDaysRemaining <= 14`).
- **annualBilling**: Boolean indicating whether the subscription uses annual billing.
- **discountPercent**: Integer percentage discount applied to subscription invoices (`0 <= discountPercent <= 50`).
- **isSuspended**: Boolean indicating whether the account is administratively suspended.
- **requestBlocked**: Boolean indicating whether incoming API requests are blocked.

## Requirements

### Requirement 1: API Rate-Limit Tier Assignment
1.1 WHEN a request arrives and accountPlan equals ENTERPRISE, THE BillingEngine SHALL assign rateLimitTier to UNLIMITED.
1.2 WHEN a request arrives and pastDueDays is greater than or equal to 7, THE BillingEngine SHALL assign rateLimitTier to THROTTLED.
1.3 WHEN a request arrives and pastDueDays is greater than or equal to 7, THE BillingEngine SHALL send an overdue notice to the account owner.
1.4 WHEN a request arrives and accountPlan equals FREE and pastDueDays is less than 7, THE BillingEngine SHALL assign rateLimitTier to STANDARD.
1.5 WHEN a request arrives and trialDaysRemaining is greater than 30, THE BillingEngine SHALL assign rateLimitTier to TRIAL_BOOST.

### Requirement 2: Annual & Volume Discounts
2.1 WHEN billing cycle runs and accountPlan equals PRO and annualBilling is true, THE BillingEngine SHALL set discountPercent to 20.
2.2 WHEN billing cycle runs and accountPlan equals ENTERPRISE, THE BillingEngine SHALL set discountPercent to at least 25.

### Requirement 3: Suspension Enforcement
3.1 WHILE accountPlan equals FREE, IF isSuspended is true, THEN THE QuotaService SHALL set requestBlocked to true.
