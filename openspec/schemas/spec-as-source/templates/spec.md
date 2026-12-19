<!--
Delta specification template for `openspec/changes/<change-id>/specs/<capability>/spec.md`.
IMPORTANT: For strict compatibility with `openspec validate --strict`, keep ONLY these
level-2 headings:
  - ## ADDED Requirements
  - ## MODIFIED Requirements
  - ## REMOVED Requirements
  - ## RENAMED Requirements
Record planned target files with HTML comments below so they do not add extra `##` headings.
-->
<!-- @generate src/<module> -->
<!-- @test tests/<module_test> -->

## ADDED Requirements

### Requirement: [REQ-001] <Short Descriptive Title>
The system SHALL <describe mandatory, testable behavior using RFC 2119 keywords SHALL or MUST>.

#### Scenario: <Happy path or key edge case>
- **WHEN** <trigger, input, or precondition>
- **THEN** <observable expected outcome>
- **AND** <optional additional observable outcome>

<!--
Use these sections only when modifying, removing, or renaming existing requirements:

## MODIFIED Requirements

### Requirement: [REQ-002] <Existing Title>
The system MUST <updated complete requirement text>.

#### Scenario: <Updated scenario>
- **WHEN** <trigger>
- **THEN** <expected outcome>

## REMOVED Requirements

### Requirement: [REQ-003] <Removed Title>
**Reason**: <Why this requirement is being removed>
**Migration**: <Replacement requirement or migration path>

## RENAMED Requirements

- FROM: `### Requirement: [REQ-004] <Old Title>`
- TO: `### Requirement: [REQ-004] <New Title>`
-->
