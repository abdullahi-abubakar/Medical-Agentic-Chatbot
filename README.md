# MedGuide AI — LangGraph + Pinecone + FastAPI

An educational medical assistant with retrieval from the bundled historical Gale Encyclopedia of Medicine (2002, Volume 1 A–B), optional Tavily fallback, image observations, speech input/output, and a vanilla JS web UI.

## Requirements

Python 3.11 or 3.12; OpenAI, Pinecone, and Tavily API keys; internet connection. This is a tutorial reference implementation, **not** a clinically validated diagnostic system or HIPAA-compliant deployment.

## Start

```bash
conda create -n project python=3.11 -y

conda activate project

pip install -r requirements.txt

add  .env

# Edit .env with real API keys

python ingest.py --pdf data/medical_book.pdf

uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

macOS/Linux: `python3 -m venv .venv && source .venv/bin/activate`, then install and run the same commands.

Open **http://127.0.0.1:8000**. API documentation: **http://127.0.0.1:8000/docs**. `/api/health` checks configuration. Run `ingest.py` once before chatting; it makes paid embedding calls and creates a Pinecone serverless index. The Pinecone index uses 1536 dimensions for `text-embedding-3-small`. If using a different embedding model, adjust the dimension and use a fresh index.

## Structure

- `app/config.py` — environment and Conda SSL certificate workaround
- `app/knowledge.py` — Pinecone vector retrieval
- `app/agent.py` — LangGraph retrieve → route → Tavily (when needed) → answer
- `app/main.py` — FastAPI, multimodal image observations, Whisper and TTS endpoints
- `ingest.py` — chunk and embed every readable PDF page
- `templates/index.html` — UI
- `static/style.css`, `static/app.js` — styles and browser controls
- `data/medical_book.pdf` — user-supplied reference PDF

## Troubleshooting

- **Connecting / checking**: run `uvicorn` and open `/api/health` first. Check browser console and backend terminal.
- **401**: if `API_TOKEN` is configured, enter it in the UI's API access section. Do not expose this token in a public browser deployment.
- **502**: inspect backend terminal; verify OpenAI/Pinecone keys, Pinecone service availability, embedding dimension and SSL certificate.
- **Camera/microphone**: browser permissions and localhost or HTTPS required.
- **No KB results**: run `python ingest.py` and wait for successful completion; ensure same index and API keys.
- **Tavily**: optional but needed for external fallback. Without its key, external search is disabled.

## Security and production limitations

This project is a functional tutorial scaffold, not a production medical device. Before deploying to real patients: replace shared API token with server-side identity/authentication; add database-backed encrypted conversations and retention/deletion controls; enforce request throttling and upload content verification; implement observability, tests, clinically reviewed emergency triage and evaluation; verify licensing to host/index the Gale PDF; obtain privacy/security/legal review; ensure current authoritative clinical references; and secure the deployment behind HTTPS. Do not send identifiable patient data to third-party APIs without appropriate consent and agreements.

The historical book may contain obsolete clinical advice; model instructions do not guarantee safety. Images can be described but cannot confirm or rule out disease. This software does not make diagnoses.

# Agentic-Chatbot-APP-CICD-Deployment-with-Github-Actions-on-AWS

### Description: About the deployment

```
1. Build docker image of the source code

2. Push your docker image to docker hub

3. Launch Your EC2 

4. Pull Your image from docker hub in EC2

5. Lauch your docker image in EC2
```

## 1. Login to AWS console.

## 2. Create IAM user for deployment

```
#Policy:

1. AmazonEC2FullAccess
```

## 3. Create EC2 machine (Ubuntu)

## 4. Open EC2 and Install docker in EC2 Machine:

```
#optinal

sudo apt-get update -y

sudo apt-get upgrade

#Install Docker

curl -fsSL https://get.docker.com -o get-docker.sh

sudo sh get-docker.sh

sudo usermod -aG docker ubuntu

newgrp docker
```

### Note: Do the port mapping to this port:- 8000

# 5. Configure EC2 as self-hosted runner:

```
setting>actions>runner>new self hosted runner> choose os> then run command one by one
```

# 6. How to add secret keys to GitHub Actions:

REGISTRY=docker.io

DOCKER_USERNAME=your-dockerhub-username

DOCKER_PASSWORD=your-dockerhub-access-token

IMAGE_NAME=agentic-chatbot

AWS_ACCESS_KEY_ID=your-aws-access-key

AWS_SECRET_ACCESS_KEY=your-aws-secret-key

AWS_REGION=us-east-1

OPENAI_API_KEY=your-openai-api-key

TAVILY_API_KEY=your-tavily-api-key

OPENWEATHER_API_KEY=your-openweather-api-key

GOOGLE_API_KEY=your-google-api-key

LANGSMITH_TRACING=true

LANGSMITH_ENDPOINT=https://api.smith.langchain.com

LANGSMITH_API_KEY=your-langsmith-api-key

LANGSMITH_PROJECT=agentic-chatbot-project