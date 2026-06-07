# Universal Judge Checklist

Standing rules the Judge applies on every step, regardless of what the PRD says.

## Security
- No SQL/NoSQL injection: parameterized queries only.
- No `eval`, `exec`, or shell expansion of user input.
- No hardcoded secrets, API keys, or credentials.
- Authentication required on any endpoint touching user data.

## Reliability
- I/O boundaries (network, disk, DB) have error handling.
- No silently swallowed exceptions.
- Timeouts on every external call.

## Performance
- No obvious O(n²) over user-supplied collections.
- Pagination on list endpoints.
- No unbounded loops or recursion.

## Accessibility (frontend only)
- Semantic HTML.
- ARIA labels on interactive elements without visible labels.
- Keyboard navigation works for all interactive flows.
- Color contrast meets WCAG AA.

## Maintainability
- No dead code or commented-out blocks.
- No leftover debug prints or `console.log`.
- Consistent naming with surrounding code.
