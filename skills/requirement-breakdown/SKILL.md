---
name: requirement-breakdown
description: Break a project requirement into small, testable development tasks with clear scope, dependencies, and acceptance criteria. Use when the user asks to analyze requirements, decompose a feature or project, define implementation stages, create a development checklist, or prepare tasks for an engineer or coding agent. Do not use for detailed code implementation or document-only summarization.
---

# Requirement Breakdown

## Purpose

Transform a project requirement into a structured set of small, testable development tasks.

The result should help a developer or coding agent implement the requirement incrementally without introducing unrelated changes.

## When to Use

Use this skill when the user asks to:

* analyze a product or software requirement;
* break a feature into development tasks;
* divide a project into implementation stages;
* create a task list for an engineer or coding agent;
* define acceptance criteria;
* identify missing or ambiguous requirements;
* turn a broad idea into a verifiable development plan.

Do not use this skill when:

* the user primarily wants a summary of documents;
* the user asks for complete implementation code;
* the task is only debugging one isolated code error;
* the requirement is already decomposed and the user needs a detailed technical implementation plan.

## Required Inputs

Before producing the breakdown, identify the available inputs:

1. the user's current requirement;
2. any selected project documents;
3. the current workspace instructions;
4. known technical or product constraints;
5. the current implementation status, when provided.

Do not assume access to files, source code, services, or requirements that are not included in the current context.

## Workflow

### Step 1: Identify the Goal

State the primary outcome the user wants.

The goal should describe the intended result rather than the implementation details.

When the request contains multiple goals, separate them before decomposing the work.

### Step 2: Extract Known Requirements

Identify explicit requirements from the supplied context.

Classify them when applicable as:

* functional requirements;
* permission or access-control requirements;
* data requirements;
* interface requirements;
* validation requirements;
* security requirements;
* testing requirements;
* operational constraints.

Do not silently convert assumptions into requirements.

### Step 3: Identify Assumptions and Open Questions

Separate the following categories:

* **Known fact**: explicitly stated in the supplied context;
* **Assumption**: a reasonable interpretation that has not been confirmed;
* **Open question**: information required before implementation can be finalized.

When missing information does not block an initial minimal implementation, state the assumption and continue.

When missing information would substantially change the architecture or behavior, list it as a blocking question.

### Step 4: Define Technical Modules

Group the requirement into small technical responsibilities.

Possible modules may include:

* data model;
* configuration;
* service layer;
* authorization;
* file handling;
* user interface;
* external integration;
* error handling;
* automated tests;
* documentation.

Only include modules that are supported by the requirement.

Do not add complex infrastructure merely because it is commonly used in similar systems.

### Step 5: Create an Implementation Sequence

Arrange tasks in dependency order.

Each task should:

1. have one clear responsibility;
2. be small enough to implement and review independently;
3. identify its inputs;
4. identify its expected output;
5. define a verification method;
6. avoid unrelated refactoring;
7. preserve existing behavior unless a change is explicitly required.

Prefer the smallest verifiable implementation before optional enhancements.

### Step 6: Define Acceptance Criteria

For every implementation stage, provide observable acceptance criteria.

Acceptance criteria should describe what can be verified through:

* a unit test;
* an integration test;
* a permission test;
* a manual interface check;
* a compile or static validation step;
* a concrete expected output.

Avoid acceptance criteria such as:

* works correctly;
* is user friendly;
* has good performance;
* handles all errors.

Replace them with specific and testable conditions.

### Step 7: Review Scope and Dependencies

Before finalizing the response, verify that:

* every task contributes to the stated goal;
* task dependencies are explicit;
* optional work is separated from MVP work;
* no unrequested feature has been introduced;
* permissions and data isolation are considered when relevant;
* testing is included rather than deferred to the end;
* assumptions and open questions remain visible.

## Output Format

Use the following structure.

### 1. Goal

Describe the intended project or feature outcome.

### 2. Known Requirements

List requirements explicitly supported by the current context.

### 3. Assumptions and Open Questions

Separate assumptions from unresolved or blocking questions.

### 4. Technical Modules

Describe the responsibilities that need to be implemented.

### 5. Implementation Stages

For each stage, provide:

* **Objective**
* **Inputs**
* **Changes**
* **Expected Output**
* **Dependencies**
* **Tests**
* **Acceptance Criteria**

### 6. MVP Boundary

State what is included in the first implementation and what is intentionally excluded.

### 7. Final Verification

Provide the commands, automated tests, or manual checks needed to verify the completed requirement.

## Task Granularity

Prefer tasks that can be completed and verified independently.

A task is probably too large when it:

* changes multiple unrelated modules;
* combines data modeling, services, pages, and deployment in one step;
* cannot be tested before later stages are finished;
* includes several optional features;
* requires the developer to make major unstated design decisions.

A task is probably too small when it:

* only renames a local variable;
* separates changes that must always be implemented together;
* creates excessive procedural overhead without improving verification.

## Constraints

Always follow these rules:

* Base the breakdown only on the supplied context.
* Clearly distinguish facts from assumptions.
* Do not invent APIs, database tables, files, or product behavior.
* Preserve existing features unless the requirement explicitly changes them.
* Keep MVP tasks separate from future enhancements.
* Prefer simple architecture over speculative extensibility.
* Include permission and data-isolation checks when the project is multi-user.
* Include failure handling for external services when relevant.
* Include tests alongside each implementation stage.
* Do not generate implementation code unless the user explicitly requests it.

## Failure Handling

### Insufficient Requirement

When the requirement is too vague:

1. summarize what is currently known;
2. list the missing decisions;
3. provide only the stages that can be safely inferred;
4. avoid inventing the remaining design.

### Conflicting Requirements

When supplied documents or instructions conflict:

1. identify the conflicting statements;
2. do not silently choose one;
3. explain which implementation decisions depend on resolving the conflict;
4. propose the smallest safe interim assumption when appropriate.

### Existing Implementation Is Unknown

When the current project status is unavailable:

1. do not assume the repository structure;
2. begin with a repository and dependency inspection stage;
3. require verification before modifying business code.

### External Service Is Unavailable

When the requirement depends on an external service:

1. separate local implementation from live-service validation;
2. use mocks or fake clients for automated tests;
3. mark live integration as pending rather than blocking unrelated work;
4. do not weaken error handling to make the integration appear successful.

## Example

### User Request

Add a shared system prompt to each workspace. Owners can edit it, while members can only view it.

### Expected Breakdown

#### 1. Goal

Provide one shared system prompt per workspace with role-based read and write access.

#### 2. Known Requirements

* Each workspace has at most one shared system prompt.
* Owners can create, edit, and clear the prompt.
* Members can view the prompt.
* Non-members cannot access it.

#### 3. Technical Modules

* System prompt data model
* Permission-aware service layer
* Workspace page interface
* Automated permission tests

#### 4. Implementation Stages

##### Stage 1: Data Model

* **Objective:** Store one prompt per workspace.
* **Inputs:** Workspace identifier and prompt content.
* **Changes:** Add a workspace system prompt model with a unique workspace relationship.
* **Expected Output:** A prompt can be stored and retrieved for one workspace.
* **Dependencies:** Existing workspace model.
* **Tests:** Model creation and uniqueness tests.
* **Acceptance Criteria:** A second prompt cannot be created for the same workspace.

##### Stage 2: Service Layer

* **Objective:** Enforce workspace membership and owner permissions.
* **Changes:** Add read, update, and clear operations.
* **Tests:** Owner, member, and non-member permission cases.
* **Acceptance Criteria:** Members can read but cannot modify; non-members cannot read or modify.

##### Stage 3: Interface

* **Objective:** Allow owners to edit and members to view the shared prompt.
* **Tests:** Manual owner and member interface checks.
* **Acceptance Criteria:** Edit controls are not shown to members, and service-level authorization remains enforced.

#### 5. MVP Boundary

Included:

* one text prompt per workspace;
* owner editing;
* member read-only access;
* workspace isolation.

Excluded:

* prompt version history;
* templates;
* automatic prompt generation;
* audit logs.
