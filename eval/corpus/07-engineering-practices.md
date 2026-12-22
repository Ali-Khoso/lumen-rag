# Engineering Practices

## Code review
Every change needs one approving review from a teammate before merging. Pull requests should stay under 400 changed lines; larger changes are split. Reviewers respond within one working day. Authors never merge their own pull request without an approval.

## Deployments
Production deployments happen on weekdays before 16:00 Lisbon time and never on Fridays, except for security fixes. Every deployment goes through the staging environment first, and a rollback must be possible within ten minutes. Feature flags are used for anything risky.

## On-call
The on-call engineer carries the pager for one week at a time. On-call duty is paid with a flat stipend of 250 euros per week plus time off in lieu for night incidents. The primary on-call must acknowledge an alert within 10 minutes. A written post-incident review is required for every severity 1 incident within five working days.

## Testing
New features need unit tests, and bug fixes need a regression test that fails before the fix. The main branch must keep test coverage above 80 percent. Flaky tests are quarantined within two days and fixed within a sprint.
