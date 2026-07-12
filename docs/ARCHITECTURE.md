# WorkBuddy Architecture

This document describes the implemented WorkBuddy MVP architecture and the persistence lifecycle connecting AI Conversations to saved Artifacts.

## Overall System Architecture

```mermaid
flowchart TB
    subgraph UI[User Interface]
        WP[Workspace Page]
        FP[Shared Files Page]
        SP[Shared System Prompt Page]
        AIP[AI Workspace Page]
        AP[Artifacts Page]
    end

    subgraph SERVICES[Permission-aware Service Layer]
        PERM[Every service call revalidates workspace membership and resource ownership]
        WS[Workspace Service]
        FS[File Service]
        SPS[System Prompt Service]
        CS[Chat Service]
        AS[Artifact Service]
    end

    subgraph CONTEXT[Context Engineering Layer]
        REQUEST[User Request]
        WCB[WorkspaceContextBuilder]
        ASSEMBLY[Prompt / Skills / Files Assembly]
        SHARED_PROMPT[Shared System Prompt]
        SKILL_LOAD[Progressive Skill Loading]
        SKILL_COMPILE[Section-aware Skill Compilation]
        FILES[Workspace Files]
    end

    subgraph CONTROL[Runtime Control Layer]
        TOKENS[Provider-independent Token Estimator]
        BUDGET[Component-level Context Budget]
        RESERVED[Reserved Output Budget]
        HARD_LIMIT[Hard Input Limit]
        DIAGNOSTICS[Budget Diagnostics]
        ALLOW{Within budget?}
        BLOCK[Block LLM Call]
    end

    subgraph MODEL[Model Layer]
        LLM[LLMService]
        API[OpenAI-compatible API]
    end

    subgraph DATA[Persistence Layer]
        ORM[SQLAlchemy 2.x]
        DB[(SQLite)]
        USER[User]
        WORKSPACE[Workspace]
        MEMBER[Membership]
        FILE[SharedFile]
        CONVERSATION[Conversation]
        MESSAGE[ChatMessage]
        ARTIFACT[Artifact]
    end

    WP --> WS
    FP --> FS
    SP --> SPS
    AIP --> CS
    AIP --> REQUEST
    AIP --> AS
    AP --> AS
    WS --> PERM
    FS --> PERM
    SPS --> PERM
    CS --> PERM
    AS --> PERM

    REQUEST --> PERM --> WCB --> ASSEMBLY
    SHARED_PROMPT --> ASSEMBLY
    SKILL_LOAD --> SKILL_COMPILE --> ASSEMBLY
    FILES --> ASSEMBLY
    ASSEMBLY --> TOKENS --> BUDGET
    ASSEMBLY -->|Context failure| FAILED
    RESERVED --> BUDGET
    HARD_LIMIT --> BUDGET
    BUDGET --> DIAGNOSTICS
    BUDGET --> ALLOW

    ALLOW -->|Yes| LLM --> API
    API -->|Success| SUCCESS[Assistant success Message]
    API -->|Failure| FAILED[Persist failed Assistant Message]
    SUCCESS --> CS --> CONVERSATION
    SUCCESS --> OPTIONAL[Optional Save as Artifact] --> AS --> ARTIFACT
    ALLOW -->|No| BLOCK --> BLOCKED[Persist blocked Assistant Message] --> CS

    WS --> ORM
    FS --> ORM
    SPS --> ORM
    CS --> ORM
    AS --> ORM
    ORM --> DB
    DB --- USER
    DB --- WORKSPACE
    DB --- MEMBER
    DB --- FILE
    DB --- CONVERSATION
    DB --- MESSAGE
    DB --- ARTIFACT
```

The Streamlit pages do not create persistence models directly. IDs supplied by a page—including `workspace_id`, `conversation_id`, `message_id`, and `artifact_id`—are untrusted. The service layer revalidates Workspace Membership and constrains resource queries by both Workspace and resource ID.

`st.session_state` contains ordinary integer identifiers, not ORM objects or database Sessions. During Generate, the page persists the user message first, builds Context once, and calls the LLM at most once. The Context Budget blocks oversized requests before provider construction; blocked and failed outcomes are persisted as assistant ChatMessages with safe status information.

## Conversation and Artifact Lifecycle

```mermaid
flowchart TB
    WORKSPACE[Workspace] --> CONVERSATION[Conversation]
    CONVERSATION --> USER_MESSAGE[Persist User Message]
    USER_MESSAGE --> CONTEXT[Build Context Once]
    CONTEXT --> BUDGET{Budget Check}
    CONTEXT -->|Build failure| FAILED[Assistant failed Message]

    BUDGET -->|Within budget| LLM[Call LLM at Most Once]
    LLM -->|Response| SUCCESS[Assistant success Message]
    LLM -->|Provider failure| FAILED
    BUDGET -->|Over budget| BLOCKED[Assistant blocked Message]

    SUCCESS --> SAVE_AVAILABLE[Save as Artifact Available]
    BLOCKED --> NO_BLOCKED_ARTIFACT[No Artifact Action]
    FAILED --> NO_FAILED_ARTIFACT[No Artifact Action]

    SAVE_AVAILABLE --> MESSAGE_ID[Assistant Message ID]
    MESSAGE_ID --> ARTIFACT_SERVICE[Artifact Service]
    ARTIFACT_SERVICE --> MEMBER_CHECK[Workspace Membership Validation]
    MEMBER_CHECK --> SOURCE_CHECK[Message / Conversation / Workspace Validation]
    SOURCE_CHECK --> DB_CONTENT[Read Assistant Content from Database]
    DB_CONTENT --> ARTIFACT[Create Workspace Artifact]

    DELETE_MESSAGE[Delete Source Message] --> KEEP_AFTER_MESSAGE[Artifact Remains]
    KEEP_AFTER_MESSAGE --> NULL_MESSAGE[source_message_id = NULL]

    DELETE_CONVERSATION[Delete Source Conversation] --> KEEP_AFTER_CONVERSATION[Artifact Remains]
    KEEP_AFTER_CONVERSATION --> NULL_CONVERSATION[source_conversation_id = NULL]

    DELETE_WORKSPACE[Delete Workspace] --> DELETE_ARTIFACT[Artifact Deleted]
```

Conversation history is the execution record: it preserves user turns plus assistant `success`, `blocked`, and `failed` outcomes in database order. An Artifact is a separate, user-selected result. Only a successful assistant message exposes the Save as Artifact action.

The page submits only the assistant Message ID, title, and type. Artifact Service rechecks membership, joins Message to Conversation, verifies the Conversation belongs to the Workspace, verifies the Message role, and reads Artifact content from the database. The page cannot provide or replace the saved content.

Artifacts deliberately outlive their chat sources. Deleting a source Message or Conversation sets the corresponding nullable source foreign key to `NULL`; the saved content remains readable. Deleting the owning Workspace cascades to its Artifacts.

## Security and Runtime Invariants

- Pages use services for database reads and writes; they do not hand-build SQL or persist ORM models directly.
- Workspace and resource identifiers from the browser or session state never establish authorization.
- Every protected service operation rechecks Workspace Membership from SQLite.
- Resource reads constrain `workspace_id` together with the requested resource ID.
- Streamlit session state stores current Conversation, selector, pending Message, and selected Artifact as integer IDs only.
- Context is assembled once per submitted user turn.
- The LLM is called no more than once per submitted user turn and is not called for an over-budget turn.
- Diagnostic and ChatMessage metadata contains safe counts and statuses, not API keys, complete prompts, file bodies, assembled messages, or tracebacks.
- Conversation records describe execution history; Artifacts are independent durable outcomes selected by a user.

## Deliberate MVP Boundaries

The implemented architecture does not include LangChain, LangGraph, MCP, a vector database, an autonomous Agent loop, an Activity Log, real-time collaborative editing, Artifact version control, production authentication, Docker, or Redis.
