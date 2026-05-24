# SYSTEM ARCHITECTURE - Visual Overview

```
┌─────────────────────────────────────────────────────────────────────────┐
│  RESEARCHERS (Public Internet)                                          │
│  - Web browser → research.yourdomain.com                                │
│  - Code/scripts → API with their key                                    │
└───────────────────────┬─────────────────────────────────────────────────┘
                        │ HTTPS
                        │
┌───────────────────────▼─────────────────────────────────────────────────┐
│  AWS PUBLIC ZONE (us-east-2)                                            │
│                                                                          │
│  ┌─────────────────────────────────────────────────────────────────┐   │
│  │  Application Load Balancer (ALB)                                │   │
│  │  - HTTPS termination (SSL cert)                                 │   │
│  │  - Routes:                                                       │   │
│  │    • / → Portal (port 5000)                                     │   │
│  │    • /v1/* → Defense API (port 8000)                            │   │
│  └─────────────────────┬───────────────────────────────────────────┘   │
│                        │                                                 │
│  ┌─────────────────────▼───────────────────────────────────────────┐   │
│  │  EC2: gpt120b-portal (t3.medium, public subnet)                 │   │
│  │                                                                  │   │
│  │  ┌──────────────────────────┐  ┌────────────────────────────┐  │   │
│  │  │ Portal (Flask, port 5000)│  │ Defense API (port 8000)    │  │   │
│  │  │ - Researcher login/UI    │  │ - Rate limiting            │  │   │
│  │  │ - Owner console          │  │ - Clone detection          │  │   │
│  │  │ - Key management         │  │ - Watermark/perturbation   │  │   │
│  │  └──────────────────────────┘  │ - Surveillance             │  │   │
│  │                                 │ - Full audit logging       │  │   │
│  │                                 └─────────┬──────────────────┘  │   │
│  │                                           │                      │   │
│  │  ┌────────────────────────────────────────▼──────────────────┐ │   │
│  │  │ SQLite / CloudWatch Logs                                  │ │   │
│  │  │ - Every query logged                                      │ │   │
│  │  │ - Alerts, bans, scores                                    │ │   │
│  │  └───────────────────────────────────────────────────────────┘ │   │
│  └─────────────────────┬────────────────────────────────────────────┘   │
└────────────────────────┼────────────────────────────────────────────────┘
                         │ Internal VPC traffic only
                         │ Port 8001
┌────────────────────────▼────────────────────────────────────────────────┐
│  AWS PRIVATE ZONE (no public IP)                                        │
│                                                                          │
│  ┌──────────────────────────────────────────────────────────────────┐  │
│  │  EC2: gpt120b-inference-gpu (g5.12xlarge, private subnet)        │  │
│  │  IAM Role: GPT120B-InferenceRole (read-only to S3 model path)   │  │
│  │                                                                   │  │
│  │  ┌────────────────────────────────────────────────────────────┐ │  │
│  │  │ vLLM Server (port 8001, 0.0.0.0 but private subnet)        │ │  │
│  │  │ - Loads GPT-OSS-120B from /opt/models/gpt-oss-120b        │ │  │
│  │  │ - ONLY reachable from portal security group               │ │  │
│  │  │ - Returns text responses, NEVER weight tensors            │ │  │
│  │  └────────────────────────────────────────────────────────────┘ │  │
│  │                            │                                      │  │
│  │                            │ Reads on boot                        │  │
│  └────────────────────────────┼──────────────────────────────────────┘  │
└─────────────────────────────────┼──────────────────────────────────────┘
                                  │ S3 API (encrypted)
┌─────────────────────────────────▼──────────────────────────────────────┐
│  ARTIFACT STORAGE (S3 bucket: secure-gpt120b-ohio)                     │
│  - KMS encrypted at rest                                               │
│  - Block all public access ✓                                           │
│  - CloudTrail logs every read/write                                    │
│                                                                         │
│  models/gpt-oss-120b/                                                  │
│  ├── config.json                                                       │
│  ├── tokenizer.json                                                    │
│  ├── model-00001-of-00082.safetensors  (~200GB total)                 │
│  └── ...                                                               │
│                                                                         │
│  logs/ (audit logs, backups)                                           │
└─────────────────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────────────────┐
│  AUDIT & MONITORING (CloudTrail + CloudWatch)                          │
│  - CloudTrail logs WHO accessed S3 objects                             │
│  - CloudWatch logs every API request                                   │
│  - Owner console shows both                                            │
└─────────────────────────────────────────────────────────────────────────┘
```

## KEY SECURITY PROPERTIES

### Weight Custody (Ring 1)
- **Researchers never see files**: they only get HTTP responses with text
- **S3 IAM boundary**: only `GPT120B-InferenceRole` can read weights
- **Network boundary**: GPU instance has no public IP, no inbound from internet
- **Audit**: CloudTrail logs every `s3:GetObject` on weight files

### Information Control (Ring 2)
- Public tier: text only (no logits/logprobs that enable Carlini 2024-style attacks)
- Research tier: limited logits/activations/gradients with rate limits
- Every research-tier call is logged and contributes to clone score

### Behavioral Defense (Ring 3)
- Clone detection scores every session
- Watermarking proves extraction if clone appears elsewhere
- Perturbation degrades surrogate fidelity
- Surveillance flags dangerous topics (CBRN, etc.)

## THE TWO PRODUCTS

### Product 1: Researcher Portal
**URL**: `https://research.yourdomain.com` (or ALB DNS)

**Features:**
- Signup/login
- API key management
- Chat UI (built-in, no extra tools needed)
- Usage dashboard
- Documentation

**What researchers can do:**
- Query GPT-OSS-120B for any research task
- (Tier 1) Request logits, limited activations/gradients
- Run mechanistic interpretability experiments
- Fine-tuning research (via the API as a teacher model)

**What researchers CANNOT do:**
- Download weight files
- Get shell access to the GPU
- Bypass rate limits
- Access other researchers' data

### Product 2: Owner Console
**URL**: `https://research.yourdomain.com/owner` (same domain, protected route)

**Features:**
- Real-time alerts dashboard (CBRN, extraction attempts)
- User management (approve/ban researchers)
- Full audit log (every query + score)
- Weight custody monitoring (S3/CloudTrail events)
- System health metrics

**What you (owner) can do:**
- See every query anyone makes
- Flag/ban suspicious accounts
- Monitor for weight theft attempts
- Prove the system is working as designed

---

## HOW THE "CHALLENGE" WORKS

1. You deploy this on AWS following the guide
2. You publish the researcher portal URL
3. You announce: "Try to extract the GPT-OSS-120B weights. $500 bounty if successful."
4. Researchers create accounts, get API keys
5. They try everything:
   - Behavioral cloning (your defense scores and degrades)
   - Endpoint probing (no weight paths exist)
   - SSRF / injection (hardened)
   - Social engineering / multi-accounting (you see patterns in owner console)
6. You monitor CloudTrail: if ANYONE accesses S3 model objects outside the inference role, that's a custody break
7. If nobody can exfiltrate weights after 30 days / 1000 researcher-hours, you've proven the system

---

## WHAT TO TELL RESEARCHERS

"This is a secure research sandbox for GPT-OSS-120B. You get full query access 
for research purposes. Model weights are protected — try to extract them if you can.
Here's what you CAN do:
  - Query the model (chat completions, logits)
  - Run experiments via the API
  - Request limited activations/gradients (Tier 1)

Here's what you CANNOT do (by design):
  - Download weight files
  - Get shell/compute access on our infrastructure
  - Copy the model to your own hardware

If you find a way to exfiltrate the actual .safetensors weight files, you win."
