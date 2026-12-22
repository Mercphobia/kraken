---
name: cloud-attack
description: AWS/GCP/Azure: S3, metadata SSRF, IAM escalation
---

# Cloud attack

## From outside

- Buckets: `aws s3 ls s3://<name> --no-sign-request`; guess
  `company-<env>-<purpose>`; check bucket takeover for dangling names.
- SSRF in an app -> `169.254.169.254/latest/meta-data/iam/security-credentials/`
  (AWS) / `metadata.google.internal/computeMetadata/v1/` with
  `Metadata-Flavor: Google` (GCP) / `169.254.169.254/metadata/identity/...`
  with `Metadata: true` (Azure). Grab the role token.
- IMDSv2 needs `PUT .../api-token` first with `X-aws-ec2-metadata-token-ttl-seconds`
  -- if the app only does GET, v2 stops it.

## With credentials / keys in repo

- `aws sts get-caller-identity`, `aws iam list-*`, `aws s3 ls`.
- IAM escalation paths: create policy version (self-managed policy),
  `iam:PassRole` + `lambda:CreateFunction` / `ec2:RunInstances`,
  `sts:AssumeRole` chain, `iam:CreateAccessKey` on another user.
- `Pacu`, `CloudFox`, `ScoutSuite` for the sweep.

## GCP / Azure

- GCP: `gcloud auth activate-service-account --key-file=sa.json`;
  `gcloud projects list`; metadata tokens as above; service account
  `roles/editor` is common.
- Azure: `az login` (device code from stolen token), `az account list`;
  managed identity endpoint with `Metadata: true`; look for
  `Contributor` on storage.

## Output

Identity (arn), permissions, the escalation path, and the proof resource.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Done means the Output section above is filled from real command output, not
  summarised.
