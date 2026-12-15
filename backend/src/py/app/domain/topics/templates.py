"""Topic template definitions for SprintFlow."""

TEMPLATES: dict[str, dict] = {
    "feature": {
        "name": "Feature",
        "emoji": "🎁",
        "subject_prefix": "FEAT: ",
        "description": """## Overview
[Describe the feature]

## Requirements
- [ ] Requirement 1
- [ ] Requirement 2
- [ ] Requirement 3

## Design Notes
[Any design considerations or architecture decisions]

## Acceptance Criteria
- [ ] Criterion 1 - [Expected outcome]
- [ ] Criterion 2 - [Expected outcome]
- [ ] Criterion 3 - [Expected outcome]

## Implementation Plan
1. [Step 1]
2. [Step 2]
3. [Step 3]

## Notes
[Any additional context, dependencies, or references]""",
    },
    "bug": {
        "name": "Bug",
        "emoji": "🐞",
        "subject_prefix": "BUG: ",
        "description": """## Description
[Describe the bug concisely]

## Steps to Reproduce
1. [First step]
2. [Second step]
3. [Third step]

## Expected Behavior
[What should happen]

## Actual Behavior
[What actually happens]

## Environment
- Browser/Version:
- OS:
- Version:

## Severity
- [ ] Low - Minor visual or cosmetic issue
- [ ] Medium - Functional but not critical
- [ ] High - Major functionality broken
- [ ] Critical - System down or data loss

## Additional Context
[Any screenshots, logs, or related issues]""",
    },
    "devops": {
        "name": "DevOps",
        "emoji": "🔧",
        "subject_prefix": "DEVOPS: ",
        "description": """## Overview
[Describe the infrastructure/change]

## Current State
[What exists today]

## Proposed Changes
1. [Change 1]
2. [Change 2]

## Impact Analysis
- **Services affected:** [List services]
- **Downtime required:** [Expected or none]
- **Rollback plan:** [How to revert]

## Tasks
- [ ] Update configuration
- [ ] Deploy changes
- [ ] Verify monitoring/alerts
- [ ] Document changes

## Verification
- [ ] Health check passes
- [ ] Monitoring shows normal metrics
- [ ] Alert rules firing correctly""",
    },
    "frontend": {
        "name": "Frontend",
        "emoji": "🖥️",
        "subject_prefix": "FE: ",
        "description": """## Overview
[Describe the UI change or component]

## Requirements
- [ ] Component structure defined
- [ ] Styling matches design system
- [ ] Responsive behavior verified
- [ ] Accessibility requirements met

## Components Affected
- [Component 1]
- [Component 2]

## Acceptance Criteria
- [ ] UI renders correctly on desktop
- [ ] UI renders correctly on mobile
- [ ] Interaction states working (hover, focus, active)
- [ ] No console errors

## Notes
[Any design references or component dependencies]""",
    },
    "backend": {
        "name": "Backend",
        "emoji": "⚙️",
        "subject_prefix": "BE: ",
        "description": """## Overview
[Describe the backend change]

## API Changes
- [ ] New endpoint added
- [ ] Existing endpoint modified
- [ ] Request schema updated
- [ ] Response schema updated

## Database Changes
- [ ] Migration needed
- [ ] New table/index
- [ ] Data transformation

## Tasks
- [ ] Implement logic
- [ ] Add validation
- [ ] Write tests
- [ ] Update documentation

## Edge Cases
- [ ] Empty/null handling
- [ ] Rate limiting
- [ ] Error responses""",
    },
    "test": {
        "name": "Test",
        "emoji": "🧪",
        "subject_prefix": "TEST: ",
        "description": """## Overview
[Describe the testing task]

## What to Test
- [ ] Unit tests: [Module/Function]
- [ ] Integration tests: [API endpoint/Flow]
- [ ] E2E tests: [User journey]

## Test Cases
| # | Description | Expected Result |
|---|-------------|-----------------|
| 1 | [Case 1] | [Expected] |
| 2 | [Case 2] | [Expected] |

## Coverage Goals
- [ ] Branch coverage > 80%
- [ ] All edge cases covered
- [ ] Error paths tested

## Notes
[Any test infrastructure or mock requirements]""",
    },
}
