# Agentic AWS Chatbot + Atlas CLI — Implementation Plan

## Context

`D:\PROGRAMS\AgenticAWS` is a greenfield project (currently only `Agentic_AWS_Chatbot_Project_Guide.pdf` + this plan doc). The goal is a chat assistant that takes natural-language AWS requests, plans multi-step workflows, and executes them against a user's AWS account via LLM tool calling, with human approval gating destructive actions — **distributed two ways**: a hosted multi-tenant web app, and a standalone pip-installable terminal CLI branded **Atlas** that looks and feels like Claude Code's CLI.

Key decisions confirmed with the user:
- **LLM**: **gpt-oss-120b** (OpenAI's open-weight model), called via the **OpenAI Python SDK** pointed at **AWS Bedrock's Mantle endpoint** (`bedrock-mantle`), which speaks the OpenAI Chat Completions API natively — not Bedrock's Converse API, not a direct Anthropic or OpenAI API call. Model id on the wire: `openai.gpt-oss-120b`. Chosen for cost (~$0.15/$0.62 per MTok vs. Claude-tier pricing) while still being purpose-built for agentic tool-calling.
- **Bedrock auth for the LLM call specifically**: a **long-term Bedrock API key** (bearer token), generated once in the AWS console/CLI and stored as a config secret — not short-term keys minted per-session. This is a deliberate simplicity-over-rotation tradeoff the user chose; note it's the credential AWS itself flags as "for exploration," so revisit if this becomes a production concern.
- **Scope of first full pass**: all Core Features from the PDF (EC2, S3, RDS, Lambda, CloudWatch, IAM, Billing, ECS/EKS), phased to prove the architecture early. **Added beyond the original PDF list**: Elastic Beanstalk (§11.4.3) as the preferred managed-platform path for backend hosting, plus supporting EC2 networking tools (§11.4.2) — both driven by the "host my frontend and backend" CLI use case, not in the original brief.
- **Web AWS connection**: CloudFormation "Launch Stack" as primary onboarding (creates a least-privilege IAM role trusting the backend account via `sts:AssumeRole` + External ID), manual Role ARN entry as fallback. No Access Key/Secret.
- **Web backend stack**: FastAPI + PostgreSQL + Redis + Celery.
- **CLI ("Atlas")**: standalone (no dependency on the hosted backend), uses the user's own local AWS profiles/credentials for AWS tool calls (not CloudFormation/External-ID — that machinery solves a cross-account trust problem that doesn't exist for a local single-user process), pip package `atlas-aws`, command `atlas`, UX bar = looks/behaves like Claude Code's terminal CLI (streaming scrollback REPL, not a full-screen TUI).
- Security designed in from day one throughout: no root creds, STS temporary creds only (web) / local profile creds only (CLI) for AWS tool execution, encrypted storage of sensitive fields, least privilege, mandatory human approval before destructive actions in both apps.
- **Web login**: email/password (Credentials provider) **plus Google OAuth** as an alternative sign-in method — FastAPI remains the sole JWT issuer either way (§3A). CLI login is unaffected (local AWS profile + Bedrock API key, no user-account concept at all).
- **Credit/usage metering — web only**: the hosted web app tracks and enforces a per-user credit balance against LLM usage, priced in **paise** (1 credit = ₹0.01), converted from the known gpt-oss-120b USD token pricing via a fixed, manually-updated exchange-rate constant (§5A). MVP is track-and-block only — no payment/top-up integration yet; credits are granted via a signup bonus and manual admin adjustment. **This does not apply to the CLI** — Atlas users supply their own Bedrock API key and pay AWS directly, so there is nothing for the platform to meter there.

**Important architectural note carried through this whole document**: there are now **two separate credential types**, not one — (1) AWS credentials used to actually execute EC2/S3/RDS/etc. operations via boto3 (STS AssumeRole for web, local profile for CLI — unchanged from prior design), and (2) the **Bedrock API key**, a bearer token used *only* to authenticate the LLM call itself via the OpenAI SDK against Mantle. These are unrelated credentials serving unrelated purposes and are configured/stored separately everywhere below.

---

# Part A — Web App (Next.js + FastAPI)

## 1. Repo / Project Structure

```
D:\PROGRAMS\AgenticAWS\
├── packages\
│   └── agentic_core\        # shared Python engine — see Part B §11
├── apps\
│   ├── web\        # Next.js + React + Tailwind frontend (App Router)
│   ├── api\         # FastAPI backend — imports agentic_core
│   └── cli\         # Atlas CLI — imports agentic_core, see Part B §12
├── infra\
│   ├── cloudformation\iam-role-template.yaml   # web-only "Launch Stack" template
│   └── docker\docker-compose.yml (+ .override.yml dev, .test.yml w/ localstack profile)
├── scripts\         # publish_cfn_template, generate_secrets, seed_dev_db
└── docs\            # architecture.md, api.md, runbook.md (sandbox test checklist)
```

**apps/api/app/** layout: `db/models/` (SQLAlchemy models), `api/v1/` (routers: auth, connections, conversations, approvals, audit, admin), `core/` (security.py JWT, crypto.py Fernet field encryption, celery_app.py), `aws/` (thin adapter over `agentic_core` — `sts_service.py` builds `ToolContext` from Redis-cached AssumeRole creds; this is unrelated to the LLM's own credential), `agent/` (thin adapter wiring `agentic_core.agent.loop.run_agent_turn` to DB writes + SSE), `tasks/` (Celery tasks wrapping `agentic_core.waiters.poller.poll_until`), `schemas/` (pydantic DTOs), `tests/` (unit w/ moto, integration w/ localstack).

**apps/web/src/app/** routes: `(auth)/login|register`, `connections` + `connections/new`, `chat` + `chat/[conversationId]`, `approvals`, `audit`, `settings`.

**Docker Compose services**: `postgres`, `redis`, `backend` (uvicorn), `celery_worker`, `celery_beat` (Phase 3, approval-expiry sweeps), `frontend`. `localstack` only in the test compose file.

**Postgres provider — Supabase (production only)**: local dev and CI are unaffected — Docker Compose's plain `postgres` image stays exactly as-is. In production, `DATABASE_URL` points at a Supabase-hosted Postgres instance instead of RDS/self-hosted. **Only the Postgres database itself is used** — Supabase's own Auth, Storage, and Realtime products are explicitly not adopted: FastAPI + NextAuth already own authentication (§3A), and S3 already owns file storage (`PROJECT_UPLOADS_BUCKET`, §11.4.4). This is a deliberate scope boundary to avoid two overlapping auth/storage systems. Alembic migrations run against Supabase the same way they'd run against any Postgres connection string — no Supabase-specific migration tooling.

**Config**: `pydantic-settings` reads `DATABASE_URL`, `REDIS_URL`, `JWT_SECRET`, `APP_ENCRYPTION_KEY` (Fernet), `BACKEND_AWS_ACCOUNT_ID`, `CFN_TEMPLATE_URL`, `DEFAULT_ASSUME_ROLE_DURATION_SECONDS`, `APPROVAL_EXPIRY_MINUTES` (all unchanged — these govern AWS tool-execution credentials), plus the **LLM-specific settings**: `LLM_MODEL_ID` (default `openai.gpt-oss-120b`), `LLM_MANTLE_BASE_URL` (`https://bedrock-mantle.{region}.api.aws/v1`), `LLM_REGION`, and `BEDROCK_API_KEY` (the long-term Bedrock API key secret — treated like `JWT_SECRET`: never logged, loaded from a secrets manager in production), plus `PROJECT_UPLOADS_BUCKET` (§11.4.4 — the backend's own internal S3 bucket for staging uploaded project zips, distinct from any bucket the agent creates in a user's connected account). CFN template published to an S3 URL via `scripts/publish_cfn_template.ps1`. Plus **auth/credit settings (§3A, §5A)**: `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` (Google OAuth app credentials, secrets-manager in prod), `EXCHANGE_RATE_USD_INR` (fixed decimal constant, e.g. `87.00` — manually revised, not fetched live), `SIGNUP_BONUS_CREDITS` (paise granted to a new `users` row regardless of signup method).

## 2. Data Model (PostgreSQL, UUID PKs, Alembic migrations)

- **users** — id, email (unique), hashed_password (**nullable** — absent for Google-only accounts, §3A), full_name, role, is_active, auth_provider (local/google), google_sub (nullable, unique — Google's stable account id), credit_balance_paise (denormalized cache, kept in sync with `credit_ledger`, §5A)
- **aws_accounts** — id, user_id (fk), alias, aws_account_id (nullable until verified), `role_arn_encrypted`, `external_id_encrypted`, region_default, status (pending_setup/verified/error/revoked), created_via (cloudformation/manual), last_verified_at, last_error
- **conversations** — id, user_id (fk), aws_account_id (fk, nullable), title, status, summary (nullable, Phase 4 rolling memory)
- **messages** — id, conversation_id (fk), role (user/assistant/tool/system), content (jsonb — **OpenAI chat-message shape**: `content` text plus optional `tool_calls` array on assistant messages, `tool_call_id` on tool-result messages; see Part B §11.3 for why this differs from an Anthropic content-block shape), token_usage
- **tool_calls** — id, conversation_id, message_id, aws_account_id, tool_name, tool_input (jsonb), requires_approval (bool), status (proposed/awaiting_approval/approved/denied/executing/succeeded/failed/canceled), result, error, **`llm_tool_call_id`** (the OpenAI-style `call_...` id — renamed from `bedrock_tool_use_id`), celery_task_id
- **approvals** — id, tool_call_id (fk, unique), requested_by, status (pending/approved/denied/expired), decided_by, decided_at, reason, expires_at
- **audit_logs** — append-only: id, user_id, aws_account_id, tool_call_id (nullable), phase (requested/approved/denied/executed/failed), tool_name, request_params, result_summary, aws_request_id, ip_address, created_at
- **jobs** — Celery-backed long-running ops: id, tool_call_id, celery_task_id, job_type, status, progress, result, error
- **project_uploads** *(added for web `fs_tools` support, §11.4.4)* — id, conversation_id (fk), storage_bucket, storage_prefix, original_filename, size_bytes, status (uploading/processing/ready/error/expired), error_message, created_at, expires_at
- **credit_ledger** *(§5A, web-only)* — append-only, same pattern as `audit_logs`: id, user_id (fk), delta_paise (signed integer — positive for grants, negative for usage), reason (signup_bonus/llm_usage/manual_topup), message_id (fk, nullable — the message whose `token_usage` produced this deduction), balance_after_paise, created_at, created_by (nullable — admin user id for manual_topup, null for system-generated rows)

Phase 4 additions (not built early): `plans`/`plan_steps`; optional `pgvector` embeddings table for cross-conversation memory recall.

## 3. AWS Auth Subsystem (STS AssumeRole) — for AWS tool execution only

This section governs credentials for **executing** AWS operations (EC2/S3/RDS/etc.) — it has nothing to do with the LLM call, which is covered in §4.

One credential context here (simplified from earlier drafts now that the LLM has its own separate auth path):
- **Per-connection temporary credentials** — obtained via `sts:AssumeRole` into the user's AWS account, used for every actual EC2/S3/RDS/etc. boto3 call. The backend's own AWS credentials (production: ECS/EC2 task role; local dev: a dedicated low-privilege IAM user) are used only as the caller identity for that `sts:AssumeRole` call — they are never used to reach Bedrock/Mantle.

**Flow**:
1. `POST /api/v1/connections` — generates a per-connection External ID (`secrets.token_urlsafe(32)`), creates an `aws_accounts` row (`status=pending_setup`), returns a CloudFormation quick-create URL plus a manual-ARN fallback form.
2. **`infra/cloudformation/iam-role-template.yaml`** — parameters `ExternalId`, `TrustedAccountId`, `RoleName`. IAM Role trusting the backend account with `Condition: {StringEquals: {sts:ExternalId: <ExternalId>}}`. Permissions split into least-privilege managed policies per service: `EC2ManagementPolicy`, `S3ManagementPolicy`, `RDSManagementPolicy`, `LambdaManagementPolicy`, `CloudWatchReadPolicy`, `IAMReadOnlyPolicy` (list/audit only), `BillingReadPolicy`, `ECSEKSManagementPolicy` (in-cluster K8s actions documented as out of scope). Outputs: `RoleArn`, `ExternalId`, `AccountId`.
3. User pastes the resulting Role ARN → `POST /api/v1/connections/{id}/verify {role_arn}` — CFN and manual paths converge here.
4. **`aws/sts_service.py::verify_connection()`** — `sts.assume_role(...)`, then `sts.get_caller_identity()` + `ec2.describe_regions()` to confirm baseline access. Success → `status=verified`; failure → `status=error` + sanitized `last_error`, no silent retry.
5. **`STSCredentialCache`** — Redis-backed, Fernet-encrypted at rest, keyed by `aws_account_id`, refreshes near expiry. `get_boto3_client(service, aws_account_id, region)` is the entry point every tool call uses — internally this produces the `ToolContext` shape consumed by `agentic_core` (Part B §11.2).

**Encryption**: `core/crypto.py` wraps `cryptography.fernet.Fernet`; a SQLAlchemy `TypeDecorator` (`EncryptedString`) applies it to `role_arn`/`external_id` columns and the cached STS creds blob in Redis. The `BEDROCK_API_KEY` (§1, §4) is a separate secret, loaded from env/secrets-manager — it does not go through this AWS-tool-credential pipeline at all.

## 3A. User Authentication — Email/Password + Google OAuth

This governs **who is logged in** (the `users` row + session JWT) — entirely separate from both AWS tool-execution credentials (§3) and the Bedrock API key (§4). Adding Google as a second login method does not change how sessions or credits are tracked; it only changes how a `users` row first gets created and verified.

- **Design invariant carried over from the existing Credentials-provider setup (§7)**: FastAPI stays the **only** JWT issuer, for both login methods. NextAuth.js never mints the session token used to call the backend — it only orchestrates whichever login flow the user picked, then hands the result to FastAPI to get a real backend JWT back. This means `apps/api`'s auth/session code path is identical regardless of provider; nothing downstream (SSE auth, `me`, audit logs) needs to know which method a user signed in with.
- **Email/password (unchanged)**: `POST /api/v1/auth/register` + `/login` as already specified in §6.
- **Google OAuth (new)**: NextAuth's `GoogleProvider` (configured with `GOOGLE_CLIENT_ID`/`GOOGLE_CLIENT_SECRET`, §1) runs the actual OAuth handshake and verifies the id token itself — standard NextAuth behavior, no custom token verification needed on the frontend side. In NextAuth's `signIn`/`jwt` callback, the verified Google profile (`email`, `sub`, `name`) is forwarded to a new backend endpoint:
  - **`POST /api/v1/auth/google`** — body `{email, google_sub, full_name}`. Backend looks up `users` by `google_sub` first, then by `email` (to link an existing email/password account that later signs in with Google under the same address — sets `google_sub` on that row rather than creating a duplicate user). If no match, creates a new `users` row with `auth_provider=google`, `hashed_password=NULL`, and grants `SIGNUP_BONUS_CREDITS` via a `credit_ledger` insert (§5A) — the identical bonus a fresh email/password signup gets. Returns the same JWT shape `/login` returns.
  - NextAuth's `jwt` callback stores this backend JWT inside the NextAuth session token; `lib/api-client.ts` reads it from the session and attaches it to every FastAPI call exactly as it does today for Credentials-based logins (§7) — **no branching in the API client based on login method**.
- **Frontend**: `(auth)/login` gains a "Continue with Google" button (NextAuth's built-in `signIn("google")`) above/alongside the existing email/password form. No new page — same route.
- **Not in scope**: account unlinking, other OAuth providers, Google Workspace/organizational restrictions — flagged as a future enhancement only if requested.

## 4. LLM Tool-Calling / Agent Core (web adapter)

The actual LLM client, tool registry, and agent loop live in `agentic_core` (Part B §11) and are shared with the CLI. `apps/api`'s role is purely the adapter layer:

- **Model + auth**: `agentic_core.llm.client.MantleChatClient` wraps the `openai` Python SDK: `OpenAI(base_url=f"https://bedrock-mantle.{LLM_REGION}.api.aws/v1", api_key=BEDROCK_API_KEY)`, calling `client.chat.completions.create(model="openai.gpt-oss-120b", messages=[...], tools=[...], stream=True)`. This is a single long-term bearer-token credential — no boto3/SigV4 involved for this call, and no relation to `sts_service.py`'s AssumeRole credentials.
- **Approval policy**: any mutating call defaults to `requires_approval=True`; destructive ops (terminate/stop/delete/restore-overwrite) can never be downgraded — encoded as `always_approvable=False` on the shared `ToolSpec` (Part B §15), enforced identically by both apps.
- **`AgentEventSink` (web impl)**: writes `tool_calls`/`messages` rows and pushes onto a per-conversation Redis pub/sub channel that the SSE endpoint forwards from.
- **`ApprovalGate` (web impl)**: writes the `approvals` row (`pending`), emits SSE `approval_required`, awaits an `asyncio.Future` resolved when a decision arrives on the same Redis pub/sub channel (handles the decision landing on a different uvicorn worker than the one holding the paused turn).
- **Long-running ops**: `agentic_core.waiters.poller.poll_until` wrapped inside a Celery task; progress published to the same Redis channel.
- **Streaming**: SSE (`GET /api/v1/conversations/{id}/stream`), not WebSockets. Event types: `token`, `plan_update`, `tool_call_proposed`, `approval_required`, `job_progress`, `tool_result`, `done`, `error`. Internally, OpenAI's streamed `delta.content` fragments map to `token` events; `delta.tool_calls[].function.arguments` fragments are accumulated per tool-call index (see Part B §11.3 — this accumulation step is the one genuinely fiddly part of the OpenAI streaming contract) before being validated and turned into `tool_call_proposed`.
- **Multi-step plans**: the model's own iterative tool-calling loop is the planner+executor for MVP. Phase 4 can add an explicit upfront structured-plan mode for high-blast-radius requests.

## 5. Approval Workflow (web)

1. Model emits a tool call → backend creates `tool_calls` (`awaiting_approval`) + `approvals` (`pending`, `expires_at`) + `audit_logs` (`phase=requested`) → SSE `approval_required` with a human-readable summary.
2. Frontend renders `ApprovalInlineCard.tsx` inline in the chat, Approve/Deny (Deny optionally with a reason).
3. `POST /api/v1/approvals/{id}/decide` — **Approve**: execute (inline or Celery+`jobs`), `audit_logs phase=executed/failed`, resume agent loop with the tool result appended as an OpenAI `{"role": "tool", "tool_call_id": ..., "content": ...}` message. **Deny**: cancel, `audit_logs phase=denied`, synthetic error tool-result message fed back so the model can acknowledge and propose alternatives.
4. Expired approvals swept by Celery Beat (Phase 3+) → `expired`/`canceled`.

## 5A. Credit Metering (web-only)

Tracks and enforces LLM spend per user. Lives entirely in `apps/api`'s adapter layer — `agentic_core` stays unaware of billing, same reasoning as it staying unaware of DB/SSE/Celery (§4's "purely an adapter layer" framing extends to this too). **The CLI has no equivalent of any of this** — Atlas users authenticate their own Bedrock API key and pay AWS directly (§12.3), so there's no platform spend to meter.

- **Unit**: 1 credit = ₹0.01 (1 paisa). Chosen over a raw-token or flat-per-turn unit specifically so pricing stays proportional to actual cost (gpt-oss-120b's input/output tokens are priced asymmetrically — $0.15 vs $0.62 per MTok — a flat per-token or per-turn credit would distort that).
- **Cost computation**: after a turn completes and its `messages.token_usage` (prompt_tokens, completion_tokens) is known, compute `cost_usd = prompt_tokens * 0.15/1_000_000 + completion_tokens * 0.62/1_000_000`, convert `cost_paise = round(cost_usd * EXCHANGE_RATE_USD_INR * 100)`. `EXCHANGE_RATE_USD_INR` is a fixed settings constant (§1), manually revised — no live forex API dependency, so users see stable, predictable pricing rather than rates that drift turn to turn.
- **Ledger write**: in the same DB transaction as the message insert, write a `credit_ledger` row (`reason=llm_usage`, `delta_paise=-cost_paise`, `message_id`, `balance_after_paise`) and update `users.credit_balance_paise` by the same delta. Ledger is the source of truth; the column on `users` is a denormalized read cache kept consistent by always writing both in one transaction — same pattern already used for encrypted-field caching elsewhere in this doc, not a new idiom.
- **Enforcement**: before calling `agentic_core.run_agent_turn`, `apps/api`'s conversation-turn handler checks `users.credit_balance_paise > 0`. If not, it never calls the LLM — it emits SSE `error` with a user-facing "insufficient credits" message and stops, exactly like any other pre-flight validation failure. This check is a thin guard in the adapter layer, not a new interface on `AgentEventSink`/`ApprovalGate` — those Protocols (§11.5) are unchanged.
- **Signup bonus**: `SIGNUP_BONUS_CREDITS` (paise) granted via a `credit_ledger` row (`reason=signup_bonus`) at the end of both `/auth/register` and `/auth/google` (§3A) — identical for both login methods, so Google sign-in confers no pricing advantage or penalty.
- **Manual top-up (MVP — no Stripe yet)**: `POST /api/v1/admin/credits/grant {user_id, amount_paise, note}` (admin-role-only, §6) inserts a `reason=manual_topup` ledger row with `created_by` set to the acting admin. This is the entire "payment" story for MVP — a real checkout/Stripe flow is explicitly deferred, not designed here; when it lands later it plugs in as just another ledger-row-producing event, no schema change needed.
- **Frontend**: a credits balance badge in the app header (`GET /api/v1/users/me/credits`, §6), a low-balance warning banner below some threshold, and a blocked-state message in the chat UI when a turn is rejected for insufficient credits — mirrors how `ApprovalInlineCard`/error SSE events already render inline (§7).

## 6. Backend API Surface

- **Auth**: register, login, refresh, logout, me, `POST /auth/google` (§3A)
- **Credits** *(§5A)*: `GET /users/me/credits` (balance + recent ledger rows), `POST /admin/credits/grant` (admin-only manual top-up)
- **Connections**: `POST /connections` (init), `GET /connections[/:id]`, `POST /connections/:id/verify`, `PATCH /connections/:id`, `DELETE /connections/:id`
- **Conversations**: create, list/get, `POST /:id/messages`, `GET /:id/stream` (SSE), delete
- **Project uploads** *(§11.4.4)*: `POST /:id/project-uploads` (init, returns presigned S3 PUT URL), `POST /:id/project-uploads/:uploadId/complete`, `GET /:id/project-uploads/:uploadId` (poll status)
- **Approvals**: `GET ?status=pending`, `GET /:id`, `POST /:id/decide`
- **Audit**: `GET /audit-logs` (filterable), `GET /audit-logs/:id`
- **Admin/health**: `/healthz`, `/readyz`, `GET /admin/tools`

## 7. Frontend Structure

Next.js App Router pages: `(auth)/login|register`, `connections` + `connections/new` (CFN launch button + External ID display → paste-ARN form → live verify status), `chat` + `chat/[conversationId]`, `approvals`, `audit`, `settings`.

Key components: `ChatWindow`, `MessageBubble`, `ToolCallCard`, `ApprovalInlineCard`, `PlanChecklist`; `CfnLaunchButton`, `ManualArnForm`, `ConnectionStatusBadge`; `ProjectUploadCard` *(§11.4.4 — drag-and-drop zip upload, progress/processing/ready states)*; `AuditTable`, `AuditFilterBar`; `GoogleSignInButton` *(§3A — renders on `(auth)/login`, calls NextAuth's `signIn("google")`)*; `CreditsBadge` + `LowBalanceBanner` *(§5A — header balance display and warning banner, sourced from `GET /users/me/credits`)*; shared Radix+Tailwind primitives (shadcn/ui conventions). `lib/api-client.ts`, `lib/sse-client.ts`, NextAuth.js **Credentials provider and Google provider, both proxying to FastAPI for the actual session JWT** (§3A), `middleware.ts` for route protection, `@tanstack/react-query`, `react-hook-form` + `zod`. Tailwind status-color tokens (pending=amber, approved=green, denied=red, destructive=red-600, executing=blue, succeeded=emerald).

## 8. Web Phasing / Milestones

- **Phase 0 — Scaffolding**: monorepo skeleton, Docker Compose (5 services) healthy, `/healthz`, default Next.js page, first migration (`users` — including `auth_provider`/`google_sub`/`credit_balance_paise` columns from day one, and `credit_ledger`, §3A/§5A — cheaper to include now than migrate later). *Done: `docker compose up` → all healthy.*
- **Phase 1 — Core loop, one tool family**: auth (email/password **and** Google OAuth, §3A), signup bonus credit grant (§5A), `aws_accounts` + CFN template + connections UI, `sts_service` w/ Redis-cached creds, tools = `ec2_describe_instances` (read), `ec2_start_instances` (no approval), `ec2_stop_instances` (approval) — built directly inside `apps/api` for now, not yet extracted. gpt-oss-120b agent loop via the OpenAI SDK against Mantle, conversations/messages + SSE, approvals + decide + card, audit log writes, credit deduction on every completed turn + pre-flight balance check (§5A). *Done: register via email or Google → connect sandbox account via CFN or manual ARN → verify → chat "list/start/stop EC2" → approve → see streamed result + audit entry + credit balance decrease by the expected amount, verified against a real sandbox AWS account and a real Bedrock API key with gpt-oss-120b model access enabled.*
- **Phase 1.5 — Extract `agentic_core`** (see Part B §18 for detail): move the agent loop, the Mantle/OpenAI-SDK client, and tool registry/EC2 tools out of `apps/api` into `packages/agentic_core`; re-run the identical Phase 1 demo to confirm no behavior change. *Done: same demo passes, now routed through the shared package.*
- **Phase 1.6 — Atlas CLI skeleton** (see Part B §18). Does not block further web phases.
- **Phase 2 — Expand tools + async jobs**: S3 (bucket create, presigned upload/download), Lambda (deploy/invoke), CloudWatch (metrics/logs reads), EC2 run/reboot/terminate with a real Celery waiter. All added to `agentic_core.tools` (CLI gains them automatically). *Done: bucket+upload+presigned URL, deploy+invoke Lambda, query CloudWatch, launch EC2 instance w/ live progress — in both web and CLI.*
- **Phase 3 — RDS / IAM / Billing / ECS-EKS**: same pattern, added to `agentic_core.tools`. Approval-expiry Celery Beat added (web-only). *Done: each service has 2-3 tools with correct approval gating, in both web and CLI.*
- **Phase 4 — Advanced capabilities**: conversation memory, Terraform/CDK generation, cost-optimization + security-audit composite tools (transport-agnostic, land in `agentic_core`), multi-account UX polish (web), full audit-log UI w/ CSV export (web), admin dashboard (web); CLI gets a lighter "polish" pass (§18) plus PyPI publish.

## 9. Testing / Verification Strategy (web)

- **Unit**: `moto` mocks for all `agentic_core.tools.*` and `sts_service` (shared test suite runs from both apps' CI), documented caveat that moto's STS/IAM trust-policy fidelity is imperfect — re-verify in sandbox.
- **Integration**: optional `localstack` (test compose profile) for AssumeRole/trust-policy semantics.
- **Real sandbox AWS account**: end of Phase 1 and re-checked each later phase — deploy CFN template for real, run verify, follow `docs/runbook.md` checklist (t3.micro/free-tier, tag-for-cleanup, AWS Budget alarm).
- **CFN validation**: `cfn-lint` locally, `aws cloudformation validate-template`, actual sandbox deploy.
- **Deterministic agent tests**: `agentic_core.llm.client` behind a narrow `chat`/`chat_stream` interface so tests inject a `FakeLLMClient` with scripted tool-call/text sequences — exercises the agent loop's control flow with no real model call, no real Bedrock API key needed.
- **Real-model smoke test**: a non-CI `scripts/eval_agent_prompts.py` runs representative prompts against the real Mantle endpoint + gpt-oss-120b to catch tool-selection/parameter-extraction drift — requires a real `BEDROCK_API_KEY` with gpt-oss-120b access in the target region; document this as a one-time sandbox setup step in `docs/runbook.md`.
- **General stack**: `pytest` + `pytest-asyncio` + `httpx.AsyncClient`, disposable test Postgres w/ Alembic migrations, `freezegun`. Frontend: Playwright e2e, Vitest/RTL for components.

---

# Part B — Atlas CLI (pip-installable terminal agent)

## 10. Monorepo Restructuring — Shared Core Rationale

`apps/api`'s tool functions and agent loop are extraction points, not rewrites: `aws/tools/registry.py` and `agent/agent_loop.py` (originally Phase 1 "critical files") **become** `packages/agentic_core/agentic_core/tools/registry.py` and `packages/agentic_core/agentic_core/agent/loop.py`; `apps/api`'s own `aws/`/`agent/` shrink to thin adapters (Part A §4). No web data model, API surface, or Phase 1 milestone changes.

```
D:\PROGRAMS\AgenticAWS\
├── packages\agentic_core\      # shared, transport/storage/credential-agnostic
├── apps\
│   ├── web\
│   ├── api\        # imports agentic_core, adds DB/SSE/Celery glue
│   └── cli\        # imports agentic_core, adds terminal glue
├── infra\, scripts\, docs\
```

## 11. `packages/agentic_core/` — Shared Package

### 11.1 Layout

```
packages/agentic_core/
├── pyproject.toml                      # distribution name: atlas-agentic-core
├── agentic_core/
│   ├── interfaces.py                   # Protocols: AgentEventSink, ApprovalGate
│   ├── llm/
│   │   ├── client.py                   # MantleChatClient — openai SDK wrapper against bedrock-mantle
│   │   └── streaming.py                # accumulates OpenAI stream chunks (incl. per-index tool_call arg fragments) -> AgentEvent objects
│   ├── agent/
│   │   ├── types.py                    # AgentEvent variants, ToolCallProposal, ApprovalDecision
│   │   ├── loop.py                     # async def run_agent_turn(...)
│   │   └── prompts.py
│   ├── tools/
│   │   ├── base.py                     # ToolContext, ToolSpec, ToolResult
│   │   ├── registry.py                 # ToolRegistry, build_openai_tool_config()
│   │   ├── fs_tools.py                  # fs_glob / fs_read / fs_grep / fs_write — CLI-only registration, see §11.7
│   │   ├── ec2_tools.py / s3_tools.py / rds_tools.py / lambda_tools.py
│   │   ├── cloudwatch_tools.py / iam_tools.py / billing_tools.py / ecs_eks_tools.py
│   │   ├── elasticbeanstalk_tools.py     # eb_create_application / eb_deploy_from_directory / eb_create_environment / eb_deploy_version / eb_describe_environments / eb_describe_events / eb_terminate_environment / eb_delete_application — see §11.4.3
│   └── waiters/
│       └── poller.py                   # cancellable poll-until helper
└── tests/                              # moto-backed, shared by both apps' CI
```

### 11.2 The credential-agnostic seam: `ToolContext`

Unchanged by the LLM swap — this is purely about AWS tool execution. Every tool function has the shape `def ec2_stop_instances(ctx: ToolContext, params: Ec2StopInstancesInput) -> ToolResult`. `ToolContext` (`tools/base.py`) holds only:
- `client(service_name: str) -> botocore.client.BaseClient` — a factory, not a raw `boto3.Session`.
- `account_id: str | None`, `region: str`.

Tool modules import nothing from `boto3` session/credential machinery, and nothing from the LLM client either — only `botocore.client.BaseClient` as a type hint. Neither app passes a `boto3.Session` directly:
- `apps/api/app/aws/sts_service.py` builds `ToolContext` from Redis-cached AssumeRole creds.
- `apps/cli/src/atlas/credentials/resolver.py` builds it from a local profile + optional local AssumeRole (§13).

### 11.3 The LLM client: `MantleChatClient`

`agentic_core/llm/client.py` wraps the **`openai` Python package** (a normal dependency of `agentic_core`, alongside `boto3`), configured to hit AWS Bedrock's Mantle endpoint rather than OpenAI's own API:

```
OpenAI(
    base_url=f"https://bedrock-mantle.{region}.api.aws/v1",
    api_key=bedrock_api_key,   # the long-term Bedrock API key, not an OpenAI key
)
```

Model id on every call: `"openai.gpt-oss-120b"`. This is a deliberate, load-bearing choice: because Mantle speaks the OpenAI Chat Completions wire format, tool calls use **OpenAI's own function-calling schema** — `tools=[{"type": "function", "function": {"name", "description", "parameters"}}]` — rather than a translation into Bedrock's Converse `toolConfig` shape. `aws/tools/registry.py`'s `build_openai_tool_config()` produces this directly from each `ToolSpec`'s Pydantic `input_model.model_json_schema()`.

**Message shape difference (a real consequence, not just naming)**: OpenAI's Chat Completions message format is flatter than Anthropic's content-block format — `{"role": "assistant", "content": "...", "tool_calls": [{"id": "call_...", "function": {"name", "arguments"}}]}` for a model turn proposing tools, and `{"role": "tool", "tool_call_id": "call_...", "content": "..."}` for the result, rather than content blocks embedded inside a single message. `agentic_core/agent/types.py`'s internal `Message` type follows this OpenAI shape; the web app's `messages.content` jsonb column and the CLI's local sqlite `messages` table both store this shape (Part A §2, Part B §12.2).

**Streaming tool-call accumulation (the one genuinely fiddly mechanic)**: unlike a single already-complete JSON delta per tool use, OpenAI's streaming API delivers tool-call arguments as **incremental string fragments indexed by position in the `tool_calls` array** (`delta.tool_calls[0].function.arguments == '{"instance_i'`, next chunk `'d": "i-0123'`, etc.), which must be concatenated per index and only JSON-parsed once `finish_reason == "tool_calls"` closes out the turn. `llm/streaming.py` owns this accumulation so `agent/loop.py` never sees partial JSON.

### 11.4 Filesystem context tools: `fs_tools.py`, backed by a pluggable `ProjectFileSource`

Neither app could originally answer "deploy this project to AWS" — the tool registry is 100% boto3 AWS-API wrappers with no way to see what's in the user's project. This adds the missing piece, modeled on how Claude Code itself reads a codebase, but read/write-scoped for safety and — critically — **not hardcoded to local disk**, so both apps can eventually use it:

- **`fs_glob(pattern, root=".")`**, **`fs_read(path)`**, **`fs_grep(pattern, path_glob="**/*")`** — the model's window into the project: list matching files, read a file's contents (size-capped, binary-detected and skipped), regex-search across files with match context. All three are `requires_approval=False` — read-only, same reasoning as `ec2_describe_instances`.
- **`fs_write(path, content)`** — the one write-capable tool, deliberately narrow: only accepts paths matching a fixed **allowlist** of config-shaped filenames (`.env`, `.env.local`, `.env.production`, `config.json`, `public/config.json` — hard-coded, not user-extensible), rejects everything else including any source file, applies the same path-scoping as the read tools. `requires_approval=True`, ordinary tier — full content shown verbatim in the approval card. Exists to let the agent "wire up" a frontend to a freshly-deployed backend's URL without ever touching application source. **Explicit non-goal**: cannot add CORS middleware or any other source-level change — the agent narrates what to add instead of writing it.
- **Secret denylist**: `fs_read`/`fs_glob` refuse to return content matching a fixed denylist — `.env*`, `.git/**`, `node_modules/**`, `**/*.pem`, `**/*.key`, common credential filenames — because anything read here flows through the LLM API call and into audit logs. Hard-coded, not a user-configurable opt-out.
- **`ProjectFileSource` — the abstraction that makes this work for both apps**: `fs_tools.py`'s four functions don't touch `pathlib`/`open()` directly — they call through a small injected interface (`agentic_core/tools/project_source.py`): `list_files(pattern)`, `read_file(path)`, `write_file(path, content)`, `grep(pattern, path_glob)`. Path-scoping and the secret-denylist/write-allowlist live in this shared layer, so they apply identically no matter which concrete source backs them.
  - **`LocalFileSource(root: Path)`** — the CLI's implementation: the current working directory at REPL start (or an explicit `--project-dir`), reads/writes real local files directly. Always available in the CLI.
  - **`S3PrefixFileSource(bucket, prefix, s3_client)`** — the web app's implementation: reads/writes objects under `s3://{bucket}/{prefix}/...` in the backend's **own internal storage bucket** (a bucket the app owns for staging uploads — entirely separate from the user's connected AWS account being deployed to; see §11.4.4). Only present for a conversation once a project has actually been uploaded (§11.4.4) — before that, `fs_tools` simply isn't registered for that conversation.
  - **Left as an open seam, not built now**: a future `GitCloneFileSource` (clone a connected GitHub repo into the same interface) — the user explicitly chose to ship zip upload first and design this abstraction so Git can slot in later without touching `fs_tools.py`'s logic, the CLI, or any approval/denylist code at all.
- **How this actually enables "deploy this project"**: the model calls `fs_glob`/`fs_read` first to identify the project shape (a `Dockerfile`? `package.json`'s build script and output dir? a `requirements.txt` + entry point?), then proposes AWS actions using that context — e.g. `s3_upload_directory` for a static frontend build, `lambda_deploy_from_directory`/`eb_deploy_from_directory` for a backend (§11.4.1–§11.4.3) — each still gated by the same approval mechanism as any other mutating call. No shell/bash execution tool is introduced anywhere; packaging happens in Python inside the relevant AWS tool's own implementation.

#### 11.4.1 AWS action tools accept local paths, not just remote references

Two tools already planned for Phase 2 need a small input-shape addition to make the above work, with no new tool category:

- **`s3_upload_file` / `s3_upload_directory`** (Phase 2) — accepts a local file or directory path as input; reads bytes directly via Python's `open()`/`pathlib`, calls `s3.put_object`/`upload_file` per file. Still `requires_approval=True` (a real mutating write to the user's AWS account).
- **`s3_enable_static_hosting(bucket, index_document="index.html", error_document=None)`** (Phase 2) — the tool that actually answers "...and host it." Internally sequences three boto3 calls: `put_bucket_website` (sets the index/error documents), `put_public_access_block` (disables all four block-public-access settings on the bucket), and `put_bucket_policy` (attaches a public-read policy scoped to `s3:GetObject` on `bucket/*` only — never broader). Returns the resulting `http://{bucket}.s3-website-{region}.amazonaws.com` endpoint so the agent can report a working URL. **This is `always_approvable=False`, in the same hardened tier as terminate/delete/restore-overwrite** (§15) — it's a security-posture change (the bucket becomes genuinely public on the internet), not an ordinary data write, and the approval card must say so explicitly rather than a generic "configure bucket" summary — e.g. *"This will make every object in `my-frontend-bucket` publicly readable over HTTP. Anyone with the URL can view its contents. Continue?"*
- **`lambda_deploy_from_directory`** (Phase 2's Lambda tool, specified more precisely here) — accepts a local directory path, builds the deployment package **in-memory using Python's stdlib `zipfile`** (no shell-out to a `zip` binary), then calls `lambda.create_function`/`update_function_code` with the resulting bytes. `requires_approval=True`.
- **EC2 "deploy"** has no direct AWS API for "put my code on this box," so the realistic pattern — achievable with tools already in scope, still no shell-execution tool — is: agent reads the project via `fs_tools` → uploads an archive to S3 via `s3_upload_file` → launches the instance via `ec2_run_instances` with a `user_data` script parameter (authored by the model, informed by what it read) that pulls the archive from S3 and starts the app on boot. Fully specified in §11.4.2 below for the Node/Express case.

#### 11.4.2 Backend deployment path (MVP): EC2 + user_data — a Node/Express example

This is the chosen MVP backend-hosting story (an ECS Fargate + ALB + ECR + CodeBuild path is deliberately deferred — see the Phase 2 note below — it's a materially larger initiative, not an incremental add). Concretely, for "host my Express backend":

- **`ec2_run_instances`'s input model must expose `user_data: str`, `security_group_ids: list[str]`, and `tags: dict[str, str]`** — all native `RunInstances` fields; easy to omit if the Pydantic input model is scoped too narrowly, so calling this out explicitly. The model authors the `user_data` script itself, informed by what `fs_tools` found in the project (entry point, port, dependencies).
- **New tools: `ec2_create_security_group(vpc_id, name, description)` and `ec2_authorize_security_group_ingress(security_group_id, protocol, port, cidr)`** — needed because the original EC2 tool list (create/start/stop/restart/terminate instances) never included network configuration, and a backend is unreachable without an inbound rule permitting its port. Both `requires_approval=True`. `ec2_authorize_security_group_ingress` becomes `always_approvable=False` (hardened tier) specifically **when `cidr` is `0.0.0.0/0`** (open to the entire internet) — the same generalized rule as `s3_enable_static_hosting` (§15): *any tool call that exposes a resource to the public internet is hardened tier, regardless of which AWS service it's on.* A narrower CIDR (e.g. restricted to a specific IP range) stays ordinary tier.
- **Read-only helpers the model uses first**: `ec2_describe_vpcs`/`ec2_describe_subnets` (to find a subnet — MVP assumes a default VPC exists in the target region; accounts without one need manual subnet selection, documented as a known limitation, not solved now) and `ec2_describe_security_groups` (to check whether a suitable group already exists before creating a duplicate).
- **Resiliency is a prompt-engineering concern, not a new tool**: `agent/prompts.py`'s system prompt instructs the model that any `user_data` script starting a long-running process must register it with a supervisor (a `systemd` unit file is preferred over a bare `nohup`/`&` background launch) so the app restarts on crash and on instance reboot — otherwise a plain `node server.js &` dies the moment the SSH-less user_data shell exits.
- **Wiring the frontend to the backend**: once the instance is running and its public DNS/IP is known (from the `ec2_run_instances` result or a follow-up `ec2_describe_instances`), the agent uses `fs_write` (§11.4) to write that URL into the frontend's env/config file (e.g. `.env.production`'s `REACT_APP_API_URL`) — approval-gated, content shown verbatim before the user approves. If the frontend framework bakes env vars in at build time (e.g. Create React App), the agent must say so explicitly and prompt the user to rebuild before re-running `s3_upload_directory` — it cannot invoke the project's own build tooling itself (see §11.4.1 — no shell-execution tool exists).
- **CORS, custom domains, and TLS are explicitly out of scope for automatic handling**: CORS is a source-code change `fs_write`'s allowlist deliberately excludes (see §11.4); Route 53 + ACM for a custom domain add a service pair not covered by any tool in this plan. Both are narrated to the user as follow-up steps, never auto-applied.

#### 11.4.3 Backend deployment path (MVP, preferred when it fits): Elastic Beanstalk

Added specifically because it closes most of the "best practices" gap the raw EC2+`user_data` path (§11.4.2) admittedly has, without the scope of a full ECS Fargate/ALB/ECR/CodeBuild build-out: Elastic Beanstalk is AWS's managed PaaS — give it a source bundle for a supported platform (Node.js, Python, Docker, etc.) and it provisions the EC2 instances, load balancer, auto scaling, and health-check/auto-restart behavior for you. This means the resiliency problem flagged in §11.4.2 (a bare `node server.js &` dying when the shell exits) mostly disappears — EB's platform runtime handles process supervision itself.

New tool module `elasticbeanstalk_tools.py`:

- **`eb_create_application(name, description)`** — creates the logical Application container (one per project, reused across environments/versions). `requires_approval=True`, ordinary tier.
- **`eb_deploy_from_directory(application_name, version_label, directory)`** — the packaging tool, mirroring `lambda_deploy_from_directory`'s pattern exactly: zips the directory **in-memory via Python's stdlib `zipfile`** (still no shell-out), uploads it to the S3 location EB manages (`create_storage_location()`) or a specified bucket, then calls `create_application_version`. For Node.js specifically, this is where the model needs to have found (via `fs_tools`) either a `package.json` with a valid start script or a `Procfile` (`web: node server.js`) — EB's Node.js platform runtime uses whichever it finds. `requires_approval=True`.
- **`eb_create_environment(application_name, environment_name, version_label, platform, option_settings=None)`** — provisions the actual running environment (EC2 + ELB + Auto Scaling Group, all EB-managed). **`always_approvable=False`, hardened tier** — same generalized public-exposure rule as `s3_enable_static_hosting` and `ec2_authorize_security_group_ingress(0.0.0.0/0)` (§15): a standard web-server-tier EB environment is internet-facing by default, so *creating* one is the hardened action; approval copy should say so plainly (*"This creates a new publicly-reachable environment with its own load balancer and EC2 instances. Continue?"*).
- **`eb_deploy_version(environment_name, version_label)`** — redeploys an *existing* environment to a new version (`update_environment`). Ordinary tier, not hardened — the environment is already public from creation; this just ships new code to it.
- **`eb_describe_environments(application_name=None, environment_names=None)`** and **`eb_describe_events(environment_name, ...)`** — read-only, `requires_approval=False`; the model uses these to report environment health/URL back to the user and to surface deployment errors (a common EB failure mode: platform version mismatch, missing start command) without the user needing to open the AWS Console.
- **`eb_terminate_environment(environment_name)`** and **`eb_delete_application(application_name, terminate_env_by_force=False)`** — destructive, hardened tier, same as `ec2_terminate_instances`.
- **Wiring**: identical to §11.4.2 — once `eb_describe_environments` reports the environment's CNAME URL, `fs_write` injects it into the frontend's env file.
- **When to prefer this over §11.4.2's raw EC2 path**: EB when the project fits one of its supported managed platforms (this covers the common Node/Express case cleanly); fall back to EC2 + `user_data` for anything EB's platform model doesn't fit (unusual runtimes, multi-process daemons EB doesn't represent well, or infrastructure the user explicitly wants lower-level control over). System-prompt guidance in `agent/prompts.py` should state this preference order explicitly so the model doesn't default to the more manual, less-resilient path when a cleaner one is available.

#### 11.4.4 Web project uploads — how `S3PrefixFileSource` actually gets populated

The web app's half of the `ProjectFileSource` story (§11.4): a user uploads a zip of their project through the chat UI, and it becomes readable to `fs_tools` for that conversation.

- **Upload flow**: `POST /api/v1/conversations/{id}/project-uploads` creates a `project_uploads` row (`status=uploading`) and returns a presigned S3 PUT URL scoped to `s3://{PROJECT_UPLOADS_BUCKET}/{conversation_id}/{upload_id}/source.zip` — the browser uploads directly to S3, not proxied through FastAPI, same pattern as the S3-upload tool itself. `POST .../project-uploads/{upload_id}/complete` (called once the browser-side upload finishes) enqueues a Celery task; `GET .../project-uploads/{upload_id}` lets the frontend poll `uploading → processing → ready|error`.
- **`process_project_upload(upload_id)` Celery task** — downloads the zip to the worker's local disk, then **before extracting anything**: (a) a **Zip Slip check** — resolve every entry's target path and reject the whole upload if any entry would land outside the extraction root (`../`, absolute paths, symlink entries); (b) a **size check** — sum the zip's uncompressed entry sizes from its central directory and reject if over a fixed cap (e.g. 200 MB) before decompressing anything, to avoid a zip-bomb ever actually being expanded. Only after both pass does it extract, then re-upload the validated tree to `s3://{PROJECT_UPLOADS_BUCKET}/{conversation_id}/{upload_id}/extracted/...`, delete the local temp copy, and set `status=ready`. Any failure sets `status=error` with a sanitized `error_message` surfaced in the UI.
- **`PROJECT_UPLOADS_BUCKET` is the backend's own infrastructure bucket** — not the user's AWS account. It exists purely to stage uploaded project files for `fs_tools` to read; it has no relationship to whatever bucket the agent later creates in the user's account via `s3_enable_static_hosting`.
- **Cleanup**: an S3 lifecycle rule expires objects under this bucket after a fixed retention window (e.g. 7 days); a Celery Beat sweep marks the corresponding `project_uploads` rows `status=expired` on the same cadence, and deletes them immediately if the parent conversation is deleted.
- **`fs_tools` registration becomes conditional, not flatly CLI-only** (updates §11.7): the CLI always has a `LocalFileSource` (the REPL's CWD always exists); the web app only registers `fs_tools` for a given conversation once its `project_uploads` row reaches `status=ready`, backed by an `S3PrefixFileSource` pointed at the `extracted/` prefix. Before that, a "deploy my project" request in the web UI gets a normal text response asking the user to attach their project first — not a tool-call failure.
- **Frontend**: a new `ProjectUploadCard.tsx` component — drag-and-drop zone in the chat UI showing upload progress, then processing status, then a small file-tree summary once ready.

### 11.5 Agent loop and its two injected interfaces

Single async entry point, unchanged in shape from the original design — only the concrete client behind it changed:

```
async def run_agent_turn(messages, registry, ctx, model_id, llm: MantleChatClient, events: AgentEventSink, approvals: ApprovalGate) -> TurnResult
```

- **`AgentEventSink`**: `on_token(delta)`, `on_tool_call_proposed(call)`, `on_tool_result(result)`, `on_job_progress(job)`, `on_error(err)`, `on_done(turn)`.
  - Web: writes DB rows + pushes onto the per-conversation Redis pub/sub channel.
  - CLI: drives a `rich.live.Live` display directly (§16); only final messages/tool calls/audit rows persist to local SQLite.
- **`ApprovalGate`**: `async def request_approval(proposal: ToolCallProposal) -> ApprovalDecision`.
  - Web: writes `approvals` row, emits SSE, awaits an `asyncio.Future` resolved via the same Redis pub/sub channel (handles decision landing on a different worker).
  - CLI: `questionary`-based inline prompt that `await`s the user's keystroke.

Both are natural `async def` implementations of the same Protocol — this abstraction boundary is exactly why swapping the model backend (Claude/Converse → gpt-oss-120b/Mantle) required no change to either app's event/approval wiring, only to `agentic_core/llm/`.

### 11.6 `waiters/poller.py`

Unaffected by the LLM swap.

```
async def poll_until(describe_fn, acceptor, delay_seconds, max_attempts, cancel_check, on_progress=None) -> ToolResult
```

Deliberately reimplements the needed subset of botocore waiter semantics as an explicit loop, rather than calling botocore's blocking, non-cancellable `Waiter.wait()` — so a cancellation flag can be checked between polls (used differently by each app, §14).

### 11.7 What each app imports

Both `apps/api` and `apps/cli` import `run_agent_turn`, `ToolRegistry`, `MantleChatClient`, and `poll_until` from `agentic_core` and build a `ToolRegistry` from the same `tools/*_tools.py` modules — full EC2/S3/RDS/Lambda/CloudWatch/IAM/Billing/ECS-EKS/Elastic-Beanstalk coverage becomes available to the CLI the moment it exists in `agentic_core`, with zero CLI-specific tool code. Each app supplies its own `region` + `bedrock_api_key` to construct `MantleChatClient`, and its own `ToolContext` factory for AWS tool execution — the two are configured completely independently. **`fs_tools` (§11.4) is registered conditionally on a `ProjectFileSource` being available, not flatly CLI-only** — `apps/cli` always has one (`LocalFileSource`, backed by the REPL's CWD); `apps/api` registers it per-conversation only once that conversation's `project_uploads` row is `status=ready` (§11.4.4), backed by an `S3PrefixFileSource`.

## 12. `apps/cli` — Internal Structure

Distribution name `atlas-aws` (verify PyPI availability at actual publish time), command `atlas`, import name `atlas`.

```
apps/cli/
├── pyproject.toml                      # console_scripts: atlas = "atlas.cli:app"
├── src/atlas/
│   ├── __main__.py                     # `python -m atlas`
│   ├── cli.py                          # Typer app: `atlas`, `atlas chat` (default)
│   ├── commands/
│   │   ├── connect.py                  # atlas connect add|list|remove|test|use  (AWS tool-execution profiles)
│   │   ├── profiles.py                 # atlas profiles (lists ~/.aws profiles)
│   │   ├── llm.py                      # atlas llm set-key|show|test  (Bedrock API key / Mantle config — new)
│   │   ├── config.py                   # atlas config show|path|set
│   │   └── audit.py                    # atlas audit show|export
│   ├── repl/
│   │   ├── session.py                  # prompt_toolkit PromptSession (history, keybinds)
│   │   ├── slash_commands.py           # /help /clear /connection /model /history /exit
│   │   └── loop.py                     # input -> run_agent_turn() -> render
│   ├── rendering/
│   │   ├── console.py, streaming.py (Live-based incremental renderer), tool_cards.py, markdown.py
│   ├── approval/
│   │   └── prompt.py                   # questionary-based ApprovalGate implementation
│   ├── events/sink.py                  # AgentEventSink wiring events -> rendering
│   ├── credentials/resolver.py         # AWS profile/region/assume-role -> ToolContext (unrelated to the LLM key)
│   ├── storage/
│   │   ├── db.py (sqlite3 + PRAGMA user_version migrations), conversations.py, audit.py
│   └── config/settings.py              # tomlkit-based ~/.atlas/config.toml, incl. the new [llm] block
└── tests/
```

### 12.2 Library choices

| Concern | Library |
|---|---|
| Top-level CLI/subcommands | **Typer** (on Click) |
| REPL input, history, multiline | **prompt_toolkit** (`PromptSession`, `FileHistory`, `AutoSuggestFromHistory`, custom keybinds) |
| Rich terminal rendering | **rich** (`Console`, `Live`, `Markdown`, `Syntax`, `Panel`, `Status`, `Table`) |
| Interactive approval menu | **questionary** (built on prompt_toolkit — shares the same terminal driver as the REPL, no conflicting input stacks) |
| LLM API client | **`openai`** Python package, pointed at the Mantle `base_url` — same client used by `agentic_core` |
| Local storage | stdlib **`sqlite3`** + thin repository classes, schema versioned via `PRAGMA user_version` (not SQLAlchemy/Alembic — startup latency matters for Claude-Code-like snappiness) |
| Config file | **tomlkit** (read+write with comment/formatting preservation, same library Poetry uses) |

### 12.3 Config file

`~/.atlas/` (mirrors Claude Code's own `~/.claude` convention deliberately, over an XDG-correct `platformdirs` location):
```
~/.atlas/
├── config.toml       # AWS connections, LLM/Bedrock API key, default model/region, UX prefs
├── history           # prompt_toolkit FileHistory
├── atlas.db          # sqlite: conversations, messages, audit log, connection verify cache
└── logs/             # rotating debug log, off by default, --debug enables
```

```toml
default_connection = "sandbox"

[llm]
provider = "bedrock-mantle"
model    = "openai.gpt-oss-120b"
region   = "us-east-1"
api_key  = ""   # long-term Bedrock API key; can instead be supplied via ATLAS_BEDROCK_API_KEY env var

[connections.sandbox]
aws_profile      = "sandbox"
region           = "us-west-2"
assume_role_arn  = ""
mfa_serial       = ""
```

The `[llm]` block is entirely separate from `[connections.*]` — `[llm].api_key` authenticates the model call via Mantle; `[connections.*].aws_profile` authenticates AWS tool execution via boto3. A user could point these at different AWS accounts/regions with no conflict. `atlas llm set-key` prompts for and writes the API key (never printed back by `atlas config show`, which redacts it); `atlas llm test` sends a trivial no-tool completion to confirm the key + model + region combination is valid before the user starts a real session. As with `~/.aws/credentials`, this file lives in plaintext on the user's own machine (same trust model as the AWS CLI); recommend `chmod 600 ~/.atlas/config.toml` and document the `ATLAS_BEDROCK_API_KEY` env-var override for anyone who prefers not to persist it to disk.

## 13. Local Credential & "Connection" Model (AWS tool execution)

Unaffected by the LLM swap — this section is entirely about the credentials used to actually call EC2/S3/RDS/etc., which remain local AWS profiles.

A CLI **connection** = a named `[connections.<name>]` entry: `aws_profile` (from the user's own `~/.aws/credentials`/`~/.aws/config`), `region`, optional `assume_role_arn` (chaining into another role/account the user's own creds are trusted to assume, e.g. an AWS Organizations member account), optional `mfa_serial`. No External ID, no cross-account trust policy, no CloudFormation — that machinery solves "a hosted service must be trusted by *someone else's* account," which doesn't apply to a local process running as the account owner.

Commands:
- **`atlas profiles`** — lists profiles via `botocore.session.Session().available_profiles`.
- **`atlas connect add <name>`** — `questionary` wizard: pick profile, confirm region, optional assume-role ARN + MFA serial, then runs the same verification shape as the web app's `verify_connection()`: `boto3.Session(...)` → optional `sts.assume_role()` → `sts.get_caller_identity()` + `ec2.describe_regions()`. Writes to `config.toml` via `tomlkit`, caches verify result in `atlas.db`.
- **`atlas connect list`** — Rich table of connections + last-verified account id/timestamp.
- **`atlas connect use <name>`** — sets `default_connection`; also available in-REPL as `/connection <name>`.
- **`atlas connect remove|test <name>`**.

**Runtime resolution** (`credentials/resolver.py::build_tool_context`): builds the base session, optionally layers `sts.assume_role()` (prompting for a live MFA code via `questionary.text` if needed), wraps the result in the same `ToolContext` shape the web app produces from Redis-cached creds — `agentic_core` tool code cannot tell which source it came from. Resolved once at REPL startup or on `/connection` switch; on an expired-token error mid-session, the resolver transparently re-resolves once and retries, surfacing a small notice. This is entirely independent of the `[llm]` block's Bedrock API key, which is loaded once at startup and used unchanged for the whole session (long-term keys don't expire on the same cadence AssumeRole creds do).

## 14. Long-Running Operations Without Celery

Unaffected by the LLM swap. Because `poll_until` (§11.5) is an explicit cancel-checked loop rather than a call to botocore's blocking `Waiter.wait()`, each app drives it with its own concurrency model:

- **Web**: wrapped in a Celery task; `cancel_check` reads a Redis flag/task revocation state; `on_progress` publishes to the Redis pub/sub channel.
- **CLI**: runs as an `asyncio.Task` on the REPL's own event loop (each poll is a short blocking boto3 call at a 2–5s interval; `describe_fn` can be dispatched via `asyncio.to_thread` if needed to avoid stalling the spinner). A `rich.status.Status`/`Live`-driven spinner shows "Waiting for i-0123... to reach `running`… (12s)", updated each `on_progress` tick.
- **Ctrl-C**: REPL installs a `SIGINT` handler during an active `poll_until` that sets an `asyncio.Event` cancel flag instead of killing the process. `poll_until` returns a `ToolResult` marked `canceled_by_user=True`, explicitly noting the underlying AWS operation itself continues in the background (only the *waiting* was interrupted) — the agent narrates this accurately; an audit-log row records the cancellation.

## 15. Approval Workflow — Web vs CLI

| | Web | CLI |
|---|---|---|
| Persistence | `approvals` row, survives restart/disconnect | none beyond the post-decision audit-log row — one synchronous local turn |
| Signaling | SSE `approval_required`; decision via separate `POST /approvals/{id}/decide`, resolved via Redis pub/sub | inline `questionary.select`, same process/call stack |
| Expiry | Celery Beat sweep | not applicable — decide now or Ctrl-C the turn |
| "Always allow this tool" | out of scope for Phase 0-4 (future "trusted mode", never for hardened-destructive ops) | in-memory `set[str]`, session-scoped, cleared on exit; not persisted to `config.toml` unless explicitly requested |

Both implement the single `ApprovalGate.request_approval()` Protocol — web awaits a future resolved by an unrelated HTTP request (standard async-webhook-wait), CLI awaits real keyboard input (standard interactive-prompt await). Neither is forced into an unnatural shape.

**Destructive-action invariant, shared**: `ToolSpec` (in `agentic_core/tools/base.py`) carries both `requires_approval: bool` and `always_approvable: bool` (true for ordinary mutating ops like `ec2_stop_instances`, **false** for the hardened-destructive tier — terminate/delete/restore-overwrite). **Generalized public-exposure rule**: any tool call whose effect is to expose a resource to the public internet is also hardened tier, regardless of AWS service — `s3_enable_static_hosting` (makes a bucket publicly readable, §11.4.1), `ec2_authorize_security_group_ingress` when `cidr=0.0.0.0/0` (§11.4.2), and `eb_create_environment` (provisions a new internet-facing load balancer + instances by default, §11.4.3) all apply this rule. The CLI's "always allow this session" option only appears when `always_approvable=True`; hardened-destructive tools always re-prompt regardless of any session allowlist. This one shared registry field is exactly what a future web "trusted mode" would need too — not CLI-only logic.

## 16. Claude-Code-like Terminal UX Specifics

- **Streaming tokens**: `on_token(delta)` appends to a buffer (fed by the OpenAI stream's `delta.content` fragments, accumulated in `llm/streaming.py`); `rich.live.Live` renders it as lightly-styled plain text at a throttled refresh (e.g. ~80ms or every N chars) — full Markdown re-parsing per token is avoided. On turn/tool-pause completion, the buffer is re-rendered once in place as fully-parsed `rich.markdown.Markdown`.
- **Tool-call cards**: on tool-call completion (i.e. once the accumulated `arguments` fragments parse cleanly as JSON), render a compact line (`→ ec2_stop_instances(instance_id="i-0123abcd")`), same `Live` region gets a spinner suffix while executing (`… running`), then replaced in place with a result line (`✓ stopped (3.2s)` / `✗ failed: <summary>`) — one continuous card, no scrolling noise.
- **Approval prompt**: `questionary.select` directly under the tool card — `Approve`, `Approve — always allow "<tool>" this session` (only when `always_approvable=True`), `Deny` (opens a one-line reason prompt, fed back as a synthetic `{"role": "tool", ...}` error result, same semantics as web §5).
- **Slash commands**: `slash_commands.py` is a `dict[str, Callable]` dispatcher; input starting with `/` routes there (`/help`, `/clear`, `/connection <name>`, `/model [id]`, `/history`, `/exit`); everything else goes to `run_agent_turn`. `/model` in this architecture only ever targets `openai.gpt-oss-120b` via Mantle unless a future phase adds multi-model support.
- **Input history & multiline**: `prompt_toolkit.PromptSession(history=FileHistory(~/.atlas/history), auto_suggest=AutoSuggestFromHistory(), multiline=True)` with a custom keybinding so bare `Enter` submits while `Alt+Enter` inserts a literal newline.

## 17. Distribution & Packaging

`agentic_core` is published as its own small independent PyPI package (`atlas-agentic-core` — verify name availability at publish time) that `atlas-aws` depends on normally — **not vendored** — since it's also consumed in-repo by `apps/api` and keeping one source of truth prevents drift. Its dependencies now include both `boto3` (AWS tool execution) and `openai` (the Mantle-pointed LLM client) — no secrets/business logic live in the package itself, so a public package is still fine.

- **Local monorepo dev**: `uv` workspaces — `packages/agentic_core`, `apps/api`, `apps/cli` as workspace members, `apps/cli`'s dependency on `agentic-core` resolved to the in-repo path via `[tool.uv.sources]`, one shared lockfile. Plain-pip fallback: `pip install -e packages/agentic_core && pip install -e apps/cli` (core first).
- **At release**: bump and publish `atlas-agentic-core` to PyPI first, then switch `apps/cli`'s dependency from workspace-source to a normal version-pinned requirement, build/publish `atlas-aws`.

## 18. Updated Phasing — CLI Interleaved with Web Phases

- **Phase 0 (web, unchanged)** — no CLI work yet.
- **Phase 1 (web, unchanged)** — agent loop (gpt-oss-120b via OpenAI SDK/Mantle) + EC2 read/start(no-approval)/stop(approval) built directly inside `apps/api`, verified against a real sandbox account and a real Bedrock API key.
- **Phase 1.5 — Extract `agentic_core`**: move agent loop, `llm/client.py` (Mantle/OpenAI SDK wrapper), tool registry + EC2 tools into `packages/agentic_core`; `apps/api` becomes a thin adapter. *Done: identical Phase 1 demo still passes.*
- **Phase 1.6 — Atlas CLI skeleton**: Typer entry point, prompt_toolkit REPL, Rich streaming/tool-card rendering, `questionary` approval prompt, local SQLite storage, `~/.atlas/config.toml` (incl. `[llm]` block), `atlas connect add/list/use` (AWS) + `atlas llm set-key/test` (Bedrock API key), `fs_tools` (§11.4) registered CLI-only, wired to the same EC2 tools already in `agentic_core`. *Done: `atlas` REPL runs the identical EC2 start/stop/approve scenario from Phase 1, entirely locally, using the user's own AWS profile for tool execution and their own configured Bedrock API key for the model call — no backend involved.*
- **Phase 2 (web, unchanged)** — S3/Lambda/CloudWatch tools + Celery waiter land in `agentic_core`; `s3_upload_file`/`s3_upload_directory`, `s3_enable_static_hosting`, and `lambda_deploy_from_directory` accept local paths (§11.4.1); `ec2_create_security_group`/`ec2_authorize_security_group_ingress` + `user_data`/`security_group_ids`/`tags` support on `ec2_run_instances` (§11.4.2); `elasticbeanstalk_tools.py` (§11.4.3); `fs_write` (§11.4). CLI automatically gains all of it. *Done, in four layers:* (1) same S3/Lambda/CloudWatch demos pass in both web and CLI; (2) CLI-only "upload my frontend and host it" — `fs_tools` finds the static build, bucket create + upload (ordinary approval), `s3_enable_static_hosting` (hardened-tier approval, explicit public-warning copy), working `s3-website` URL reported back; (3) CLI-only "host my frontend and backend and wire them up" against a sample React+Express project using **Elastic Beanstalk** as the preferred backend path — `eb_create_application` + `eb_deploy_from_directory` (packages the Express app) + `eb_create_environment` (hardened-tier approval, explicit public-facing-environment copy) + `eb_describe_environments` to get the live URL, then `fs_write` injects it into the frontend's env file (ordinary approval) before the frontend is built and uploaded per (2); (4) the same scenario via the raw EC2 + `user_data` + security-group path (§11.4.2), demonstrating the fallback for platforms EB doesn't fit. CORS and custom-domain/TLS are explicitly narrated as manual follow-ups, not automated. *Not in scope for this phase or this plan's MVP*: ECS Fargate/ALB/ECR/CodeBuild as an alternative backend target — noted as a possible later "production-grade" initiative, not committed.
- **Phase 2.5 — Web project uploads (web-only)**: `project_uploads` table + `PROJECT_UPLOADS_BUCKET`, presigned-upload API endpoints, `process_project_upload` Celery task (Zip Slip + size-cap validation, extraction, S3 re-upload), `ProjectFileSource`/`S3PrefixFileSource` (§11.4, §11.4.4), `ProjectUploadCard.tsx`, conditional `fs_tools` registration once a conversation's upload is `ready`. *Done: in the web chat UI, drag-and-drop a zipped sample React+Express project, watch it go uploading → processing → ready, then run the same "upload my frontend and host it" / "host my backend and wire them up" scenarios from Phase 2's CLI demo, now through the browser.*
- **Phase 3 (web, unchanged)** — RDS/IAM/Billing/ECS-EKS land in `agentic_core`; same automatic CLI pickup + verification.
- **Phase 4 (web, unchanged)** — memory/Terraform-CDK/cost/security tools land in `agentic_core` where transport-agnostic; CLI gets a lighter polish pass (`atlas audit export`, `/history` browsing, PyPI publish per §17).

### Critical Files (in build order)
- `packages/agentic_core/agentic_core/interfaces.py`
- `packages/agentic_core/agentic_core/llm/client.py`
- `packages/agentic_core/agentic_core/agent/loop.py`
- `packages/agentic_core/agentic_core/tools/base.py`
- `packages/agentic_core/agentic_core/tools/fs_tools.py`
- `packages/agentic_core/agentic_core/tools/project_source.py`
- `packages/agentic_core/agentic_core/tools/elasticbeanstalk_tools.py`
- `packages/agentic_core/agentic_core/waiters/poller.py`
- `apps/api/app/aws/sts_service.py`
- `apps/api/app/api/v1/auth.py` (register/login + new `POST /auth/google`, §3A)
- `apps/api/app/core/credits.py` (cost computation + ledger writes + balance check, §5A)
- `apps/api/app/tasks/project_uploads.py`
- `infra/cloudformation/iam-role-template.yaml`
- `apps/cli/src/atlas/credentials/resolver.py`
- `apps/cli/src/atlas/commands/llm.py`
- `apps/cli/src/atlas/repl/loop.py`
- `apps/cli/src/atlas/config/settings.py`
