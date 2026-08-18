# Deploy demo — a minimal test project for Atlas's AWS deployment tools

A tiny two-part project for exercising the "deploy my frontend and backend"
flow end-to-end through the Atlas CLI against a real (sandbox) AWS account.

```
deploy-demo/
├── backend/     Express API (server.js, package.json, Procfile)
└── frontend/    Static site (index.html, app.js, config.json)
```

- **backend/** — a minimal Express app with `GET /api/hello`. Has a `Procfile`
  and a `package.json` `start` script so Elastic Beanstalk's Node.js platform
  can run it either way. CORS is already enabled in the app itself (`cors`
  package) — deliberately, so this test exercises the *deployment* tools, not
  an unrelated CORS failure. **Real projects won't have this already done for
  them** — the agent is expected to *tell you* to add it, not do it itself
  (`fs_write` cannot touch source code).
- **frontend/** — a plain static page with no build step. It fetches
  `config.json` at runtime to get the backend's URL, rather than baking it in
  at build time (like Create React App would) — this is the simpler, fully-
  supported wiring path (`fs_write` can write `config.json` directly). Testing
  the harder build-time-env-baking case is a good follow-up once this passes.

## Prerequisites

- `atlas` installed and on your PATH (`atlas --help` works).
- `atlas llm set-key` done, `atlas llm test` passes.
- `atlas connect add <name>` done against a **sandbox** AWS account you're
  comfortable creating real, billable resources in.
- A real terminal — **PowerShell, cmd.exe, or Windows Terminal, not
  git-bash/mintty** (the REPL needs a genuine console buffer).

## Running the test

```powershell
cd sample-projects\deploy-demo
atlas chat
```

Then, in the REPL, try something like:

> Deploy the Express app in backend/ to Elastic Beanstalk, then deploy the
> static site in frontend/ to S3 with static website hosting, and wire the
> frontend up to call the backend.

## What to watch for

- **Approval prompts**: `eb_create_environment` and `s3_enable_static_hosting`
  should both be hardened-tier (re-prompt every time, no "always allow this
  session" option) and their approval text should say plainly that the
  resource becomes publicly reachable — not a generic "configure X" message.
- **fs_write should only touch `frontend/config.json`**, never anything under
  `backend/`.
- **Backend env vars**: if you ask it to set something like a `CORS_ORIGIN`
  env var on the backend once the frontend's URL is known, it should use
  `eb_set_environment_variables` (not `fs_write` — that tool can't reach a
  deployed environment or source code at all). Confirm in the AWS Console
  (Elastic Beanstalk → your environment → Configuration → Software) that the
  variable actually landed.
- **The final answer** should include a working `http://<bucket>.s3-website-<region>.amazonaws.com`
  URL — open it and confirm the page says "Backend says: ...", not the
  "backend not wired up" placeholder.

## Cleanup (important — these are real, billable resources)

Ask the agent to do it (`terminate the Elastic Beanstalk environment and
delete the application, and delete the S3 bucket`), or manually:

```powershell
aws elasticbeanstalk terminate-environment --environment-name <name>
aws elasticbeanstalk delete-application --application-name <name> --terminate-env-by-force
aws s3 rb s3://<bucket-name> --force
```

Elastic Beanstalk environments include an EC2 instance + load balancer + auto
scaling group — leaving one running costs real money per hour.

## Report back

Paste me anything that breaks — a wrong tool call, a bad approval message, an
error from AWS, a wiring step that didn't work. This project exists to find
those bugs before you point it at something real.
