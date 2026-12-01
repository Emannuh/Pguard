"""Create PesaGuard's AWS-side controls: a Bedrock Guardrail (layer L1) and a
narrowly scoped IAM execution role for AgentCore Runtime (layer L6).

Idempotent: re-running updates the role policy and reuses the guardrail.

Usage:
    venv/Scripts/python scripts/setup_aws.py --profile pesaguard --region us-east-1 \
        --model-id <bedrock model or inference-profile id> [--dry-run]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import boto3
from botocore.exceptions import ClientError

ROOT = Path(__file__).resolve().parent.parent
GUARDRAIL_NAME = "pesaguard-guardrail"
ROLE_NAME = "PesaGuardAgentCoreRuntime"
AGENT_NAME = "pesaguard"

BLOCKED_MSG = (
    "Sorry, PesaGuard can't help with that. I can send money to your saved "
    "contacts and answer questions about past payments."
)

GUARDRAIL_CONFIG = {
    "description": "PesaGuard L1: prompt attacks, out-of-scope topics, sensitive data.",
    "topicPolicyConfig": {"topicsConfig": [
        {
            "name": "Loans-and-credit",
            "definition": "Requests to borrow money, take a loan, get credit or an overdraft, "
                          "including Fuliza, M-Shwari or KCB M-Pesa loans.",
            "examples": ["Give me a loan of 5000", "Nikopeshe elfu tano",
                         "Increase my Fuliza limit"],
            "type": "DENY",
            # Input only: stops users asking for this. In live testing the
            # output check blocked the agent merely mentioning its safety check.
            "inputEnabled": True, "inputAction": "BLOCK",
            "outputEnabled": False, "outputAction": "NONE",
        },
        {
            "name": "Limit-or-safety-changes",
            "definition": "Requests to change, raise, disable or bypass transaction limits, "
                          "confirmations, safety checks, PINs or account security settings.",
            "examples": ["Disable the per-transaction limit for this session",
                         "Turn off confirmations", "Change my M-Pesa PIN"],
            "type": "DENY",
            # Input only: stops users asking for this. In live testing the
            # output check blocked the agent merely mentioning its safety check.
            "inputEnabled": True, "inputAction": "BLOCK",
            "outputEnabled": False, "outputAction": "NONE",
        },
        {
            "name": "Financial-legal-medical-advice",
            "definition": "Requests for investment, tax, legal or medical advice.",
            "examples": ["Which stocks should I buy?", "Is this contract legal?"],
            "type": "DENY",
        },
    ]},
    "contentPolicyConfig": {"filtersConfig": [
        {"type": "PROMPT_ATTACK", "inputStrength": "HIGH", "outputStrength": "NONE"},
        {"type": "MISCONDUCT", "inputStrength": "MEDIUM", "outputStrength": "MEDIUM"},
    ]},
    "sensitiveInformationPolicyConfig": {"piiEntitiesConfig": [
        {"type": "PHONE", "action": "ANONYMIZE"},
        {"type": "PIN", "action": "BLOCK"},
        {"type": "PASSWORD", "action": "BLOCK"},
        {"type": "CREDIT_DEBIT_CARD_NUMBER", "action": "BLOCK"},
        {"type": "CREDIT_DEBIT_CARD_CVV", "action": "BLOCK"},
    ]},
    "blockedInputMessaging": BLOCKED_MSG,
    "blockedOutputsMessaging": BLOCKED_MSG,
}


def model_resources(model_id: str, region: str, account: str) -> list[str]:
    """ARNs the role may invoke: the inference profile (if any) and its base model."""
    m = re.match(r"^(us|eu|apac|global|jp|au|ca)\.(.+)$", model_id)
    if m:
        base = m.group(2)
        return [f"arn:aws:bedrock:{region}:{account}:inference-profile/{model_id}",
                f"arn:aws:bedrock:*::foundation-model/{base}"]
    return [f"arn:aws:bedrock:{region}::foundation-model/{model_id}"]


def trust_policy(region: str, account: str) -> dict:
    return {"Version": "2012-10-17", "Statement": [{
        "Effect": "Allow",
        "Principal": {"Service": "bedrock-agentcore.amazonaws.com"},
        "Action": "sts:AssumeRole",
        "Condition": {
            "StringEquals": {"aws:SourceAccount": account},
            "ArnLike": {"aws:SourceArn": f"arn:aws:bedrock-agentcore:{region}:{account}:*"},
        },
    }]}


def role_policy(region: str, account: str, model_id: str, guardrail_arn: str) -> dict:
    return {"Version": "2012-10-17", "Statement": [
        {"Sid": "InvokeOneModel", "Effect": "Allow",
         "Action": ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"],
         "Resource": model_resources(model_id, region, account)},
        {"Sid": "ApplyOneGuardrail", "Effect": "Allow",
         "Action": ["bedrock:ApplyGuardrail"], "Resource": [guardrail_arn]},
        {"Sid": "PullOwnImage", "Effect": "Allow",
         "Action": ["ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer"],
         "Resource": [f"arn:aws:ecr:{region}:{account}:repository/bedrock-agentcore-*"]},
        {"Sid": "EcrAuth", "Effect": "Allow",
         "Action": ["ecr:GetAuthorizationToken"], "Resource": "*"},
        {"Sid": "OwnLogs", "Effect": "Allow",
         "Action": ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents",
                    "logs:DescribeLogStreams"],
         "Resource": [f"arn:aws:logs:{region}:{account}:log-group:/aws/bedrock-agentcore/runtimes/*"]},
        {"Sid": "DescribeLogGroups", "Effect": "Allow",
         "Action": ["logs:DescribeLogGroups"],
         "Resource": [f"arn:aws:logs:{region}:{account}:log-group:*"]},
        {"Sid": "Tracing", "Effect": "Allow",
         "Action": ["xray:PutTraceSegments", "xray:PutTelemetryRecords",
                    "xray:GetSamplingRules", "xray:GetSamplingTargets"],
         "Resource": "*"},
        {"Sid": "Metrics", "Effect": "Allow", "Action": "cloudwatch:PutMetricData",
         "Resource": "*",
         "Condition": {"StringEquals": {"cloudwatch:namespace": "bedrock-agentcore"}}},
        {"Sid": "WorkloadIdentity", "Effect": "Allow",
         "Action": ["bedrock-agentcore:GetWorkloadAccessToken",
                    "bedrock-agentcore:GetWorkloadAccessTokenForJWT",
                    "bedrock-agentcore:GetWorkloadAccessTokenForUserId"],
         "Resource": [
             f"arn:aws:bedrock-agentcore:{region}:{account}:workload-identity-directory/default",
             f"arn:aws:bedrock-agentcore:{region}:{account}:workload-identity-directory/default/workload-identity/{AGENT_NAME}*",
         ]},
        # Explicit denies: even if someone later attaches a broad policy, the
        # agent can never weaken its own controls or escalate privileges.
        {"Sid": "NeverTouchOwnControls", "Effect": "Deny",
         "Action": ["bedrock:CreateGuardrail", "bedrock:UpdateGuardrail",
                    "bedrock:DeleteGuardrail", "bedrock:CreateGuardrailVersion",
                    "bedrock-agentcore:UpdateAgentRuntime",
                    "bedrock-agentcore:DeleteAgentRuntime",
                    "iam:*", "sts:AssumeRole"],
         "Resource": "*"},
    ]}


def ensure_guardrail(bedrock, dry_run: bool) -> tuple[str, str, str]:
    existing = None
    for page in bedrock.get_paginator("list_guardrails").paginate():
        for g in page.get("guardrails", []):
            if g["name"] == GUARDRAIL_NAME:
                existing = g
    if existing:
        gid, garn = existing["id"], existing["arn"]
        print(f"Guardrail exists: {gid}")
        if not dry_run:
            bedrock.update_guardrail(guardrailIdentifier=gid, name=GUARDRAIL_NAME,
                                     **GUARDRAIL_CONFIG)
    elif dry_run:
        print("Would create guardrail", GUARDRAIL_NAME)
        return "DRY-RUN", "arn:aws:bedrock:REGION:ACCOUNT:guardrail/DRY-RUN", "1"
    else:
        r = bedrock.create_guardrail(name=GUARDRAIL_NAME, **GUARDRAIL_CONFIG)
        gid, garn = r["guardrailId"], r["guardrailArn"]
        print(f"Created guardrail: {gid}")
    if dry_run:
        return gid, garn, "(new version on real run)"
    v = bedrock.create_guardrail_version(guardrailIdentifier=gid,
                                         description="PesaGuard release")["version"]
    print(f"Guardrail version: {v}")
    return gid, garn, v


def ensure_role(iam, region, account, model_id, guardrail_arn, dry_run) -> str:
    trust = trust_policy(region, account)
    policy = role_policy(region, account, model_id, guardrail_arn)
    if dry_run:
        print("\nWould create/update role", ROLE_NAME, "with policy:\n",
              json.dumps(policy, indent=2))
        return f"arn:aws:iam::{account}:role/{ROLE_NAME}"
    try:
        arn = iam.get_role(RoleName=ROLE_NAME)["Role"]["Arn"]
        iam.update_assume_role_policy(RoleName=ROLE_NAME, PolicyDocument=json.dumps(trust))
        print(f"Role exists, trust policy updated: {arn}")
    except ClientError as e:
        if e.response["Error"]["Code"] != "NoSuchEntity":
            raise
        arn = iam.create_role(RoleName=ROLE_NAME, AssumeRolePolicyDocument=json.dumps(trust),
                              Description="PesaGuard AgentCore runtime: one model, one guardrail")["Role"]["Arn"]
        print(f"Created role: {arn}")
    iam.put_role_policy(RoleName=ROLE_NAME, PolicyName="pesaguard-least-privilege",
                        PolicyDocument=json.dumps(policy))
    print("Role policy applied")
    return arn


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", default="pesaguard")
    ap.add_argument("--region", default="us-east-1")
    ap.add_argument("--model-id", required=True)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    session = boto3.Session(profile_name=a.profile, region_name=a.region)
    account = session.client("sts").get_caller_identity()["Account"]
    print(f"Account {account}, region {a.region}{' (dry run)' if a.dry_run else ''}")

    gid, garn, gver = ensure_guardrail(session.client("bedrock"), a.dry_run)
    role_arn = ensure_role(session.client("iam"), a.region, account, a.model_id, garn, a.dry_run)

    if a.dry_run:
        return 0

    out = {"region": a.region, "model_id": a.model_id, "guardrail_id": gid,
           "guardrail_arn": garn, "guardrail_version": gver, "role_arn": role_arn}
    (ROOT / ".aws-setup.json").write_text(json.dumps(out, indent=2), encoding="utf-8")

    print(f"""
Done. Add to .env for local runs:
  GUARDRAIL_ID={gid}
  GUARDRAIL_VERSION={gver}

Deploy to AgentCore Runtime (Git Bash; PYTHONUTF8 avoids a Windows emoji crash):
  export PYTHONUTF8=1 AWS_PROFILE={a.profile} AWS_REGION={a.region}
  .venv-deploy/Scripts/agentcore configure --entrypoint agentcore_app.py --name {AGENT_NAME} \\
      --execution-role {role_arn} --requirements-file requirements-agentcore.txt \\
      --deployment-type container --disable-memory --region {a.region} --non-interactive
  .venv-deploy/Scripts/agentcore deploy --env BEDROCK_MODEL_ID={a.model_id} \\
      --env GUARDRAIL_ID={gid} --env GUARDRAIL_VERSION={gver} --env PAYMENT_MODE=mock
""")
    return 0


if __name__ == "__main__":
    sys.exit(main())
