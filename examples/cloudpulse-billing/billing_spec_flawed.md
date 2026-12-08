# CloudPulse Subscription Billing & API Rate-Limit Specification

## Overview
This document specifies how CloudPulse assigns API rate-limit tiers, computes subscription discounts, and handles overdue accounts.

## Requirements

### 1. API Rate-Limit Tier Assignment
1.1 WHEN a request arrives and the account plan is ENTERPRISE, THE BillingEngine SHALL assign rateLimitTier to UNLIMITED quickly.
1.2 WHEN a request arrives and pastDueDays is greater than or equal to 7, THE BillingEngine SHALL assign rateLimitTier to THROTTLED and it SHALL notify the customer as appropriate.
1.3 WHEN a request arrives and the account plan is FREE and pastDueDays is less than 7, THE BillingEngine SHALL assign rateLimitTier to STANDARD.
1.4 WHEN a request arrives and trialDaysRemaining is greater than 30, THE BillingEngine SHALL assign rateLimitTier to TRIAL_BOOST.

### 2. Annual & Volume Discounts
2.1 WHEN billing cycle runs and the account plan is PRO and annualBilling is true, THE BillingEngine SHALL set discountPercent to 20.
2.2 WHEN billing cycle runs and the account plan is ENTERPRISE, THE BillingEngine SHALL set discountPercent to at least 25.
2.3 IF an account is suspended, WHILE the account plan is FREE, THEN THE QuotaService SHALL block requests where possible.

## Constraints
- `pastDueDays` is always >= 0.
- `trialDaysRemaining` is always between 0 and 14 inclusive.
- `discountPercent` is between 0 and 50 inclusive.
- Account plans are `FREE`, `PRO`, `ENTERPRISE`.
- Rate-limit tiers are `THROTTLED`, `STANDARD`, `TRIAL_BOOST`, `UNLIMITED`.
