# MedGuide AI — CI/CD deployment steps (GitHub Actions → ECR → EC2)

Step-by-step guide to deploy the FastAPI app as a Docker container on EC2, redeployed automatically on every push to `main`.

**Flow**

```mermaid
flowchart LR
  Push[git push main] --> GHA[GitHub-hosted runner]
  GHA -->|OIDC, no stored keys| IAM[IAM role]
  GHA -->|docker push| ECR[Amazon ECR]
  GHA -->|ssm send-command| EC2[EC2 Ubuntu]
  EC2 -->|docker pull| ECR
  EC2 -->|read secrets| SSM[SSM Parameter Store]
```

Why this instead of Docker Hub + self-hosted runner + IAM user keys:

- No long-lived AWS keys anywhere (GitHub uses OIDC short-lived credentials).
- The production server never runs CI code and needs no open SSH port.
- Images stay private in ECR; app keys (OpenAI, Pinecone, Tavily) never touch GitHub.

Placeholders used below — replace everywhere:

| Placeholder | Example |
|-------------|---------|
| `ACCOUNT_ID` | `123456789012` |
| `REGION` | `us-east-1` |
| `INSTANCE_ID` | `i-0abc123def4567890` |
| `GITHUB_REPO` | `abdullahi-abubakar/Medical-Agentic-Chatbot` |

---

## Step 0 — Prerequisites

- [ ] AWS account, and the AWS CLI installed + configured locally (`aws configure`) with an admin user, for setup only.
- [ ] Pinecone index already populated (`python ingest.py --pdf data/Medical_book.pdf` run locally once). Ingest is **not** part of the deployment.
- [ ] Docker Desktop running locally.

---

## Step 1 — Make the image build correctly (local)

### 1.1 Fix the Dockerfile

The requirements file is `requirement.txt` (singular). Both lines must match:

```dockerfile
FROM python:3.11-slim

WORKDIR /usr/src/app

COPY requirement.txt ./
RUN pip install --no-cache-dir -r requirement.txt

COPY . .

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
```

`python:3.11-slim` is optional but makes the image ~800 MB smaller than `python:3`.

### 1.2 Check `.dockerignore`

It must exclude secrets and local state so they are never baked into the image:

```
.venv
.env
*.db*
.git
```

### 1.3 Make the conversation DB path configurable

`app/agent.py` writes `medical_memory.db` inside the container, which is lost on every redeploy. Change the connect line to:

```python
import os
conn = sqlite3.connect(os.getenv("MEMORY_DB_PATH", "medical_memory.db"), check_same_thread=False)
```

The deploy script (step 5) mounts a host folder at `/data` and sets `MEMORY_DB_PATH=/data/medical_memory.db`.

### 1.4 Test locally

```bash
docker build -t medguide:local .
docker run --rm -p 8000:8000 --env-file .env medguide:local
curl http://127.0.0.1:8000/api/health
```

Stop your local `uvicorn` first if it is already using port 8000.

- [ ] Health check returns OK and a chat works in the browser at `http://127.0.0.1:8000`.

---

## Step 2 — Create the ECR repository

```bash
aws ecr create-repository \
  --repository-name medguide \
  --image-scanning-configuration scanOnPush=true \
  --region REGION
```

Optional: add a lifecycle rule to keep only the last 10 images (ECR console → repository → Lifecycle policy).

---

## Step 3 — Store app secrets in SSM Parameter Store

One parameter per environment variable, under `/medguide/prod/`. Use `SecureString` for keys:

```bash
aws ssm put-parameter --region REGION --type SecureString --name /medguide/prod/OPENAI_API_KEY   --value 'sk-...'
aws ssm put-parameter --region REGION --type SecureString --name /medguide/prod/PINECONE_API_KEY --value '...'
aws ssm put-parameter --region REGION --type SecureString --name /medguide/prod/TAVILY_API_KEY   --value '...'
aws ssm put-parameter --region REGION --type SecureString --name /medguide/prod/API_TOKEN        --value "$(openssl rand -hex 32)"
aws ssm put-parameter --region REGION --type String       --name /medguide/prod/PINECONE_INDEX   --value 'medical-assistant'
aws ssm put-parameter --region REGION --type String       --name /medguide/prod/ALLOWED_ORIGINS  --value 'http://YOUR_EC2_PUBLIC_IP:8000'
```

Parameter names become env var names (the part after the last `/`). To rotate a key later: `put-parameter --overwrite`, then redeploy.

- [ ] `aws ssm get-parameters-by-path --path /medguide/prod --region REGION` lists all parameters.

---

## Step 4 — Launch the EC2 instance

### 4.1 Instance role (what the server may do)

IAM → Roles → Create role → **AWS service: EC2**. Name: `MedGuideEC2Role`. Attach:

- `AmazonSSMManagedInstanceCore` — lets GitHub Actions run the deploy command via SSM and lets you open a shell via Session Manager.
- `AmazonEC2ContainerRegistryReadOnly` — pull images from ECR.
- Inline policy `ReadMedGuideParams`:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": ["ssm:GetParametersByPath", "ssm:GetParameters"],
      "Resource": "arn:aws:ssm:REGION:ACCOUNT_ID:parameter/medguide/prod*"
    }
  ]
}
```

### 4.2 Launch

EC2 → Launch instance:

| Setting | Value |
|---------|-------|
| AMI | Ubuntu Server 24.04 LTS (SSM agent preinstalled) |
| Type | `t3.small` (2 GB RAM) or larger |
| Storage | 20 GB gp3 |
| IAM instance profile | `MedGuideEC2Role` |
| Security group inbound | **TCP 8000** from your IP (or `0.0.0.0/0` only if `API_TOKEN` is set). **No port 22 needed.** |
| Key pair | Optional (Session Manager replaces SSH) |

Note the **Instance ID** and **public IP**. Allocate an Elastic IP if you want the IP to survive stop/start.

### 4.3 Install Docker + AWS CLI

Connect with EC2 console → instance → **Connect → Session Manager**, then:

```bash
sudo apt-get update -y
curl -fsSL https://get.docker.com -o get-docker.sh
sudo sh get-docker.sh
sudo usermod -aG docker ubuntu
sudo snap install aws-cli --classic
sudo mkdir -p /opt/medguide/data
```

- [ ] `docker --version` and `aws --version` both work.
- [ ] EC2 console → Systems Manager → Fleet Manager shows the instance as **Online**.

---

## Step 5 — Install the deploy script on EC2

Create `/opt/medguide/deploy.sh` (`sudo nano /opt/medguide/deploy.sh`) and set `REGION`:

```bash
#!/usr/bin/env bash
set -euo pipefail

IMAGE="$1"
REGION="REGION"
PARAM_PATH="/medguide/prod"
ENV_FILE="/opt/medguide/app.env"
NAME="medguide"

aws ecr get-login-password --region "$REGION" \
  | docker login --username AWS --password-stdin "${IMAGE%%/*}"

aws ssm get-parameters-by-path --path "$PARAM_PATH" --with-decryption --region "$REGION" \
  --query 'Parameters[*].[Name,Value]' --output text \
  | awk -F'\t' '{ n=$1; sub(".*/", "", n); print n "=" $2 }' > "$ENV_FILE.tmp"
chmod 600 "$ENV_FILE.tmp"
mv "$ENV_FILE.tmp" "$ENV_FILE"

docker pull "$IMAGE"
docker rm -f "$NAME" 2>/dev/null || true
docker run -d --name "$NAME" --restart unless-stopped \
  -p 8000:8000 \
  --env-file "$ENV_FILE" \
  -e MEMORY_DB_PATH=/data/medical_memory.db \
  -v /opt/medguide/data:/data \
  "$IMAGE"

for _ in $(seq 1 30); do
  if curl -fsS http://127.0.0.1:8000/api/health; then
    docker image prune -af --filter "until=168h" >/dev/null || true
    exit 0
  fi
  sleep 2
done

echo "Health check failed" >&2
docker logs --tail 100 "$NAME" >&2
exit 1
```

```bash
sudo chmod 750 /opt/medguide/deploy.sh
```

---

## Step 6 — Let GitHub Actions into AWS with OIDC (no access keys)

### 6.1 Add the GitHub identity provider (once per AWS account)

IAM → Identity providers → Add provider:

- Type: **OpenID Connect**
- Provider URL: `https://token.actions.githubusercontent.com`
- Audience: `sts.amazonaws.com`

### 6.2 Create the deploy role

IAM → Roles → Create role → **Custom trust policy**. Name: `GitHubActionsMedGuideDeploy`.

Trust policy — only pushes to `main` of your repo can assume it:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Principal": {
        "Federated": "arn:aws:iam::ACCOUNT_ID:oidc-provider/token.actions.githubusercontent.com"
      },
      "Action": "sts:AssumeRoleWithWebIdentity",
      "Condition": {
        "StringEquals": {
          "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
          "token.actions.githubusercontent.com:sub": "repo:GITHUB_REPO:ref:refs/heads/main"
        }
      }
    }
  ]
}
```

Permissions (inline policy) — push to one ECR repo, run commands on one instance:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": "ecr:GetAuthorizationToken",
      "Resource": "*"
    },
    {
      "Effect": "Allow",
      "Action": [
        "ecr:BatchCheckLayerAvailability",
        "ecr:InitiateLayerUpload",
        "ecr:UploadLayerPart",
        "ecr:CompleteLayerUpload",
        "ecr:PutImage",
        "ecr:BatchGetImage",
        "ecr:GetDownloadUrlForLayer"
      ],
      "Resource": "arn:aws:ecr:REGION:ACCOUNT_ID:repository/medguide"
    },
    {
      "Effect": "Allow",
      "Action": "ssm:SendCommand",
      "Resource": [
        "arn:aws:ec2:REGION:ACCOUNT_ID:instance/INSTANCE_ID",
        "arn:aws:ssm:REGION::document/AWS-RunShellScript"
      ]
    },
    {
      "Effect": "Allow",
      "Action": "ssm:GetCommandInvocation",
      "Resource": "*"
    }
  ]
}
```

Copy the role ARN.

---

## Step 7 — Configure the GitHub repository

GitHub repo → **Settings → Secrets and variables → Actions → Variables** tab (these are identifiers, not secrets):

| Variable | Value |
|----------|-------|
| `AWS_REGION` | `REGION` |
| `AWS_ROLE_ARN` | `arn:aws:iam::ACCOUNT_ID:role/GitHubActionsMedGuideDeploy` |
| `ECR_REPOSITORY` | `medguide` |
| `EC2_INSTANCE_ID` | `INSTANCE_ID` |

No GitHub **secrets** are needed for this pipeline.

---

## Step 8 — Add the workflow

Create `.github/workflows/deploy.yml`:

```yaml
name: Build and deploy

on:
  push:
    branches: [main]
  workflow_dispatch:

permissions:
  id-token: write
  contents: read

concurrency:
  group: deploy-prod
  cancel-in-progress: false

jobs:
  build-and-deploy:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4

      - uses: aws-actions/configure-aws-credentials@v4
        with:
          role-to-assume: ${{ vars.AWS_ROLE_ARN }}
          aws-region: ${{ vars.AWS_REGION }}

      - id: ecr
        uses: aws-actions/amazon-ecr-login@v2

      - name: Build and push image
        run: |
          IMAGE="${{ steps.ecr.outputs.registry }}/${{ vars.ECR_REPOSITORY }}:${{ github.sha }}"
          docker build -t "$IMAGE" .
          docker push "$IMAGE"
          echo "IMAGE=$IMAGE" >> "$GITHUB_ENV"

      - name: Deploy to EC2 via SSM
        env:
          INSTANCE_ID: ${{ vars.EC2_INSTANCE_ID }}
        run: |
          CMD_ID=$(aws ssm send-command \
            --instance-ids "$INSTANCE_ID" \
            --document-name AWS-RunShellScript \
            --comment "deploy ${GITHUB_SHA::7}" \
            --parameters "{\"commands\":[\"/opt/medguide/deploy.sh $IMAGE\"]}" \
            --query Command.CommandId --output text)

          for _ in $(seq 1 60); do
            STATUS=$(aws ssm get-command-invocation --command-id "$CMD_ID" --instance-id "$INSTANCE_ID" \
              --query Status --output text 2>/dev/null || echo Pending)
            case "$STATUS" in
              Pending|InProgress|Delayed) sleep 10 ;;
              *) break ;;
            esac
          done

          aws ssm get-command-invocation --command-id "$CMD_ID" --instance-id "$INSTANCE_ID" \
            --query '[StandardOutputContent, StandardErrorContent]' --output text
          echo "Deploy status: $STATUS"
          test "$STATUS" = "Success"
```

Commit and push:

```bash
git add Dockerfile .dockerignore app/agent.py .github/workflows/deploy.yml
git commit -m "Add CI/CD deployment to EC2 via ECR and SSM"
git push origin main
```

- [ ] GitHub → **Actions** tab shows the run green.

---

## Step 9 — Verify

```bash
curl http://EC2_PUBLIC_IP:8000/api/health
```

| Check | How |
|-------|-----|
| App up | Health returns OK; UI loads at `http://EC2_PUBLIC_IP:8000` |
| Auth | Chat without token → `401`; with `Authorization: Bearer <API_TOKEN>` → answer |
| RAG | Question from the medical book returns PDF `sources` |
| Persistence | Redeploy (push an empty commit), conversation with same `X-Conversation-ID` continues |
| Logs | Session Manager → `docker logs -f medguide` |

Camera/microphone features need **HTTPS**; they will not work over plain `http://IP:8000`. See step 11.

---

## Step 10 — Rollback

Every image is tagged with its commit SHA. To roll back, run the deploy script with an older tag:

```bash
aws ssm send-command --region REGION \
  --instance-ids INSTANCE_ID \
  --document-name AWS-RunShellScript \
  --parameters '{"commands":["/opt/medguide/deploy.sh ACCOUNT_ID.dkr.ecr.REGION.amazonaws.com/medguide:OLD_SHA"]}'
```

Or `git revert` the bad commit and push — the pipeline redeploys.

---

## Step 11 — Production hardening (next)

Follow Phases 3–5 of [CLOUD.md](./CLOUD.md):

- [ ] ALB + ACM certificate + Route 53 domain → HTTPS; then restrict the EC2 security group so port 8000 accepts traffic only from the ALB.
- [ ] Update `/medguide/prod/ALLOWED_ORIGINS` to the HTTPS domain and redeploy.
- [ ] CloudWatch alarms; nightly backup of `/opt/medguide/data/medical_memory.db` to S3.
- [ ] Add a test/lint job before `build-and-deploy` in the workflow.

---

## Appendix — Tutorial variant (Docker Hub + self-hosted runner)

If you follow the original tutorial instead, apply these fixes:

| Tutorial step | Fix |
|---------------|-----|
| Port 8501 | This app uses **8000** (8501 is Streamlit). Open 8000 in the security group and use `-p 8000:8000`. |
| Docker Hub repo | Make it **private**; log in with a Docker Hub **access token** stored as GitHub secret `DOCKERHUB_TOKEN`, not your password. |
| IAM user with `AmazonEC2FullAccess` | Not needed — the self-hosted runner already runs on the instance. Don't create access keys. |
| App keys as GitHub secrets | Prefer SSM Parameter Store (step 3) read on the instance; if you do use GitHub secrets, write them to an `--env-file` with `chmod 600` rather than `-e KEY=value` flags. |
| Self-hosted runner on prod EC2 | Only acceptable for a **private** repo; on a public repo, a fork PR could run code on your server. Install the runner as a service (`sudo ./svc.sh install && sudo ./svc.sh start`). |
| Container restarts | Use `--restart unless-stopped` and the `/data` volume from step 5. |
