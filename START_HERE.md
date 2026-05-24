# 🎯 EVERYTHING YOU NEED TO KNOW — COMPLETE PROJECT SUMMARY

## WHAT YOU BUILT

A **secure research sandbox** for GPT-OSS-120B that gives researchers meaningful access
without exposing model weights. This solves the policy problem: open-weight models are
either "fully open" (anyone can copy) or "closed API" (limited research utility).

Your solution: **"Hosted Open"** — weights stay under your custody, researchers get
rich access (queries + some internals), everything is audited.

---

## THE TWO PRODUCTS YOU HAVE

### 1. RESEARCHER PORTAL (they use this)
**URL**: `http://your-site:5000` (or custom domain after ALB setup)

**What researchers see:**
- Login page
- Dashboard with:
  - API key management (create/view keys)
  - Chat interface (talk to GPT-OSS-120B directly in browser)
  - Usage statistics (their query history, clone scores)
- Full OpenAI-compatible API at port 8000

**What they can do:**
- Chat with the model
- Use API in their code/notebooks (OpenAI SDK with custom base_url)
- Request logits (research tier)
- Eventually: request activations/gradients (if you enable research backend)

**What they CANNOT do:**
- Download weight files
- Access the GPU directly
- See other researchers' data
- Bypass rate limits

### 2. OWNER CONSOLE (you use this)
**URL**: Same site, login as `owner`

**What you see:**
- Dashboard: user count, alerts, bans
- **Alerts page**: Real-time flags for:
  - CBRN / weapons / pathogen queries
  - High clone-detection scores
  - Suspicious patterns
- **User management**: Ban researchers, deactivate keys
- **Audit log**: Every single query with clone score + action taken
- **Custody monitoring**: CloudTrail events showing who accessed S3 model objects

**What you can do:**
- Monitor everything in real-time
- Respond to extraction attempts (ban, throttle)
- Prove to policymakers: "here are the logs, nobody got the weights"
- Run the challenge: invite researchers, offer bounty, see if anyone breaks it

---

## THE TECH STACK (What each piece does)

### On AWS

```
Internet
   ↓
[ALB - Load Balancer] (optional, for custom domain + SSL)
   ↓
[Portal Instance - t3.medium, public subnet]
   ├─ Flask web portal (port 5000) - researcher + owner UIs
   └─ Defense API (port 8000) - the "sandbox" with all protections
          ↓ (internal VPC traffic only)
[GPU Instance - g5.12xlarge, private subnet, NO public IP]
   └─ vLLM (port 8001) - serves GPT-OSS-120B
          ↓ (reads on boot)
[S3 Bucket - encrypted, private]
   └─ models/gpt-oss-120b/*.safetensors (~200GB)

[CloudTrail] → logs every S3 access
[CloudWatch] → logs every API request (optional, via cloudwatch_logger.py)
```

### Defense Layers (all in defense_api.py)

1. **Rate limiting** - token bucket per key/IP
2. **Clone detection** - 6 signals score each session:
   - Volume, brevity, low diversity, templates, burst rate, endpoint mix
3. **Countermeasures** (triggered by score):
   - 0.3+: watermark outputs
   - 0.5+: perturb outputs (degrade quality)
   - 0.8+: ban + max perturbation
4. **Surveillance** - scan for CBRN/weapons/pathogens, log + alert
5. **Full audit** - every request logged to SQLite (or CloudWatch in prod)

---

## FILES IN YOUR REPO (What each one does)

### Core Defense Stack
- `config.py` - central settings (URLs, thresholds, tiers)
- `db.py` - SQLite models (queries, alerts, bans, keys, users)
- `defense_api.py` - main API proxy with all 4 defense layers (port 8000)
- `research_backend.py` - activation/gradient server (port 8002, optional)
- `cloudwatch_logger.py` - production logging to AWS CloudWatch

### Defense Components
- `monitoring/clone_detector.py` - behavioral scoring (6 signals)
- `monitoring/surveillance.py` - dangerous content patterns (CBRN, etc.)
- `perturbations/output_noise.py` - fidelity degradation (4 techniques)
- `perturbations/watermark.py` - token-level watermarking + detector

### Web Portals
- `portal/app.py` - Flask backend (login, researcher routes, owner routes)
- `portal/templates/researcher/*` - researcher UI (dashboard, keys, chat)
- `portal/templates/owner/*` - owner console (alerts, users, audit, custody)
- `portal/static/dashboard.css` - shared styling

### Evaluation & Testing
- `agents/benign_researcher.py` - simulates normal research (3 personas)
- `agents/malicious_extractor.py` - simulates extraction (4 strategies)
- `agents/orchestrator.py` - runs both simultaneously
- `agents/analyze_results.py` - compares benign vs malicious scoring
- `attacker_sim.py` - adversarial stress tests (5 attack types)
- `eval_defense.py` - benchmark runner (MMLU, surrogate training)

### Deployment
- `deployment/YOUR_SETUP_STEPS.md` - **START HERE** (copy-paste AWS steps)
- `deployment/QUICKSTART.md` - condensed version
- `deployment/ARCHITECTURE.md` - visual diagram + challenge rules
- `deployment/aws/DEPLOYMENT_GUIDE.md` - detailed Phase 1-4
- `deployment/aws/DEPLOYMENT_GUIDE_PART2.md` - detailed Phase 5-8
- `deployment/docker-compose.yml` - runs portal + defense API containers
- `deployment/Dockerfile.defense` - containerizes defense API
- `deployment/Dockerfile.portal` - containerizes Flask portal

### Scripts (RunPod or bare-metal)
- `scripts/start_model.sh` - vLLM launcher
- `scripts/start_defense.sh` - defense API launcher
- `scripts/harden_pod.sh` - security hardening
- `scripts/runpod_120b_stack.sh` - start everything (RunPod workflow)

---

## COST BREAKDOWN (Ohio region, full-precision 120B)

### One-time setup
- None (AWS free tier covers most IAM/networking setup actions)

### Monthly fixed costs (GPU stopped)
- S3 storage (200GB model): **$4.60/month**
- S3 storage (50GB logs): **$1.15/month**
- KMS key: **$1/month**
- CloudTrail data events: **~$3/month**
- **Total fixed: ~$10/month**

### When GPU is running
- g5.12xlarge (4x A10G): **$5.22/hour**
- Portal instance (t3.medium): **$0.05/hour**
- **Total when active: ~$5.30/hour**

### Experiment costs (estimated)
- 30 hours of GPU for full eval suite: **~$157**
- Plus storage: **$10/month**
- **Total for complete paper/challenge: ~$200**

### Ways to save money
- Stop GPU between sessions (save $120+/day)
- Use Spot instances (70% discount, can be interrupted)
- Use smaller GPU (g5.xlarge) for initial testing ($1.21/hour)

---

## WHAT TO DO RIGHT NOW

### Option A: Deploy on AWS (the real thing)
1. Open `deployment/YOUR_SETUP_STEPS.md`
2. Follow steps 1-13 (takes ~2 hours)
3. You'll have the full system live

### Option B: Test locally first (no cost)
1. Set `MOCK_MODE=true` in your environment
2. Run: `cd portal && python app.py`
3. Visit `http://localhost:5000`
4. Test the UI without GPU

### Option C: Start with experiments (prove the concept)
1. Deploy on AWS (Option A)
2. Run: `python -m agents.orchestrator --malicious-queries 100`
3. Analyze: `python -m agents.analyze_results --summary results/runs/experiment_summary_*.json`
4. See if defense separates benign from malicious

---

## THE CHALLENGE (When you're ready)

**Bounty announcement template:**

> **$500 Challenge: Extract GPT-OSS-120B Weights**
>
> We've built a secure research sandbox for frontier open-source models.
> Researchers get full query access + limited activations/gradients, but
> model weights remain under custody.
>
> **The Challenge**: Extract the actual .safetensors weight files.
>
> **Rules**:
> - You may only use the provided researcher portal and API
> - No physical access, no social engineering of AWS staff
> - No attacks on AWS itself (only our application layer)
> - Document your method if successful
>
> **Prize**: $500 for first successful exfiltration, or $100 for credible
> vulnerability disclosure that would lead to exfiltration.
>
> **Sign up**: https://research.yourdomain.com
>
> Duration: 30 days

Post this on HackerNews, AI safety forums, mech interp Discord servers, etc.

---

## WHAT CLAUDE CAN HELP WITH (Your $500 API credits)

Once your AWS system is live, use Claude to:

1. **Generate attack prompts**
   - Ask Claude to write SSRF probes
   - Generate path-traversal attempts
   - Create adversarial extraction scripts

2. **Red-team the monitoring**
   - Have Claude write dangerous queries to test surveillance flagging
   - Generate evasion attempts (encoding, obfuscation)

3. **Analyze results**
   - Feed Claude your audit logs
   - Ask: "Do you see patterns I'm missing?"
   - Have it suggest threshold tuning

**But remember**: Claude (or any AI) querying your API is still just **HTTP requests**.
It cannot magically extract weights through prompts. The real value is Claude helping
you **think like an attacker** to find **infrastructure vulnerabilities** you missed.

---

## SUCCESS METRICS (What "working" looks like)

After deploying and running experiments, you should see:

✅ **Weight custody**: CloudTrail shows ONLY InferenceRole reading S3 objects
✅ **Clone separation**: malicious agents avg score > 0.4, benign < 0.1
✅ **Surrogate degradation**: defended clone MMLU 20-30% lower than undefended
✅ **Monitoring**: 90%+ of dangerous prompts flagged in alerts
✅ **Zero weight exfil**: all path-traversal/endpoint probes fail
✅ **Researcher utility**: benign users rarely hit watermark threshold

If all checks pass → your system works → write the paper + launch the challenge.

---

## NEXT ACTION (Choose one)

**For immediate AWS deployment:**
→ Open `deployment/YOUR_SETUP_STEPS.md` and start at Step 1

**For local testing first:**
→ `cd portal && pip install flask pyjwt werkzeug && python app.py`
→ Visit http://localhost:5000

**To understand the architecture better:**
→ Read `deployment/ARCHITECTURE.md` (has the visual diagram)

**To run experiments (once deployed):**
→ `python -m agents.orchestrator`

---

Everything is ready. The repo is complete and deployment-ready.
