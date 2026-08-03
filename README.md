# TriageCore

A read-only DevOps triage agent hosted on **Amazon Bedrock AgentCore** — the
companion repo to [this article](#) walking through what AgentCore actually
is and what production hosting on it looks like.

Ask it things like *"any CloudWatch alarms firing right now?"* or *"what's
the status of i-0123456789abcdef0?"* and it answers using two real,
read-only AWS tools, remembers the conversation across turns, and runs
behind proper auth — not a toy, but scoped small enough to actually read in
one sitting.

Built with **LangGraph** (not AWS's own Strands SDK) deliberately, to prove
out AgentCore's "any framework" claim rather than just following the
happy path every official example takes.

## Architecture

```
                     ┌─────────────────────────┐
   caller (you) ──►  │  AgentCore Runtime       │
   Cognito M2M       │  (container, ARM64)      │
   bearer token       │  LangGraph agent          │
                     │  ├─ AgentCore Memory ────┼──► conversation history
                     │  └─ MCP client ──────────┼──┐
                     └─────────────────────────┘  │
                                                    ▼
                                          ┌─────────────────────┐
                                          │  AgentCore Gateway    │
                                          │  (MCP, JWT-authed)    │
                                          └──────────┬───────────┘
                                                       │ lambda:InvokeFunction
                                                       ▼
                                          ┌─────────────────────┐
                                          │  Lambda (tools)       │
                                          │  CloudWatch + EC2      │
                                          │  describe-only calls   │
                                          └─────────────────────┘
```

Everything inbound (you → Runtime, agent → Gateway) is authenticated with
the same Cognito User Pool, using an OAuth2 `client_credentials` grant — no
IAM/SigV4 in that path at all. See `infra/cognito.tf` for why, and
`scripts/invoke.py`'s docstring for a consequence that surprises people:
**you can't use `boto3`'s `invoke_agent_runtime` against a JWT-authorized
Runtime.** AWS's own docs say so directly — OAuth-configured runtimes need a
raw HTTPS call instead, which is what that script does.

## Repo layout

```
agent/          the agent itself - BedrockAgentCoreApp entrypoint, LangGraph
                graph, Gateway/MCP client, AgentCore Memory wrapper
tools_lambda/   the two tools, backing both Gateway targets
infra/          Terraform for every AWS resource
scripts/        build/push, manual token fetch, manual invoke
tests/          pytest - no AWS credentials required
```

## Prerequisites

- An AWS account with Bedrock model access enabled for a Claude model in
  your target region (Bedrock model access is opt-in per account/region -
  check the console under Bedrock → Model access before anything else).
- Terraform >= 1.9, AWS provider >= 6.21 (AgentCore resources are recent;
  older provider versions won't have them).
- Docker with `buildx` (for the ARM64 build - AgentCore Runtime is
  Graviton-only, see `agent/Dockerfile`).
- Python 3.12 for running tests locally.

## Deploying

AgentCore Runtime needs a container image to already exist in ECR before
you can create the Runtime resource that points at it - Terraform can't
build-and-push inline. That makes this a three-step apply, not one:

```bash
cd infra
cp terraform.tfvars.example terraform.tfvars   # fill in container_image_uri, ignored for now

terraform init
terraform apply -target=aws_ecr_repository.agent   # step 1: create just the ECR repo

cd ..
./scripts/build_and_push.sh                         # step 2: build for ARM64, push
                                                       # copy the printed container_image_uri
                                                       # into infra/terraform.tfvars

cd infra
terraform apply                                      # step 3: everything else
```

Grab a bearer token and hit the Gateway directly to sanity-check the tools
before involving the LLM at all:

```bash
python scripts/get_token.py   # prints a token; or export it: TOKEN=$(python scripts/get_token.py)
```

Then invoke the actual agent:

```bash
python scripts/invoke.py "are there any active alarms right now?"
python scripts/invoke.py "check i-0123456789abcdef0" --session same-session-for-followups
```

## Deploying via the Console (if you'd rather see it before you script it)

Terraform is the actual, reproducible way to deploy this. But clicking
through the console once first — even just for the pieces below — makes it
a lot easier to understand what the Terraform is doing, especially if
you're newer to AgentCore specifically. Every resource here maps directly
to something in `infra/*.tf`; where a console field's name doesn't obviously
match, the mapping is called out.

Do these in order — later steps need things created by earlier ones.

### 1. ECR — create the repo, then push the image

![ECR build-and-push flow: console creates the repo, docker builds and pushes the image, console shows it landed, Runtime pulls it](docs/images/ecr-build-push-flow.svg)

In the console: search **ECR** from the top search bar → **Repositories** →
**Create repository**. Leave it **Private**, name it `triagecore-agent`
(matches `aws_ecr_repository.agent` in `infra/ecr.tf`), leave tag
immutability and scan-on-push on if you want the same settings Terraform
sets, and hit **Create repository**. That's it for step one — there's
nothing to push yet.

Now build and push from your terminal, not the console — there's no
console button for "build my Dockerfile." Click **View push commands** on
the repo you just created for the exact login/tag/push commands for your
account, or just run the script already in this repo, which does the same
thing plus forces the ARM64 platform the console's copy-paste commands
won't remind you about:

```bash
./scripts/build_and_push.sh
```

Go back to the repo in the console and refresh — you'll see the pushed tag
under **Images**, and a **Copy URI** button next to it. That URI is what
goes into `container_image_uri` in Terraform, or into the "Container image"
field if you create the Runtime through the console too (step 7).

### 2. Cognito — the User Pool doing all the auth

Search **Cognito** → **User pools** → **Create user pool**. Choose
**"I want users to sign in with a User Pool"**, but skip the sign-in options
entirely — this pool never authenticates a human, only machines. Give it a
name, accept the defaults through the wizard, and create it.

Once it exists: under **App integration**, create a **domain** (any unique
prefix — this becomes part of your token URL). Under the same tab, **Create
resource server**: identifier `triagecore-resource`, and add one custom
scope named `invoke`. Then **Create app client**: app type "Machine-to-machine",
generate a client secret, and under **Hosted UI** → **OAuth grant types**,
check only **Client credentials** and select the `triagecore-resource/invoke`
scope you just made. This trio (pool + resource server + app client) is
exactly `infra/cognito.tf`.

Copy the **Client ID** and generate/copy the **Client secret** — the secret
specifically should not sit in a plaintext file anywhere; if you're not
using Terraform's Secrets Manager wiring (`infra/secrets.tf`), at least put
it in your own secrets store rather than an env var on disk.

### 3. IAM — three roles, not one

Under **IAM** → **Roles** → **Create role**, you're making three separate
roles (see `infra/iam.tf` for the exact policy JSON to paste in as an
inline policy on each):

A **Runtime role**, trusted by service `bedrock-agentcore.amazonaws.com`,
with permissions to pull from your ECR repo, call `bedrock:InvokeModel`,
and read/write to your Memory resource once it exists.

A **Gateway role**, also trusted by `bedrock-agentcore.amazonaws.com`, with
permission to invoke your Lambda function specifically (not `lambda:*` —
scope it to one function ARN).

A **Lambda execution role**, trusted by `lambda.amazonaws.com`, with
read-only `cloudwatch:DescribeAlarms` and `ec2:Describe*` permissions plus
the standard CloudWatch Logs permissions Lambda needs to run at all.

Resist combining these into one role even though it's fewer clicks — each
one is trusted by a different AWS service, and merging them is how a Lambda
function ends up able to do things it never needed to.

### 4. Lambda — the two tools

**Lambda** → **Create function** → Author from scratch. Name it
`triagecore-tools`, runtime **Python 3.13**, architecture **arm64**
(doesn't have to match the agent container, but keeping it consistent is
one less thing to think about), and attach the Lambda execution role from
step 3. Paste in `tools_lambda/handler.py`'s contents through the inline
code editor, or upload it zipped if you'd rather match exactly what
Terraform deploys (`infra/lambda.tf` zips `tools_lambda/` directly). Bump
the default timeout from 3 seconds to at least 15 under
**Configuration → General configuration** — the EC2 describe calls can run
long enough to hit the default.

### 5. AgentCore Memory

This is where the console gets newer, so treat button labels as
approximate — the concepts and values are exactly what `infra/memory.tf`
sets either way. From the AWS Console, go to **Bedrock** → **AgentCore** in
the left navigation, then **Memory** → **Create memory**. Give it a name,
set the short-term event expiry to 30 days, and skip adding any long-term
memory strategy — this repo intentionally doesn't use one (see the README's
"what this doesn't do" section for why). Note the **Memory ID** it gives
you; `MEMORY_ID` in the Runtime's environment variables needs it.

### 6. AgentCore Gateway — and its two targets

Same **AgentCore** section → **Gateway** → **Create gateway**. Protocol
**MCP**, attach the Gateway role from step 3, and for the authorizer choose
**Custom JWT**, pointing the discovery URL at
`https://cognito-idp.<region>.amazonaws.com/<user-pool-id>/.well-known/openid-configuration`
— your Cognito user pool ID is on the pool's console page. For allowed
clients, paste in the App Client ID from step 2. This is the exact spot
where the Cognito access-token-has-no-`aud` issue from the article shows
up: use **allowed clients**, not **allowed audience**.

Once the gateway exists, add two **targets** to it (Gateway detail page →
**Targets** → **Add target**), both type **Lambda**, both pointing at the
same `triagecore-tools` function from step 4, each with a different tool
schema pasted in. The two schemas are already written out as JSON in
`infra/gateway.tf`'s `check_alarms_tool_definition` and
`ec2_status_tool_definition` locals — copy those blocks directly into the
console's tool-schema field for each target.

### 7. AgentCore Runtime — the last piece

**AgentCore** → **Runtime** → **Create agent runtime**. Give it a name,
attach the Runtime role from step 3, and for the artifact source choose
**Container image** — paste in the ECR URI you copied in step 1. Network
mode **Public** (a VPC is the hardening option, not required to get this
running). Protocol **HTTP**. Authorizer: same **Custom JWT** setup as the
Gateway in step 6, same discovery URL, same allowed client ID. Under
environment variables, set everything `agent/app.py` reads from `os.environ`
— `GATEWAY_URL` and the Memory ID come from the resources you just created;
the full list is in `infra/runtime.tf`'s `environment_variables` block.

Create it, wait for it to report **Ready**, and you've got the same stack
`terraform apply` produces — just clicked instead of scripted. Worth doing
once. Not worth doing twice; that's what the Terraform is for.

## Testing without AWS

```bash
pip install -r agent/requirements.txt pytest
pytest tests/ -v
```

Both test files run against mocks - `test_lambda_handler.py` patches boto3
directly, `test_graph.py` scripts a fake chat model to drive the LangGraph
routing without a real Bedrock call. Neither needs credentials. This is also
how the code in this repo was actually checked before being written up -
including starting the real `BedrockAgentCoreApp` server locally and hitting
`/ping` and `/invocations` over HTTP.

## What this doesn't do (on purpose)

Long-term/semantic memory (AgentCore Memory's extraction strategies -
`SEMANTIC`, `SUMMARY`, `USER_PREFERENCE`), a VPC-networked Runtime,
AgentCore Policy/Evaluations, and any tool that changes infrastructure state
rather than reading it. Each is a real, reasonable next step - each also
adds its own cost and failure surface, and stacking all of them into one
walkthrough would make the actually-important parts (Runtime, Gateway,
Memory, Identity, wired together correctly) harder to see. `infra/memory.tf`
and the article both say more about the memory-strategy tradeoff
specifically.

## Cost

Nothing here runs for free, but nothing runs unless you invoke it either -
AgentCore Runtime bills per-second while a session is active, not
per-hour-provisioned. Rough shape as of this writing (verify current numbers
at aws.amazon.com/bedrock/agentcore/pricing before relying on them - this
product's pricing has changed more than once since GA):

- Runtime: ~$0.09/vCPU-hour + ~$0.01/GB-hour, billed by the second
- Gateway: ~$0.005 per 1,000 MCP calls
- Memory: ~$0.25 per 1,000 events written, ~$0.50 per 1,000 retrieved
- Plus whatever the underlying Bedrock model calls cost, which is usually
  the largest line item by far for anything beyond light testing

## License

MIT - see `LICENSE`.
