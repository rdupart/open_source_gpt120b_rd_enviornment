# QUICK START GUIDE - Secure Research Sandbox
# For someone who wants to get this running on AWS in under 2 hours

## OVERVIEW

You're building TWO products:
1. **Researcher Portal** - where researchers log in, get API keys, chat with GPT-OSS-120B
2. **Owner Console** - where YOU monitor alerts, manage users, view audit logs, check custody

The model weights live in **private S3**, only readable by the GPU inference role.

---

## BEFORE YOU START

**What you'll need:**
- AWS account with billing enabled
- ~$200 budget ($6/month storage + $150 for 30 hours of GPU experiments)
- Your region: **us-east-2 (Ohio)** (the guide assumes this)
- The GPT-OSS-120B model weights (~200GB)

**Time estimate:**
- Phase 1-3 (Storage, IAM, Network): 45 minutes
- Phase 4-5 (Deploy services): 60 minutes  
- Testing: 15 minutes

---

## PHASE 1: STORAGE (15 min)

1. **Create KMS key**
   - KMS Console → Create key → Symmetric, Alias: `gpt120b-weights-key`
   - Save the key ARN

2. **Create S3 bucket**
   - S3 Console → Create bucket
   - Name: `secure-gpt120b-ohio` (change if taken)
   - Region: us-east-2
   - Block ALL public access ✓
   - Encryption: SSE-KMS, select your key
   - Versioning: Enable
   - Create folders: `models/gpt-oss-120b/`, `logs/`, `backups/`

3. **Enable CloudTrail audit**
   - CloudTrail → Create trail: `gpt120b-custody-audit`
   - Data events: Yes, S3, select your bucket, Read+Write

4. **Upload model weights**
   ```bash
   # On a machine with good bandwidth (or an EC2 instance)
   pip install huggingface_hub awscli
   huggingface-cli login
   huggingface-cli download openai/gpt-oss-120b --local-dir ./gpt-oss-120b
   aws s3 sync ./gpt-oss-120b s3://secure-gpt120b-ohio/models/gpt-oss-120b/ --region us-east-2
   ```

---

## PHASE 2: IAM (15 min)

1. **Inference role policy** (read weights only)
   - IAM → Policies → Create → JSON → paste from `deployment/aws/DEPLOYMENT_GUIDE.md` Step 2.1
   - Name: `GPT120B-InferenceReadOnly`

2. **Inference role**
   - IAM → Roles → Create → EC2 trusted entity
   - Attach: `GPT120B-InferenceReadOnly`
   - Name: `GPT120B-InferenceRole`

3. **Update KMS key policy**
   - KMS → Your key → Key policy → Edit
   - Add inference role as a key user (see Step 2.3 in guide)

4. **Control plane role** (no weight access)
   - Create policy: `GPT120B-ControlPlanePolicy` (CloudWatch + CloudTrail read)
   - Create role: `GPT120B-ControlPlaneRole` with that policy

---

## PHASE 3: NETWORK (15 min)

**If you have a default VPC:** Skip to security groups.

**Otherwise:**
1. VPC → Create VPC: `gpt120b-vpc` (10.0.0.0/16)
2. Create subnets:
   - Public: `gpt120b-public-1a` (10.0.1.0/24)
   - Private: `gpt120b-private-1a` (10.0.10.0/24)
3. Internet Gateway: `gpt120b-igw`, attach to VPC
4. NAT Gateway: in public subnet
5. Route tables:
   - Public RT: 0.0.0.0/0 → IGW, associate public subnet
   - Private RT: 0.0.0.0/0 → NAT, associate private subnet

**Security Groups:**
1. `gpt120b-alb-sg`: Inbound HTTP/HTTPS from 0.0.0.0/0
2. `gpt120b-portal-sg`: Inbound 5000, 8000 from ALB SG
3. `gpt120b-inference-sg`: Inbound 8001 from portal SG ONLY

---

## PHASE 4: LAUNCH GPU (30 min)

1. **EC2 → Launch Instance**
   - Name: `gpt120b-inference-gpu`
   - AMI: Deep Learning AMI GPU PyTorch
   - Type: **g5.12xlarge** (~$5.22/hour)
   - Key pair: create/select
   - Network: **private subnet**, no public IP
   - Security group: `gpt120b-inference-sg`
   - IAM role: `GPT120B-InferenceRole`
   - Storage: 500 GB
   - User data:
     ```bash
     #!/bin/bash
     pip install vllm boto3
     aws s3 sync s3://secure-gpt120b-ohio/models/gpt-oss-120b /opt/models/gpt-oss-120b --region us-east-2
     echo "done" > /tmp/setup_done.txt
     ```
   - Launch

2. **Connect via SSM Session Manager** (no SSH needed)
   ```bash
   aws ssm start-session --target i-YOUR-INSTANCE-ID --region us-east-2
   ```

3. **Wait for weights to download** (check `/tmp/setup_done.txt`)

4. **Start vLLM**
   ```bash
   python -m vllm.entrypoints.openai.api_server \
       --model /opt/models/gpt-oss-120b \
       --port 8001 \
       --host 0.0.0.0 \
       --dtype bfloat16 \
       --gpu-memory-utilization 0.90 \
       --tensor-parallel-size 4 \
       --trust-remote-code
   ```

5. **Leave this running** (or set up systemd service)

---

## PHASE 5: LAUNCH PORTAL (30 min)

1. **EC2 → Launch Instance**
   - Name: `gpt120b-portal`
   - AMI: Amazon Linux 2023
   - Type: t3.medium
   - Network: **public subnet**, auto-assign public IP
   - Security group: `gpt120b-portal-sg`
   - IAM role: `GPT120B-ControlPlaneRole`
   - Storage: 50 GB
   - User data:
     ```bash
     #!/bin/bash
     yum update -y
     yum install -y docker git
     systemctl start docker
     curl -L "https://github.com/docker/compose/releases/download/v2.20.0/docker-compose-$(uname -s)-$(uname -m)" -o /usr/local/bin/docker-compose
     chmod +x /usr/local/bin/docker-compose
     ```
   - Launch

2. **Upload code**
   ```powershell
   # From your PC
   cd c:\Users\rsocc\Downloads\open_source_gpt120b_rd_enviornment
   tar -czf sandbox.tar.gz *
   scp -i your-key.pem sandbox.tar.gz ec2-user@PORTAL-PUBLIC-IP:/opt/
   ```

3. **SSH to portal instance**
   ```bash
   ssh -i your-key.pem ec2-user@PORTAL-PUBLIC-IP
   cd /opt
   tar -xzf sandbox.tar.gz
   ```

4. **Edit docker-compose.yml**
   ```bash
   cd deployment
   nano docker-compose.yml
   ```
   - Replace `GPU-PRIVATE-IP` with the private IP of your GPU instance
   - Generate secrets: `python3 -c "import secrets; print(secrets.token_hex(32))"`
   - Set `FLASK_SECRET`, `JWT_SECRET`, `OWNER_PASSWORD`

5. **Start services**
   ```bash
   docker-compose up -d
   docker-compose logs -f
   ```

---

## PHASE 6: TEST IT (15 min)

1. **Visit portal**
   - Go to `http://PORTAL-PUBLIC-IP:5000`
   - Login: `owner` / `(your OWNER_PASSWORD)`
   - This is YOUR console

2. **Create researcher account**
   - In owner console, you can create users (or have them self-register if you add that feature)
   - For now, use portal backend to add:
     ```bash
     docker-compose exec portal python
     >>> from app import create_user
     >>> create_user("researcher1", "testpass123", "researcher")
     ```

3. **Login as researcher**
   - Logout, login as `researcher1`
   - Go to API Keys → Create key
   - Copy the key

4. **Test chat**
   - In researcher portal, go to Chat
   - Paste your API key
   - Send a message to GPT-OSS-120B

5. **Check owner console**
   - Login as owner again
   - Go to Audit Log → see your query
   - Go to Alerts → see if any flags triggered

---

## OPTIONAL: ADD LOAD BALANCER & DOMAIN

See `deployment/aws/DEPLOYMENT_GUIDE_PART2.md` for:
- Application Load Balancer setup
- SSL certificate (ACM)
- Route 53 / custom domain
- CloudFront distribution

---

## COST MANAGEMENT

**To avoid surprise bills:**
1. **Stop GPU instance when not using it**
   - EC2 → select instance → Instance state → Stop
   - You only pay for storage (~$5) when stopped
   - Start again when you need it

2. **Set up billing alerts**
   - Billing Console → Budgets → Create budget
   - Set alert at $50, $100, $150

3. **Use Spot instances** for GPU (70% cheaper, can be interrupted)

---

## SECURITY VERIFICATION CHECKLIST

Before calling it "secure," verify:

- [ ] S3 bucket has "Block all public access" enabled
- [ ] CloudTrail is logging S3 data events
- [ ] Inference role can ONLY read `models/gpt-oss-120b/*`
- [ ] Portal role CANNOT read model weights (test with `aws s3 ls`)
- [ ] GPU instance has NO public IP
- [ ] GPU instance security group ONLY allows portal IP
- [ ] vLLM port 8001 is NOT in ALB listeners (only 5000, 8000)
- [ ] Secrets in docker-compose are NOT defaults

---

## TROUBLESHOOTING

**vLLM won't start**
- Check GPU memory: `nvidia-smi`
- Check if weights downloaded: `ls -lh /opt/models/gpt-oss-120b/`
- Reduce `--gpu-memory-utilization` to 0.85

**Portal can't reach vLLM**
- Check security group rules
- Ping from portal: `telnet GPU-PRIVATE-IP 8001`
- Check vLLM logs

**S3 access denied**
- Verify IAM role is attached to instance
- Check KMS key policy includes the role
- Test manually: `aws s3 ls s3://secure-gpt120b-ohio/models/gpt-oss-120b/ --region us-east-2`

**CloudTrail not logging**
- Wait 15 minutes (CloudTrail has delay)
- Check trail is enabled
- Verify data events are configured for your bucket

---

## NEXT STEPS

1. Run the benign vs malicious agent experiments (see `agents/orchestrator.py`)
2. Invite researchers to test
3. Monitor owner console for alerts
4. Check CloudTrail regularly for unexpected S3 access
5. When ready: launch the "challenge" with a bounty for anyone who can exfiltrate weights

---

For detailed step-by-step instructions, see:
- `deployment/aws/DEPLOYMENT_GUIDE.md` (Phases 1-4)
- `deployment/aws/DEPLOYMENT_GUIDE_PART2.md` (Phases 5-8)
