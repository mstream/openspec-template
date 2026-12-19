# Design: <Change Title>

## Context
<Briefly summarize the relevant capabilities, constraints, and existing architecture.>

## Target File Mapping
| Capability | Type | Path | Purpose |
| --- | --- | --- | --- |
| `<capability-name>` | `@generate` | `src/<module>` | <Responsibility> |
| `<capability-name>` | `@test` | `tests/<module_test>` | <Verifies [REQ-XXX]> |

## Interfaces & Contracts
<Define public function/CLI/HTTP signatures, inputs, outputs, and types precisely enough for clean regeneration.>

## Data Models & Invariants
<Describe state, schemas, persistence format, and invariants that must always hold.>

## Error Handling & Edge Cases
<Enumerate failure conditions, error types/codes, boundary values, and expected fallback behavior.>

## Decisions & Trade-offs
- **Decision**: <Choice made>
  - **Why**: <Rationale>
  - **Alternatives considered**: <Other options>

## Rebuild Test Notes
<Note any external runtime dependencies, configuration keys, or ordering constraints needed to regenerate this capability from scratch.>
