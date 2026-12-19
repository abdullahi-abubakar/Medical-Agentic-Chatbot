# MedGuide AI — Cloud deployment guide

This document lists every service involved in running **MedGuide AI** (LangGraph + Pinecone + FastAPI) in production on **AWS**, with a **step-by-step schedule**. It is a tutorial deployment path, not HIPAA-compliant or clinically validated care.

> **Scope:** This guide is for the **Medical-Agentic-Chatbot** app only. Phone automation (ADB / X unfollow scripts) runs on your Mac + Pixel and is **not** deployed to AWS.

---

## Architecture overview

```mermaid
flowchart LR
  subgraph clients [Clients]
    Browser[Browser HTTPS]
  end
  subgraph aws [AWS]
    R53[Route 53]
    ACM[ACM TLS]
    ALB[Application Load Balancer]
    EC2[EC2 Ubuntu]
    EBS[EBS volume]
    SM[Secrets Manager or SSM]
    CW[CloudWatch]
  end
  subgraph external [External APIs]
    OpenAI[OpenAI]
    Pinecone[Pinecone]
    Tavily[Tavily optional]
  end
  Browser --> R53 --> ALB
  ACM --> ALB
  ALB --> EC2
  EC2 --> EBS
  EC2 --> SM
  EC2 --> CW
  EC2 --> OpenAI
  EC2 --> Pinecone
  EC2 --> Tavily
```

**Data on the instance**

| Artifact | Location | Notes |
|----------|----------|--------|
| LangGraph checkpoint / conversations | `medical_memory.db` (SQLite) | Persists on EBS; back up before AMI swaps |
| App code | `/opt/medguide` (example) | Git clone or CI deploy |
| Secrets | `.env` or env from AWS | Never commit to Git |

---

## Service inventory

### Application dependencies (required to function)

| Service | Used for | Config |
|---------|----------|--------|
| **OpenAI** | Chat, embeddings (ingest), vision, Whisper, TTS | `OPENAI_API_KEY`, model env vars |
| **Pinecone** | Vector KB from `data/Medical_book.pdf` | `PINECONE_API_KEY`, `PINECONE_INDEX` |
| **Tavily** | Web fallback in agent graph | `TAVILY_API_KEY` (optional) |

### AWS services (recommended production stack)

| Service | Role | Phase |
|---------|------|-------|
| **IAM** | Users/roles; EC2 instance profile for secrets | 1 |
| **VPC** | Default VPC OK for a single instance; custom VPC for stricter networking | 1 |
| **EC2** | Runs Python + `uvicorn` | 2 |
| **EBS** | Disk for code, SQLite, logs | 2 |
| **Security groups** | SSH (your IP), 80/443 from internet or ALB only | 2 |
| **Elastic IP** | Stable public IP (if not using ALB-only) | 2 |
| **ACM** | TLS certificate | 3 |
| **Route 53** | DNS `api.yourdomain.com` → ALB or EC2 | 3 |
| **Application Load Balancer** | HTTPS, health checks, path to EC2:8000 | 3 |
| **Secrets Manager** or **SSM Parameter Store** | API keys, `API_TOKEN` | 2 |
| **CloudWatch** | Logs and alarms | 4 |
| **S3** (optional) | Backups of `medical_memory.db`, deploy bundles | 4 |
| **ECR + ECS Fargate** (optional) | Replace EC2 with containers | Alternative path |

### On-instance software (not AWS)

| Component | Purpose |
|-----------|---------|
| **Python 3.11+** + venv | Runtime (`requirement.txt`) |
| **systemd** | Process supervisor for `uvicorn` |
| **nginx** (optional) | Reverse proxy on EC2 if you skip ALB |

### Not in current codebase (add only if you scale)

| Service | When |
|---------|------|
| **RDS (PostgreSQL)** | Multiple app instances; replace SQLite |
| **ElastiCache** | Shared cache (not used today) |
| **API Gateway** | Edge auth/throttling in front of ALB |

---

## Environment variables

Create production values in **Secrets Manager** / **SSM**, then load into systemd `EnvironmentFile` or EC2 user data.

```env
OPENAI_API_KEY=
PINECONE_API_KEY=
TAVILY_API_KEY=
PINECONE_INDEX=medical-assistant
OPENAI_CHAT_MODEL=gpt-4o-mini
OPENAI_EMBEDDING_MODEL=text-embedding-3-small
OPENAI_VISION_MODEL=gpt-4o-mini
API_TOKEN=
ALLOWED_ORIGINS=https://your-domain.com
```

| Variable | Notes |
|----------|--------|
| `API_TOKEN` | If set, clients must send `Authorization: Bearer <token>`. Required for any public URL. |
| `ALLOWED_ORIGINS` | Comma-separated CORS origins; must match your HTTPS site. Empty string disables useful browser CORS from other domains. |
| Embedding dimension | Index must match `text-embedding-3-small` (**1536** dims). See README. |

---

## Scheduled rollout (step by step)

Use this as a checklist. Times are suggested sequencing, not calendar deadlines.

### Phase 0 — Accounts and keys (before AWS)

| Step | Action | Done |
|------|--------|------|
| 0.1 | Create OpenAI account; create API key with billing limits | ☐ |
| 0.2 | Create Pinecone account; note **serverless** region | ☐ |
| 0.3 | (Optional) Create Tavily API key | ☐ |
| 0.4 | Clone repo locally; `pip install -r requirement.txt` | ☐ |
| 0.5 | Copy `.env` from README; fill keys | ☐ |
| 0.6 | Run ingest once: `python ingest.py --pdf data/Medical_book.pdf` | ☐ |
| 0.7 | Smoke test locally: `uvicorn app.main:app --host 127.0.0.1 --port 8000` | ☐ |
| 0.8 | Verify `GET /api/health` and one chat from UI | ☐ |
| 0.9 | Generate strong `API_TOKEN`; test with UI API access field | ☐ |

**Exit criteria:** Pinecone index populated; local chat returns answers with PDF sources.

---

### Phase 1 — AWS foundation (Day 1)

| Step | Action | Done |
|------|--------|------|
| 1.1 | Choose region (e.g. `us-east-1`) | ☐ |
| 1.2 | Create IAM role **MedGuideEC2Role** with read access to secrets (SSM/Secrets Manager) | ☐ |
| 1.3 | Store secrets in **Secrets Manager** (or SSM SecureString) | ☐ |
| 1.4 | Register or import domain in **Route 53** (or external DNS you can point later) | ☐ |
| 1.5 | Request **ACM** certificate for `your-domain.com` and `*.your-domain.com` (in same region as ALB) | ☐ |
| 1.6 | Validate ACM via DNS records | ☐ |

**Exit criteria:** TLS cert issued; secrets stored; IAM role ready.

---

### Phase 2 — Compute (Day 1–2)

| Step | Action | Done |
|------|--------|------|
| 2.1 | Launch **EC2**: Ubuntu 22.04, `t3.small` (or larger under load), 20+ GB gp3 EBS | ☐ |
| 2.2 | Attach **MedGuideEC2Role** instance profile | ☐ |
| 2.3 | Security group: **22** from your IP; **8000** from ALB SG only (or 80/443 if nginx on box) | ☐ |
| 2.4 | Allocate **Elastic IP** and associate (if using direct EC2 HTTPS later) | ☐ |
| 2.5 | SSH to instance; install packages: `python3.11-venv`, `git`, `nginx` (optional) | ☐ |
| 2.6 | Clone app to `/opt/medguide`; create venv; `pip install -r requirement.txt` | ☐ |
| 2.7 | Pull secrets into `/opt/medguide/.env` (`chmod 600`) or use startup script from SSM | ☐ |
| 2.8 | **Do not re-run ingest** unless PDF/index changed; Pinecone is already populated from Phase 0 | ☐ |
| 2.9 | Test manually: `uvicorn app.main:app --host 127.0.0.1 --port 8000` on instance | ☐ |

**Exit criteria:** `curl http://127.0.0.1:8000/api/health` on EC2 returns OK.

---

### Phase 3 — Load balancer and HTTPS (Day 2)

| Step | Action | Done |
|------|--------|------|
| 3.1 | Create **Target Group**: HTTP port **8000**, health check path `/api/health` | ☐ |
| 3.2 | Register EC2 instance in target group | ☐ |
| 3.3 | Create **ALB** in public subnets; listeners **443** (ACM cert) → target group | ☐ |
| 3.4 | Optional listener **80** → redirect to **443** | ☐ |
| 3.5 | ALB security group: **443** from `0.0.0.0/0` | ☐ |
| 3.6 | Route 53 **A alias** `api.your-domain.com` → ALB | ☐ |
| 3.7 | Set `ALLOWED_ORIGINS=https://api.your-domain.com` (or UI origin) and redeploy env | ☐ |

**Exit criteria:** `curl https://api.your-domain.com/api/health` succeeds from your laptop.

---

### Phase 4 — Production process and observability (Day 2–3)

| Step | Action | Done |
|------|--------|------|
| 4.1 | Install **systemd** unit (see example below) | ☐ |
| 4.2 | `systemctl enable --now medguide` | ☐ |
| 4.3 | Install **CloudWatch agent**; ship `/var/log` or journald | ☐ |
| 4.4 | Create CloudWatch alarm: target unhealthy, 5xx rate, CPU | ☐ |
| 4.5 | Schedule **EBS snapshots** or nightly **S3** upload of `medical_memory.db` | ☐ |
| 4.6 | Document rollback: previous AMI or `git checkout` + restart | ☐ |

**Exit criteria:** Service survives reboot; logs visible in CloudWatch.

---

### Phase 5 — Hardening and launch (Day 3+)

| Step | Action | Done |
|------|--------|------|
| 5.1 | Confirm `API_TOKEN` enforced; rotate token procedure documented | ☐ |
| 5.2 | Disable password SSH; use key-only; restrict SG to your IP | ☐ |
| 5.3 | Test browser UI over HTTPS; camera/mic require secure context | ☐ |
| 5.4 | Load test lightly; set OpenAI/Pinecone usage alerts | ☐ |
| 5.5 | Privacy review: no PHI without legal/BAA; README limitations acknowledged | ☐ |
| 5.6 | Runbook: renew ACM (auto), rotate keys, restore DB from S3 | ☐ |

**Exit criteria:** Stakeholder sign-off for **educational** demo only.

---

## systemd example

Path: `/etc/systemd/system/medguide.service`

```ini
[Unit]
Description=MedGuide FastAPI
After=network.target

[Service]
User=ubuntu
WorkingDirectory=/opt/medguide
EnvironmentFile=/opt/medguide/.env
ExecStart=/opt/medguide/.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

Use `--workers 1` while LangGraph uses **SQLite** checkpoints. Increase workers only after moving checkpoints to a shared store (e.g. Postgres).

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now medguide
sudo journalctl -u medguide -f
```

---

## ALB health check

| Setting | Value |
|---------|--------|
| Protocol | HTTP |
| Port | 8000 (traffic port) |
| Path | `/api/health` |
| Healthy threshold | 2 |
| Interval | 30 s |

---

## Post-deploy verification

| Check | Command / action |
|-------|------------------|
| Health | `curl -sS https://api.your-domain.com/api/health` |
| Auth | Chat without token → `401` when `API_TOKEN` set |
| RAG | Ask a question that should cite PDF pages in `sources` |
| Tavily | Question outside book; confirm `tools` includes `tavily` if key set |
| Voice | `/api/transcribe` and `/api/speak` with bearer token |
| Persistence | Send chat with `X-Conversation-ID`; confirm thread reuse |

---

## Alternative: ECS Fargate (summary)

| Step | Action |
|------|--------|
| A1 | Add `Dockerfile` (`uvicorn app.main:app --host 0.0.0.0 --port 8000`) |
| A2 | Push image to **ECR** |
| A3 | Fargate service + ALB (same as Phase 3) |
| A4 | Mount **EFS** for SQLite **or** migrate to RDS before scaling tasks > 1 |

---

## Cost and ops notes

- **Pinecone** and **OpenAI** bills are usage-based (ingest + chat traffic).
- **EC2 + ALB** run 24/7 unless you stop the instance or use scheduled scaling.
- Re-run `ingest.py` only when the PDF or embedding model/index dimension changes.

---

## Security disclaimer

From project README: this is a **tutorial scaffold**, not a production medical device. Before real patients: proper identity, encrypted retention, rate limits, clinical review of triage text, PDF licensing, and legal/privacy sign-off. Do not expose `API_TOKEN` in client-side code on public sites.

---

## Related local docs

- [README.md](./README.md) — local setup, troubleshooting, structure
- [app/config.py](./app/config.py) — all settings fields