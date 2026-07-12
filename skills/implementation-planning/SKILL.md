---
name: implementation-planning
description: Create a dependency-aware technical implementation plan with clear scope, inputs, outputs, tests, risks, and acceptance checks. Use when the user already knows what feature or system should be built and asks how to implement it incrementally in an existing or new codebase. Do not use for initial requirement discovery, complete code generation, or document-only summarization.
---

# Implementation Planning

## Purpose

Transform an agreed requirement or task breakdown into a practical, dependency-aware technical implementation plan.

The plan should help a developer or coding agent make small, reviewable changes while preserving existing behavior and validating every stage.

## When to Use

Use this skill when the user asks to:

* create a step-by-step technical implementation plan;
* decide which module should be implemented first;
* convert requirements into repository changes;
* prepare tasks for Codex or another coding agent;
* plan an incremental feature integration;
* define tests and acceptance checks for each development stage;
* identify implementation risks and dependencies;
* continue development from an existing project state.

Do not use this skill when:

* the requirement is still unclear and needs initial decomposition;
* the user only wants a document summary;
* the user asks for immediate complete code;
* the task is a single isolated command or trivial fix;
* the repository state is unknown and the user expects exact file-level instructions without first inspecting it.

## Required Inputs

Before creating the plan, identify the available inputs:

1. the agreed requirement or task breakdown;
2. the current repository structure;
3. existing implemented features;
4. relevant service, model, page, and test conventions;
5. technical constraints;
6. permission and data-isolation rules;
7. external service dependencies;
8. the expected MVP boundary;
9. known unfinished or pending integrations.

Do not invent repository files, APIs, models, dependencies, or implemented behavior that are not supported by the current context.

## Workflow

### Step 1: Confirm the Current State

Summarize what already exists.

Identify:

* completed stages;
* existing modules that can be reused;
* current tests;
* pending integrations;
* known limitations;
* uncommitted changes;
* external blockers.

Do not plan work that has already been completed.

When the repository state is unavailable, begin the plan with an inspection stage.

### Step 2: Define the Implementation Scope

State what the current implementation stage will include.

Also state what is intentionally excluded.

Separate:

* required MVP work;
* optional enhancement;
* future extension;
* external validation that may remain pending.

Avoid expanding the scope merely because a feature could be useful.

### Step 3: Identify Technical Responsibilities

Map the requirement to concrete responsibilities, such as:

* configuration;
* domain data structures;
* parser or loader;
* service layer;
* authorization;
* context assembly;
* external API integration;
* user interface;
* exception handling;
* automated tests;
* manual acceptance checks;
* documentation.

Each responsibility should have one clear owner module.

Avoid duplicating the same business rule across the page, service, and data layer.

### Step 4: Identify Dependencies

Determine which work must happen before other work.

Examples:

* configuration before service initialization;
* data structures before registry logic;
* registry before context assembly;
* context assembly before page integration;
* Fake Client tests before live API validation;
* service-level authorization before interface controls.

Represent dependencies explicitly.

Do not order tasks only by file name or user-interface appearance.

### Step 5: Define Public Interfaces

Before implementation, define the smallest stable interface needed by the next layer.

For each public interface, state:

* caller;
* inputs;
* outputs;
* expected exceptions;
* side effects;
* dependencies;
* what the interface must not know about.

Prefer narrow interfaces.

For example:

```python
service.generate_text(messages) -> str
```

is preferable to exposing raw SDK response objects.

### Step 6: Create Incremental Implementation Stages

Break the work into small stages.

Each stage should:

1. have one primary objective;
2. modify a limited set of related files;
3. produce a usable intermediate result;
4. include automated tests;
5. define manual checks when needed;
6. preserve previous tests;
7. be independently reviewable;
8. end with a clear acceptance decision.

Do not combine model, service, page, migration, external integration, and documentation changes in one stage unless they cannot be separated safely.

### Step 7: Plan Automated Tests

For every stage, identify:

* unit tests;
* integration tests;
* permission tests;
* isolation tests;
* error-path tests;
* regression tests;
* compile or static checks.

Prefer Fake Clients, temporary storage, and dependency injection over real network calls.

Automated tests must not depend on:

* paid APIs;
* unstable external services;
* real user credentials;
* mutable shared production data.

### Step 8: Plan Live Integration Separately

When an external service is involved, separate:

```text
local implementation
+
offline automated validation
+
live integration validation
```

A temporary external outage should not block unrelated local development.

Mark live validation as pending when:

* the service is unavailable;
* the free model route is unstable;
* credentials are not configured;
* network access is restricted.

Do not weaken local tests or exception handling to hide an external failure.

### Step 9: Define Acceptance Criteria

Every stage must have observable acceptance criteria.

Good acceptance criteria include:

* a specific test file passes;
* the complete test suite has no regression;
* an unauthorized user receives a defined exception;
* a registry returns items in stable order;
* a selected file from another workspace is rejected;
* a generated message structure matches an expected value;
* an environment file is excluded from Git;
* the page displays a controlled error instead of a traceback.

Avoid vague criteria such as:

* the feature works;
* the code is clean;
* the response is good;
* the interface is easy to use.

### Step 10: Define Commit Boundaries

When appropriate, recommend a commit after each independently verified stage.

Each commit should:

* contain one coherent change;
* include its tests;
* avoid unrelated formatting or refactoring;
* exclude secrets and local environment files;
* leave the project in a passing state.

Do not recommend committing when tests are failing because of local implementation defects.

An external live integration may remain pending if the local implementation and offline tests are complete.

### Step 11: Review the Full Plan

Before finalizing, verify that:

* the sequence follows real dependencies;
* every stage has tests;
* existing functionality is preserved;
* permissions are enforced in the service layer;
* user-interface restrictions are not the only security boundary;
* data isolation is tested;
* external service work is separated from local logic;
* secret handling is explicit;
* MVP and future work are separated;
* no unnecessary abstraction has been introduced.

## Output Format

Use the following structure.

### 1. Current State

Summarize the relevant implemented features, tests, pending work, and blockers.

### 2. Implementation Goal

State the outcome of the current development stage.

### 3. Scope

#### Included

List the required work.

#### Excluded

List deferred or intentionally unsupported work.

### 4. Architecture and Responsibilities

For each module, state:

* responsibility;
* inputs;
* outputs;
* dependencies;
* prohibited responsibilities.

### 5. Dependency Order

Show the implementation order and explain why each dependency exists.

### 6. Implementation Stages

For every stage provide:

* **Objective**
* **Files or Modules**
* **Inputs**
* **Changes**
* **Public Interface**
* **Expected Output**
* **Dependencies**
* **Automated Tests**
* **Manual Checks**
* **Acceptance Criteria**
* **Commit Boundary**

### 7. Error and Security Handling

Cover relevant items such as:

* configuration errors;
* invalid input;
* permission denial;
* cross-workspace access;
* malformed files;
* external API failure;
* secret exposure;
* empty model responses.

### 8. Final Verification

List the final commands and manual scenarios required before the feature is considered complete.

### 9. Pending External Validation

State any external validation that may remain pending without blocking the local implementation.

### 10. Future Enhancements

List optional improvements separately from the MVP.

## Planning Principles

Always apply these principles:

* Inspect before modifying.
* Reuse existing project conventions.
* Define interfaces before page integration.
* Keep pages thin.
* Keep business rules in services.
* Enforce permissions at the service layer.
* Use dependency injection for external clients.
* Prefer deterministic offline tests.
* Separate live integration from automated testing.
* Make one coherent change at a time.
* Avoid speculative abstractions.
* Do not create infrastructure before a real requirement needs it.
* Preserve existing tests and behavior.
* Keep secrets out of source code and Git.
* Do not claim a live integration passed when it was not successfully verified.

## Task Granularity

A good implementation stage usually:

* changes one related responsibility;
* can be tested independently;
* has a clear public output;
* does not require later stages to verify its basic correctness;
* can be safely committed after validation.

A stage is probably too large when it:

* modifies unrelated subsystems;
* combines configuration, persistence, UI, and deployment;
* requires many unstated design choices;
* cannot be reviewed without understanding several future stages;
* has no intermediate acceptance check.

A stage is probably too small when it:

* creates a single constant with no usable behavior;
* separates code that must always be tested together;
* adds procedural overhead without reducing risk.

## Failure Handling

### Repository State Is Unknown

When the repository has not been inspected:

1. begin with Git status and directory inspection;
2. identify existing conventions;
3. inspect relevant services and tests;
4. do not prescribe exact modifications before this inspection.

### Existing Work Is Uncommitted

When relevant files contain uncommitted changes:

1. identify them;
2. avoid overwriting them;
3. distinguish prior work from the current stage;
4. recommend a clean commit boundary before unrelated development.

### Requirement and Current Architecture Conflict

When the requirement does not fit the current architecture:

1. explain the mismatch;
2. identify the smallest safe adaptation;
3. avoid rewriting the entire project;
4. separate required refactoring from optional improvement.

### External Service Is Unavailable

When a model or API cannot be reached:

1. validate local configuration loading;
2. validate the service with a Fake Client;
3. test error conversion;
4. mark live integration as pending;
5. continue unrelated local development;
6. avoid changing correct service code solely because the provider route is temporarily unavailable.

### Test Regression

When the complete test suite fails:

1. identify whether the failure is new or pre-existing;
2. do not proceed to commit until new regressions are resolved;
3. avoid weakening existing tests without a justified behavior change;
4. report incomplete verification honestly.

## Example

### User Request

Implement a standard Agent Skills loading system for an existing Workspace application.

### Expected Plan

#### 1. Current State

* Workspace membership and permissions are implemented.
* Shared files and system prompts are implemented.
* A provider-agnostic LLM service exists.
* The project does not yet load filesystem-based Skills.

#### 2. Implementation Goal

Load standard `skills/*/SKILL.md` packages and expose validated Skill metadata and instructions to later context-building code.

#### 3. Scope

Included:

* three instruction-only Skill packages;
* YAML frontmatter parsing;
* directory-name validation;
* registry listing and lookup;
* offline tests.

Excluded:

* Skill scripts;
* Tool Calling;
* automatic Skill execution;
* database-backed Skills;
* Workspace-specific Skill editing;
* LLM automatic Skill selection.

#### 4. Dependency Order

```text
SKILL.md files
→ Frontmatter parser
→ Skill definition validation
→ Registry
→ ContextBuilder integration
```

#### 5. Implementation Stages

##### Stage 1: Skill Package Files

* **Objective:** Create three valid instruction-only Skill packages.
* **Files:** `skills/*/SKILL.md`
* **Expected Output:** Every package contains valid `name`, `description`, and Markdown instructions.
* **Automated Tests:** File discovery and basic structure checks.
* **Acceptance Criteria:** Directory name and frontmatter name match.

##### Stage 2: Skill Parser

* **Objective:** Parse frontmatter and Markdown content.
* **Public Interface:** `load_skill(path) -> SkillDefinition`
* **Dependencies:** Valid Skill package files.
* **Automated Tests:** Valid, missing, malformed, and empty frontmatter cases.
* **Acceptance Criteria:** Parser never silently accepts malformed definitions.

##### Stage 3: Registry

* **Objective:** Discover and query installed Skills.
* **Public Interface:** `list_skills()` and `get(name)`.
* **Automated Tests:** Stable order, duplicate names, unknown names.
* **Acceptance Criteria:** Duplicate and missing Skills produce defined exceptions.

##### Stage 4: Integration Preparation

* **Objective:** Expose Skill instructions in a form usable by `WorkspaceContextBuilder`.
* **Expected Output:** A selected Skill returns validated metadata and full Markdown instructions.
* **Acceptance Criteria:** No LLM, database, or Streamlit dependency is introduced.
