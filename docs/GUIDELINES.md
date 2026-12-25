# Software architecture guidelines

Use this guide to plan, implement, delegate and review software changes. It assumes
no particular language, framework, repository layout or deployment model. Follow
the project's explicit requirements and accepted decisions. Apply each section
where the corresponding risk exists.

## 1. Start with observable behavior

Describe what a caller can do, what result they should observe and what must
remain true on failure. That last guarantee is an **invariant**. Identify the
smallest change that preserves it across every affected entry point.

Before choosing a design, trace one successful request and one failure from the
caller to the result. Identify where decisions happen, where effects become
visible and which other callers rely on the same behavior.

- Separate requirements from assumptions. Record consequential assumptions and
  explain how to verify them.
- Preserve existing contracts unless the change explicitly requires breaking
  them. Include error behavior, ordering, defaults and side effects in the review.
- Keep unrelated cleanup separate. When existing code violates a guideline,
  avoid spreading the violation and improve the boundary needed for the task.

## 2. Assign one owner to each decision

Group code by the decisions that change together. Keep rules that evolve for
different reasons independently testable. The responsibilities below can live
in functions, modules or larger components. Use only the distinctions that
help the project.

| Responsibility | Owns | Review question |
| --- | --- | --- |
| Caller interaction | Input representation, presentation and protocol details | Can another caller reuse the same behavior without copying a rule? |
| Coordination | Operation order, dependencies, cancellation and recovery | Can a reader see the sequence and all points of failure? |
| Core rules | Calculations, validation, invariants and allowed transitions | Can a test exercise the decision with ordinary values? |
| External interaction | Storage, transport, devices, clocks and third-party integrations | Can the implementation change without altering the core rule? |

Keep a single authoritative implementation of each rule. Early feedback at a
caller boundary can be helpful, but the operation that enforces the invariant
must remain safe when invoked directly.

For example, two entry points may accept different representations of a range.
Each can parse its input locally. Both should call the same rule to decide
whether an empty range is valid.

### Control dependencies

- Keep dependencies directional. When two components require each other's
  internals, identify the shared rule or move sequencing to their caller.
- Pass the values a decision needs explicitly. If a rule depends on time,
  supply the relevant instant so the result can be reproduced.
- Convert external representations at the boundary. Keep framework objects,
  storage records and transport errors local unless they are part of the
  promised public interface.
- Give a consumer the smallest useful set of operations. Introduce an abstraction
  when it isolates a real source of change, clarifies a contract or enables a
  meaningful test. A function may be sufficient.
- Keep dependency construction and resource ownership visible. Identify who
  opens, shares, cancels and releases each resource, including on failure.

## 3. Make contracts explicit

Define the behavior a caller can rely on without reading the implementation.
For public or shared interfaces, document the relevant parts of this list.

- **Inputs** — valid values, units, encoding, limits and the meanings of omitted,
  empty and explicitly cleared values.
- **Results** — guarantees about identity, ordering, precision, ownership,
  mutability and lifetime.
- **Effects** — state changes, external calls, visibility to other callers and
  whether repetition is safe.
- **Failures** — how callers distinguish invalid input, conflicts, temporary
  unavailability, partial completion and an unknown outcome.
- **Compatibility** — which callers or stored representations must keep working
  and how incompatible changes will be introduced, detected and recovered from.

Represent meaningful states explicitly. For example, an empty result and an
unavailable source require different caller behavior. Avoid using the same
return value for both. Preserve diagnostic context when translating failures,
and keep sensitive inputs out of logs and user-facing errors.

## 4. Protect state and external effects

For each mutable fact, identify its authoritative owner, permitted writers and
derived copies. Define how a copy becomes stale and how it can be refreshed.
For a pure calculation, focus instead on input ownership, determinism and
whether the function may mutate caller-owned values.

When an operation changes state or interacts with another system, trace what
survives interruption at each step.

| Interruption point | Design obligation |
| --- | --- |
| Before the first effect | Validate prerequisites and reject invalid requests without unintended changes. |
| Between effects | Identify completed work and define how to resume, compensate or report partial completion. |
| After completion but before acknowledgement | Establish whether the effect occurred before repeating an operation that could duplicate it. |
| During recovery | Make repeated recovery safe and leave enough information to diagnose unresolved work. |

- State exactly which effects share an atomic boundary. Account separately for
  anything outside it, including notifications and external calls.
- Protect read-modify-write operations against conflicting writers. Where stale
  input can cause harm, check the precondition at the point of mutation.
- Distinguish missing, unreadable and incompatible data. Preserve information
  that an operation has no authority to replace. Treat incomplete observations
  as insufficient evidence for destructive reconciliation.
- Define what cancellation stops and what has already taken effect. Report the
  observed outcome accurately. A timeout alone does not establish failure.

## 5. Bound work and concurrency

Choose a representative workload from project requirements or measurements.
Identify which input dimensions can grow independently. For each important
path, estimate the work per item, peak retained memory and external calls.

- Check nested loops and repeated calls for accidental multiplication of work.
  Compare operation counts as input grows. Include empty, typical and broad
  results in measurements.
- Bound queues, concurrent work and retries where load can outpace capacity.
  Decide what callers observe when a limit is reached.
- Keep blocking work away from latency-sensitive execution paths. Define how
  late results are discarded or reconciled when a newer request supersedes them.
- Make shared-state ownership explicit. Document the order of conflicting
  operations and how shutdown releases resources and handles unfinished work.
- Measure before and after performance-sensitive changes under comparable
  conditions. Report the workload, environment, units and excluded costs.

## 6. Divide work at stable boundaries

When delegating, give each contributor an independently verifiable outcome.
Agree on shared contracts before parallel implementation. Assign one owner to
each shared interface and one owner to integration. Sequence tasks when one
depends on a decision another contributor has yet to make.

Include the following in a work assignment.

| Item | What to provide |
| --- | --- |
| Outcome | A caller-visible example of success and a relevant failure |
| Invariant | What must remain true even if the operation is interrupted |
| Scope | Owned components, dependencies, exclusions and shared areas requiring coordination |
| Contract | Inputs, outputs, failure semantics and compatibility constraints |
| Verification | Tests or observations that would disprove the proposed solution |
| Handoff | Changed interfaces, evidence, remaining risks and integration steps |

The integrating contributor checks the combined behavior across boundaries.
Passing isolated tests cannot establish that contributors interpreted a shared
contract consistently.

## 7. Verify the guarantees

Choose evidence that can expose the failure the design is meant to prevent.

| Change | Useful verification |
| --- | --- |
| Calculation or rule | Boundary values, invalid inputs and properties that hold across many examples |
| Shared interface | Existing caller behavior and compatibility tests on both sides |
| Representation conversion | Round trips with ambiguous, unknown and malformed input |
| Stateful operation | Failure before and after each significant effect, followed by recovery and retry |
| Concurrent operation | Controlled interleavings, cancellation, stale results and cleanup |
| Performance-sensitive path | Work growth and comparable measurements on representative inputs |
| Cross-component workflow | A complete success path and a failure visible to the original caller |

For a bug fix, reproduce the failure and retain a regression test where
practical. Use controlled dependencies to trigger rare failures and exercise
real integrations where their behavior matters.

### Final review

- Can a reviewer locate each changed rule and identify every caller it affects?
- Do the implementation and tests agree on success, failure and partial completion?
- Are new dependencies, abstractions and compatibility costs justified by the task?
- Does the combined change preserve unrelated behavior and data?
- Have the project's required checks run? Report the evidence, any unverified
  assumptions and remaining risks.
