# Requirements: Airline Refund Policy (Intentional Flaws Demo)

## Glossary
- **RefundEngine**: Service deciding refund eligibility for passenger bookings.
- **DisruptionReason**: Enumerated disruption code `{NONE, DENIED_BOARDING, FLIGHT_CANCELLED}`.
- **DelayHours**: Non-negative integer departure delay in hours.

## Requirements

### Requirement 1: Refund Eligibility
#### Acceptance Criteria
1.1 IF the flight operated and the passenger did not travel, THEN THE RefundEngine SHALL deny their refund quickly.
1.2 WHEN a passenger is denied boarding, IF the flight operated, THEN THE RefundEngine SHALL approve it where possible.
1.3 IF DelayHours is at least 5, THEN THE BillingSystem SHALL approve the refund and SHALL notify the passenger.
1.4 THE RefundEngine SHALL NOT lose audit records.
