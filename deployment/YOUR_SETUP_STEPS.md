# YOUR COMPLETE AWS SETUP STEPS (Copy-Paste Checklist)

## WHAT YOU'RE ABOUT TO BUILD

- **Model storage**: GPT-OSS-120B weights (~200GB) in encrypted S3
- **GPU inference**: g5.12xlarge running vLLM in a private network
- **Two web apps**: Researcher portal (public) + Owner console (you only)
- **Cost**: ~$6/month storage, ~$5/hour when GPU is running

---

## STEP-BY-STEP (Do these in order)

### 1. CREATE S3 BUCKET (5 minutes)

AWS Console → S3 → Create bucket:
- Name: `secure-gpt120b-ohio` (or adjust if taken)
- Region: **us-east-2** (Ohio)
- **Block ALL public access**: ✓ (CRITICAL)
- Versioning: Enable
- Encryption: SSE-KMS → Create new key
  - When prompted, name the key: `gpt120b-weights-key`
- Create bucket

After creation:
- Click into the bucket
- Create folder: `models/gpt-oss-120b`
- **SAVE the KMS key ARN** (you'll need it for IAM)

### 2. ENABLE CLOUDTRAIL (5 minutes)

AWS Console → CloudTrail → Create trail:
- Name: `gpt120b-audit`
- Storage: Create new S3 bucket (let AWS name it)
- Data events: ✓ Enable
  - Add S3: select `secure-gpt120b-ohio`, Read+Write
- Create trail

This logs every access to your model weights.

### 3. UPLOAD MODEL WEIGHTS (30-60 minutes)

On a machine with good internet (or launch a temporary EC2 t3.xlarge):

```bash
# Install tools
pip install huggingface_hub awscli

# Login to HuggingFace
huggingface-cli login
# Paste your HF token

# Download GPT-OSS-120B (~200GB, takes 20-40 min)
huggingface-cli download openai/gpt-oss-120b --local-dir ./gpt-oss-120b

# Upload to S3 (takes 30-60 min on fast connection)
aws s3 sync ./gpt-oss-120b s3://secure-gpt120b-ohio/models/gpt-oss-120b/ --region us-east-2
```

### 4. CREATE IAM ROLES (10 minutes)

#### A) Inference Role (can read weights)

IAM → Policies → Create policy → JSON:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": ["s3:GetObject", "s3:ListBucket"],
      "Resource": [
        "arn:aws:s3:::secure-gpt120b-ohio/models/gpt-oss-120b/*",
        "arn:aws:s3:::secure-gpt120b-ohio"
      ]
    },
    {
      "Effect": "Allow",
      "Action": ["kms:Decrypt", "kms:DescribeKey"],
      "Resource": "YOUR-KMS-KEY-ARN-FROM-STEP-1"
    }
  ]
}
```

- Name: `GPT120B-InferenceReadOnly`
- Create policy

IAM → Roles → Create role:
- Trusted entity: EC2
- Attach: `GPT120B-InferenceReadOnly`
- Name: `GPT120B-InferenceRole`
- Create role

#### B) Portal Role (CANNOT read weights)

IAM → Policies → Create policy → JSON:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents"],
      "Resource": "arn:aws:logs:us-east-2:*:log-group:/aws/gpt120b/*"
    },
    {
      "Effect": "Allow",
      "Action": ["cloudtrail:LookupEvents"],
      "Resource": "*"
    }
  ]
}
```

- Name: `GPT120B-ControlPlanePolicy`
- Create policy

IAM → Roles → Create role:
- Trusted entity: EC2
- Attach: `GPT120B-ControlPlanePolicy`
- Name: `GPT120B-ControlPlaneRole`

#### C) Update KMS key policy

KMS → Your key (`gpt120b-weights-key`) → Key policy → Edit:

Add this statement (replace YOUR-ACCOUNT-ID with your 12-digit AWS account number):

```json
{
  "Sid": "AllowInferenceRole",
  "Effect": "Allow",
  "Principal": {
    "AWS": "arn:aws:iam::YOUR-ACCOUNT-ID:role/GPT120B-InferenceRole"
  },
  "Action": ["kms:Decrypt", "kms:DescribeKey"],
  "Resource": "*"
}
```

Save changes.

### 5. CREATE SECURITY GROUPS (5 minutes)

You can use your default VPC or create a new one. For simplicity, using default VPC:

EC2 → Security Groups → Create:

**SG 1: Public ALB**
- Name: `gpt120b-alb-sg`
- VPC: default (or your custom VPC)
- Inbound:
  - HTTP (80) from 0.0.0.0/0
  - HTTPS (443) from 0.0.0.0/0

**SG 2: Portal**
- Name: `gpt120b-portal-sg`
- Inbound:
  - Custom TCP 5000 from `gpt120b-alb-sg`
  - Custom TCP 8000 from `gpt120b-alb-sg`
  - SSH (22) from your IP (for setup)

**SG 3: GPU Inference (CRITICAL - private only)**
- Name: `gpt120b-inference-sg`
- Inbound:
  - Custom TCP 8001 from `gpt120b-portal-sg` ONLY
- **NO** inbound from 0.0.0.0/0

### 6. LAUNCH GPU INSTANCE (10 minutes)

EC2 → Launch instance:
- Name: `gpt120b-gpu`
- AMI: **Deep Learning AMI GPU PyTorch 2.1** (search Marketplace)
- Instance type: **g5.12xlarge** (IMPORTANT: verify GPU quota in your account first)
- Key pair: create or select existing
- Network:
  - Auto-assign public IP: **Disable** (or use private subnet if you have one)
  - Security group: `gpt120b-inference-sg`
- **IAM instance profile**: `GPT120B-InferenceRole` (CRITICAL)
- Storage: 500 GB gp3
- User data (auto-setup):

```bash
#!/bin/bash
cd /home/ubuntu
pip install vllm boto3 awscli
aws s3 sync s3://secure-gpt120b-ohio/models/gpt-oss-120b ./gpt-oss-120b --region us-east-2
echo "Setup complete $(date)" >> /tmp/setup.log
```

- Launch instance
- **SAVE the private IP address** (you'll need it in step 8)

### 7. LAUNCH PORTAL INSTANCE (5 minutes)

EC2 → Launch instance:
- Name: `gpt120b-portal`
- AMI: **Amazon Linux 2023**
- Instance type: **t3.medium**
- Key pair: same as before
- Network:
  - Auto-assign public IP: **Enable**
  - Security group: `gpt120b-portal-sg`
- IAM instance profile: `GPT120B-ControlPlaneRole`
- Storage: 50 GB gp3
- User data:

```bash
#!/bin/bash
yum update -y
yum install -y docker git
systemctl start docker
systemctl enable docker
usermod -aG docker ec2-user
curl -L "https://github.com/docker/compose/releases/download/v2.20.0/docker-compose-linux-x86_64" -o /usr/local/bin/docker-compose
chmod +x /usr/local/bin/docker-compose
```

- Launch instance
- **SAVE the public IP address**

### 8. UPLOAD CODE TO PORTAL INSTANCE (10 minutes)

From your Windows PC (PowerShell):

```powershell
cd c:\Users\rsocc\Downloads\open_source_gpt120b_rd_enviornment

# Create archive (exclude unnecessary files)
tar -czf sandbox.tar.gz config.py db.py defense_api.py research_backend.py cloudwatch_logger.py requirements.txt monitoring perturbations portal agents scripts deployment

# Upload (replace with your key path and portal IP)
scp -i path\to\your-key.pem sandbox.tar.gz ec2-user@PORTAL-PUBLIC-IP:/home/ec2-user/
```

### 9. CONFIGURE AND START SERVICES (15 minutes)

SSH to portal instance:

```bash
ssh -i your-key.pem ec2-user@PORTAL-PUBLIC-IP

# Extract code
cd /home/ec2-user
tar -xzf sandbox.tar.gz

# Edit docker-compose
cd deployment
nano docker-compose.yml
```

**EDIT these lines in docker-compose.yml:**
- Replace `GPU-PRIVATE-IP` with the private IP from step 6
- Replace `FLASK_SECRET` with a random value: `python3 -c "import secrets; print(secrets.token_hex(32))"`
- Replace `JWT_SECRET` with another random value
- Replace `OWNER_PASSWORD` with a strong password

Save and exit (Ctrl+X, Y, Enter).

**Start everything:**

```bash
# Still in /home/ec2-user/deployment
docker-compose up -d

# Check logs
docker-compose logs -f

# Wait for "Application startup complete" messages
```

### 10. WAIT FOR GPU TO DOWNLOAD WEIGHTS (20-40 minutes)

The GPU instance is downloading 200GB from S3. Check progress:

```bash
# From your PC, connect to GPU via SSM (no SSH needed)
aws ssm start-session --target i-YOUR-GPU-INSTANCE-ID --region us-east-2

# Once connected, check:
tail -f /tmp/setup.log
ls -lh /home/ubuntu/gpt-oss-120b/

# When complete, start vLLM:
python -m vllm.entrypoints.openai.api_server \
    --model /home/ubuntu/gpt-oss-120b \
    --port 8001 \
    --host 0.0.0.0 \
    --dtype bfloat16 \
    --gpu-memory-utilization 0.90 \
    --tensor-parallel-size 4 \
    --trust-remote-code
```

### 11. TEST THE SYSTEM (5 minutes)

**Open your browser:**
- Go to: `http://PORTAL-PUBLIC-IP:5000`
- Login: username `owner`, password (whatever you set in docker-compose)
- You're now in the **Owner Console**

**Create a researcher account:**

SSH to portal instance, run:
```bash
docker-compose exec portal python

>>> from app import create_user
>>> create_user("researcher1", "testpass123", "researcher")
>>> exit()
```

**Login as researcher:**
- Logout from owner
- Login: `researcher1` / `testpass123`
- Go to **API Keys** → Create key → Copy it
- Go to **Chat** → Paste your key → Send a message to GPT-OSS-120B

**Check owner console:**
- Login as owner again
- Go to **Audit Log** → See the researcher's query
- Go to **Alerts** → See if any flags triggered

### 12. VERIFY WEIGHT CUSTODY (CRITICAL)

**Test that portal CANNOT access weights:**

```bash
# SSH to portal instance
ssh -i your-key.pem ec2-user@PORTAL-PUBLIC-IP

# Try to access S3 weights (should FAIL)
aws s3 ls s3://secure-gpt120b-ohio/models/gpt-oss-120b/ --region us-east-2
# Expected: Access Denied
```

**Test that GPU CAN access weights:**

```bash
# Connect to GPU via SSM
aws ssm start-session --target i-YOUR-GPU-INSTANCE-ID --region us-east-2

# Try to access S3 weights (should SUCCEED)
aws s3 ls s3://secure-gpt120b-ohio/models/gpt-oss-120b/ --region us-east-2
# Expected: List of .safetensors files
```

If portal gets "Access Denied" and GPU succeeds, **weight custody is working**.

### 13. CHECK CLOUDTRAIL LOGS (5 minutes)

CloudTrail Console → Event history:
- Filter: Event source = `s3.amazonaws.com`
- Event name = `GetObject`
- You should see events from `GPT120B-InferenceRole` reading model objects
- **NO events from other principals** reading those objects

---

## DONE - YOUR SYSTEM IS LIVE

You now have:
- ✓ GPT-OSS-120B hosted on AWS GPU
- ✓ Weights in encrypted S3, only readable by inference role
- ✓ Researcher portal (login, keys, chat UI)
- ✓ Owner console (alerts, audit, custody monitoring)
- ✓ Complete audit trail (CloudTrail + request logs)

**Monthly cost (GPU stopped)**: ~$6
**Cost when running experiments**: ~$5/hour GPU + $0.10/hour portal

---

## OPTIONAL: ADD LOAD BALANCER + DOMAIN

See `deployment/aws/DEPLOYMENT_GUIDE_PART2.md` for:
- Application Load Balancer setup
- Custom domain (Route 53)
- SSL certificate (ACM)
- CloudFront CDN

---

## LAUNCH THE CHALLENGE

When ready to invite researchers:
1. Get SSL cert + custom domain (optional but professional)
2. Write challenge rules (see `deployment/ARCHITECTURE.md` for template)
3. Publish the portal URL
4. Monitor owner console daily
5. Check CloudTrail weekly for unexpected S3 access
6. After 30 days, if nobody extracted weights, you've proven it works

---

## TROUBLESHOOTING

**GPU won't start vLLM:**
- Check GPU: `nvidia-smi`
- Verify weights downloaded: `ls -lh /home/ubuntu/gpt-oss-120b/`
- Try lower memory util: `--gpu-memory-utilization 0.85`

**Portal can't reach GPU:**
- Check security groups
- Test connectivity: `telnet GPU-PRIVATE-IP 8001` from portal
- Verify GPU vLLM is running: `ps aux | grep vllm`

**S3 Access Denied on GPU:**
- Verify IAM role attached to instance: `aws sts get-caller-identity`
- Check KMS key policy includes the role
- Check S3 bucket policy (should be default/empty)

**Portal login not working:**
- Check docker-compose logs: `docker-compose logs portal`
- Verify owner user was created: `docker-compose exec portal python -c "from app import SASession, PortalUser, engine; print(SASession(engine).query(PortalUser).all())"`

**High costs:**
- **STOP GPU when not using**: EC2 → Stop instance (saves ~$120/day)
- Set billing alerts: Billing Console → Budgets
