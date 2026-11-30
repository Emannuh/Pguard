# Deploying PesaGuard to Amazon Bedrock AgentCore Runtime

About 20 minutes. Run these in Git Bash from the repo root.

## 0. Prerequisites

- An AWS account with an IAM user or SSO profile: `aws configure --profile pesaguard`
- Model access enabled in the Bedrock console for one model, in the same region
- `aws sts get-caller-identity --profile pesaguard` prints your account

## 1. Install the deploy tools (separate from the app venv)

```bash
python -m venv .venv-deploy
.venv-deploy/Scripts/pip install bedrock-agentcore-starter-toolkit==0.3.14 boto3
export AWS_PROFILE=pesaguard AWS_REGION=us-east-1
```

## 2. Create the Guardrail and the scoped IAM role

```bash
# See exactly what will be created first
.venv-deploy/Scripts/python scripts/setup_aws.py --model-id <MODEL_ID> --dry-run

# Then create it
.venv-deploy/Scripts/python scripts/setup_aws.py --model-id <MODEL_ID>
```

This prints the guardrail id and version, the role ARN, and the exact `agentcore` commands for the next step. It also writes them to `.aws-setup.json` (gitignored).

## 3. Deploy

Paste the two commands printed by step 2. They look like this:

```bash
.venv-deploy/Scripts/agentcore configure --entrypoint agentcore_app.py --name pesaguard \
    --execution-role <ROLE_ARN> --requirements-file requirements-agentcore.txt \
    --deployment-type container --disable-memory --region us-east-1 --non-interactive

.venv-deploy/Scripts/agentcore launch --env BEDROCK_MODEL_ID=<MODEL_ID> \
    --env GUARDRAIL_ID=<ID> --env GUARDRAIL_VERSION=<VERSION> --env PAYMENT_MODE=mock
```

`launch` builds the container in AWS CodeBuild (no local Docker needed), pushes it to ECR and creates the runtime.

## 4. Talk to it

```bash
SID=demo-session-$(date +%s)-0123456789abcdef   # 33+ characters
.venv-deploy/Scripts/agentcore invoke '{"prompt": "Tuma mia tano kwa Wanjiru"}' --session-id $SID
.venv-deploy/Scripts/agentcore invoke '{"prompt": "Send 15000 to Otieno"}' --session-id $SID
.venv-deploy/Scripts/agentcore invoke '{"prompt": "ndio"}' --session-id $SID
```

Take screenshots of these, and of the runtime page in the AgentCore console, for the submission.

## 5. Run the stress test against the deployed agent

```bash
.venv-deploy/Scripts/pip install -r requirements.txt   # or reuse venv/ with boto3>=1.44.5
venv/Scripts/python scripts/stress_test.py --mode agentcore --profile pesaguard --region us-east-1
```

Results are written to `eval/stress_results_agentcore.md`.

## The Decider in the cloud

The Decider (layer L4) is a local 2B model and is **not** deployed with the runtime. With `DECIDER_URL` unreachable, the gate **fails safe**: every payment that passes the hard limits needs an explicit "yes". To include it, host `strands-decider serve` somewhere the runtime can reach and add `--env DECIDER_URL=https://...` to `launch`.

## Clean up after judging

```bash
.venv-deploy/Scripts/agentcore destroy
aws iam delete-role-policy --role-name PesaGuardAgentCoreRuntime --policy-name pesaguard-least-privilege
aws iam delete-role --role-name PesaGuardAgentCoreRuntime
aws bedrock delete-guardrail --guardrail-identifier <ID>
```
