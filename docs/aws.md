# Hosted demo on AWS

An optional public, read-only copy of A-Proof. The infrastructure is in `infra/main.tf`.

**Status:** deployed and serving the live demo at [relay.saigundlapally.com](https://relay.saigundlapally.com). The public dashboard shows fleet status, traces, cost, and audit. Pause, kill, approval, and deploy stay off this site. The code is also tested against stand-ins for S3 and DynamoDB.

```mermaid
flowchart LR
  U[Your machine] -->|upload| S[(S3: raw traces)]
  S -->|event| A[Lambda: analyze]
  A --> D[(DynamoDB)]
  V[Browser] --> C[CloudFront]
  C --> W[(S3: website)]
  C -->|/api/*| G[API Gateway]
  G --> L[Lambda: API]
  L --> D
```

## What each piece does

| Piece | Job |
| --- | --- |
| `agent_trace/publish.py` | Fills in subagent details, masks secrets and home folder names, then uploads |
| S3 traces bucket | Private. Holds one trace file, which expires after 90 days |
| Lambda analyze | Runs the same pipeline as the local app whenever a file arrives, and stores a read-only fleet snapshot |
| DynamoDB | Holds ready-made answers for each API route (`agent_trace/dynamo_store.py`) |
| Lambda API | Serves the shared routes in `agent_trace/api.py` and the fleet GET routes with read-only access |
| API Gateway | Accepts only GET requests, limited to 10 per second |
| CloudFront | Serves the site and API over HTTPS from one address |
| CloudWatch, AWS Budgets | Keep logs for 14 days and email you about errors and spending |

## Design choices

- **Only you can upload.** There is no upload endpoint. Writing to the bucket requires your AWS credentials.
- **Review before publishing.** `prepare` writes a cleaned file and `publish` uploads that file. Real traces also need `--confirm-public`, because masking is best effort.
- **One file is the whole dataset.** Each upload replaces what the site shows. The analyzer always reads the latest file, so duplicate or late S3 events do no harm.
- **Snapshots.** A rebuild writes a new snapshot and then switches a pointer to it, so visitors never see half-written data. A failed rebuild leaves the old data in place.
- **No extra dependencies.** Lambda includes `boto3`, and the local app still needs only Python.

## Deploy

You need an AWS account, the [AWS CLI](https://aws.amazon.com/cli/) signed in, and [Terraform](https://developer.hashicorp.com/terraform/install).

```bash
cd infra
terraform init
export TF_VAR_alert_email=you@example.com
terraform plan    # review what will be created
terraform apply
```

Confirm the subscription email AWS sends so error alarms reach you. Then, from the project root:

```bash
python3 -m agent_trace prepare --demo
python3 -m agent_trace publish --bucket "$(terraform -chdir=infra output -raw traces_bucket)"
terraform -chdir=infra output -raw site_url
```

To publish your own reviewed traces, run `prepare` with the log path, read `.data/upload/traces.jsonl`, and add `--confirm-public` to `publish`.

`terraform -chdir=infra destroy` removes everything.

### Custom domain

Put your settings in `infra/terraform.tfvars`, which git ignores:

```hcl
alert_email = "you@example.com"
domain      = "demo.example.com"
```

Apply, then add the record shown in the `certificate_record` output at your DNS host. Next add `attach_domain = true`, apply again, and create a CNAME from your domain to the `cloudfront_host` output. On Cloudflare, set both records to DNS only. The certificate must be in `us-east-1`.

## Cost

Every service here charges by usage, so a lightly visited demo should cost very little. Check current AWS pricing for your region. The default budget alert fires at 80% of $5 a month across the whole account. An alert does not stop spending. Request and table throughput limits are what bound it.

## Limits

- Each upload rebuilds everything. A team product would process only new events.
- One run's stored trace, and the fleet snapshot, must stay under about 350 KB.
- API answers are cached for 30 seconds and website files for 5 minutes.
- The API Gateway address can also be called directly. It serves the same public data under the same rate limit.
- Terraform state is kept on your machine.

## Tests

`python3 -m unittest discover -s tests` covers the Lambda code. `terraform -chdir=infra test` plans the stack against a simulated AWS provider.
