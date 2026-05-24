# AWS DEPLOYMENT GUIDE — Secure Research Sandbox
# Region: us-east-2 (Ohio)
# Model: GPT-OSS-120B (full precision, ~200-250GB)

================================================================================
COST SUMMARY (Ohio region, us-east-2)
================================================================================

Storage (S3):
- Model weights (~200GB): $4.60/month
- Logs/backups (estimate 50GB): $1.15/month
- Total S3: ~$6/month

KMS: 
- 1 CMK for encryption: $1/month
- API requests: negligible

CloudTrail:
- Data events (S3 object-level logging): ~$2-5/month depending on volume

Compute (when running):
- GPU instance (g5.12xlarge or p4d.24xlarge): $5-10/hour
- Portal/API (t3.medium or similar): $0.05/hour
- ALB: ~$20/month + data transfer

Total monthly cost EXCLUDING GPU time: ~$35/month
GPU time cost: depends on usage ($120-240 for 24-48 hours of experiments)

================================================================================
PHASE 1: STORAGE SETUP (S3 + KMS)
================================================================================

STEP 1.1 — Create KMS key for encryption
----------------------------------------
1. Go to AWS Console → KMS (Key Management Service)
2. Click "Create key"
3. Settings:
   - Key type: Symmetric
   - Key usage: Encrypt and decrypt
   - Advanced options: KMS (default)
4. Click "Next"
5. Alias: `gpt120b-weights-key`
6. Description: "Encryption key for GPT-OSS-120B model weights"
7. Click "Next"
8. Key administrators: select your IAM user
9. Click "Next"
10. Key users: skip for now (we'll add the inference role later)
11. Click "Next", then "Finish"
12. **SAVE THE KEY ID** (looks like: arn:aws:kms:us-east-2:123456789012:key/abc-123...)

STEP 1.2 — Create S3 bucket for model storage
----------------------------------------------
1. Go to AWS Console → S3
2. Click "Create bucket"
3. Settings:
   - Bucket name: `secure-gpt120b-ohio` (must be globally unique, adjust if taken)
   - Region: us-east-2 (Ohio)
   - Object Ownership: ACLs disabled (recommended)
   - Block Public Access: **ENABLE ALL** (critical — bucket must be private)
   - Bucket Versioning: Enable (recommended for recovery)
   - Encryption:
     - Encryption type: SSE-KMS
     - AWS KMS key: Choose from your AWS KMS keys
     - Select: `gpt120b-weights-key` (the key you just created)
   - Object Lock: Disabled (not needed)
4. Click "Create bucket"

STEP 1.3 — Create folder structure in S3
-----------------------------------------
1. Open the bucket `secure-gpt120b-ohio`
2. Click "Create folder"
3. Create these folders:
   - `models/gpt-oss-120b/`
   - `logs/`
   - `backups/`

STEP 1.4 — Enable CloudTrail data events (audit model access)
--------------------------------------------------------------
1. Go to AWS Console → CloudTrail
2. Click "Trails" → "Create trail"
3. Settings:
   - Trail name: `gpt120b-custody-audit`
   - Storage location: Create new S3 bucket OR use existing
     - If new: let AWS create it (e.g., `aws-cloudtrail-logs-123456-ohio`)
   - Log file SSE-KMS encryption: Enabled (can use same KMS key)
4. Click "Next"
5. Event type:
   - Management events: Yes
   - Data events: Yes
     - Click "Add data event"
     - Data event source: S3
     - Select: Individual bucket
     - Browse and select: `secure-gpt120b-ohio`
     - Read: Yes, Write: Yes
6. Click "Next", then "Create trail"

Now every S3 read/write to your model bucket will be logged.

STEP 1.5 — Upload model weights to S3
--------------------------------------
**Option A: From local machine (if you already have the weights)**

1. Download GPT-OSS-120B from HuggingFace:
   ```
   pip install huggingface_hub
   huggingface-cli login
   huggingface-cli download openai/gpt-oss-120b --local-dir ./gpt-oss-120b
   ```
   This will download ~200-250GB.

2. Upload to S3 using AWS CLI:
   ```
   aws s3 sync ./gpt-oss-120b s3://secure-gpt120b-ohio/models/gpt-oss-120b/ --region us-east-2
   ```
   This will take 30-60 minutes depending on your upload speed.

**Option B: Download directly on an EC2 instance, then copy to S3**
(Faster, uses AWS bandwidth)

1. Launch a temporary large instance (t3.xlarge)
2. SSH in
3. Install tools:
   ```
   sudo yum install -y python3-pip
   pip3 install huggingface_hub awscli
   ```
4. Download weights:
   ```
   huggingface-cli login
   huggingface-cli download openai/gpt-oss-120b --local-dir /home/ec2-user/gpt-oss-120b
   ```
5. Upload to S3:
   ```
   aws s3 sync /home/ec2-user/gpt-oss-120b s3://secure-gpt120b-ohio/models/gpt-oss-120b/ --region us-east-2
   ```
6. Terminate the instance when done.

================================================================================
PHASE 2: IAM ROLES & POLICIES (Least Privilege)
================================================================================

STEP 2.1 — Create IAM policy for inference role (read-only model access)
-------------------------------------------------------------------------
1. Go to AWS Console → IAM → Policies
2. Click "Create policy"
3. JSON tab, paste:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "ReadModelWeights",
      "Effect": "Allow",
      "Action": [
        "s3:GetObject",
        "s3:ListBucket"
      ],
      "Resource": [
        "arn:aws:s3:::secure-gpt120b-ohio/models/gpt-oss-120b/*",
        "arn:aws:s3:::secure-gpt120b-ohio"
      ]
    },
    {
      "Sid": "DecryptWithKMS",
      "Effect": "Allow",
      "Action": [
        "kms:Decrypt",
        "kms:DescribeKey"
      ],
      "Resource": "arn:aws:kms:us-east-2:YOUR-ACCOUNT-ID:key/YOUR-KEY-ID"
    }
  ]
}
```

**REPLACE:**
- `YOUR-ACCOUNT-ID` with your AWS account number (find at top-right of console)
- `YOUR-KEY-ID` with the KMS key ID from Step 1.1

4. Click "Next"
5. Policy name: `GPT120B-InferenceReadOnly`
6. Description: "Read-only access to GPT-OSS-120B weights for inference"
7. Click "Create policy"

STEP 2.2 — Create IAM role for GPU inference instances
-------------------------------------------------------
1. IAM → Roles → "Create role"
2. Trusted entity type: AWS service
3. Use case: EC2
4. Click "Next"
5. Permissions: Attach `GPT120B-InferenceReadOnly` (the policy you just created)
6. Click "Next"
7. Role name: `GPT120B-InferenceRole`
8. Description: "Role for GPU instances running vLLM inference"
9. Click "Create role"

STEP 2.3 — Update KMS key policy to allow the inference role
-------------------------------------------------------------
1. Go to KMS → Customer managed keys → `gpt120b-weights-key`
2. Click "Key policy" tab
3. Click "Edit"
4. Find the section with "Key users" (or add a new statement)
5. Add this statement to the policy JSON:

```json
{
  "Sid": "AllowInferenceRoleDecrypt",
  "Effect": "Allow",
  "Principal": {
    "AWS": "arn:aws:iam::YOUR-ACCOUNT-ID:role/GPT120B-InferenceRole"
  },
  "Action": [
    "kms:Decrypt",
    "kms:DescribeKey"
  ],
  "Resource": "*"
}
```

Replace `YOUR-ACCOUNT-ID`.

6. Click "Save changes"

STEP 2.4 — Create IAM policy for portal/control plane (NO weight access)
-------------------------------------------------------------------------
1. IAM → Policies → "Create policy"
2. JSON:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "WriteLogs",
      "Effect": "Allow",
      "Action": [
        "logs:CreateLogGroup",
        "logs:CreateLogStream",
        "logs:PutLogEvents"
      ],
      "Resource": "arn:aws:logs:us-east-2:YOUR-ACCOUNT-ID:log-group:/aws/gpt120b/*"
    },
    {
      "Sid": "ReadCloudTrailAudit",
      "Effect": "Allow",
      "Action": [
        "cloudtrail:LookupEvents"
      ],
      "Resource": "*"
    }
  ]
}
```

3. Name: `GPT120B-ControlPlanePolicy`
4. Create policy

5. Create role:
   - Trusted entity: EC2
   - Attach: `GPT120B-ControlPlanePolicy`
   - Name: `GPT120B-ControlPlaneRole`

================================================================================
PHASE 3: NETWORKING (VPC, Subnets, Security Groups)
================================================================================

STEP 3.1 — Create or use existing VPC
--------------------------------------
If you have a default VPC, you can use it. Otherwise:

1. VPC → "Create VPC"
2. VPC only
3. IPv4 CIDR: 10.0.0.0/16
4. Name: `gpt120b-vpc`
5. Create

STEP 3.2 — Create subnets
--------------------------
You need:
- 1 public subnet (for ALB / public-facing services)
- 1 private subnet (for GPU inference)

1. VPC → Subnets → "Create subnet"
2. VPC: `gpt120b-vpc`
3. Subnet 1:
   - Name: `gpt120b-public-1a`
   - AZ: us-east-2a
   - IPv4 CIDR: 10.0.1.0/24
4. Add subnet:
   - Name: `gpt120b-private-1a`
   - AZ: us-east-2a
   - IPv4 CIDR: 10.0.10.0/24
5. Create subnets

6. Make the public subnet actually public:
   - Select `gpt120b-public-1a`
   - Actions → Edit subnet settings
   - Enable "Auto-assign public IPv4 address"
   - Save

STEP 3.3 — Internet Gateway & NAT Gateway
------------------------------------------
1. VPC → Internet Gateways → "Create internet gateway"
   - Name: `gpt120b-igw`
   - Create
2. Attach to VPC:
   - Actions → Attach to VPC → select `gpt120b-vpc`

3. Create NAT Gateway (for private subnet to download packages):
   - VPC → NAT Gateways → "Create NAT gateway"
   - Name: `gpt120b-nat`
   - Subnet: `gpt120b-public-1a`
   - Connectivity type: Public
   - Allocate Elastic IP
   - Create

STEP 3.4 — Route tables
------------------------
1. VPC → Route Tables
2. Find the main route table for `gpt120b-vpc`
3. Create a public route table:
   - Name: `gpt120b-public-rt`
   - VPC: `gpt120b-vpc`
   - Create
4. Edit routes:
   - Add route: 0.0.0.0/0 → Internet Gateway (`gpt120b-igw`)
5. Associate with public subnet:
   - Subnet associations tab → Edit
   - Select `gpt120b-public-1a`
   - Save

6. Create private route table:
   - Name: `gpt120b-private-rt`
   - Add route: 0.0.0.0/0 → NAT Gateway (`gpt120b-nat`)
   - Associate with `gpt120b-private-1a`

STEP 3.5 — Security groups
---------------------------
**SG 1: ALB / Public-facing**
1. VPC → Security Groups → "Create security group"
2. Name: `gpt120b-alb-sg`
3. Description: "Public ALB for researcher portal"
4. VPC: `gpt120b-vpc`
5. Inbound rules:
   - Type: HTTP, Port: 80, Source: 0.0.0.0/0
   - Type: HTTPS, Port: 443, Source: 0.0.0.0/0
6. Outbound: All traffic (default)
7. Create

**SG 2: Portal/Control plane**
1. Name: `gpt120b-portal-sg`
2. Inbound:
   - Type: Custom TCP, Port: 5000, Source: `gpt120b-alb-sg`
   - Type: Custom TCP, Port: 8000, Source: `gpt120b-alb-sg`
3. Outbound: All
4. Create

**SG 3: GPU inference (vLLM) — PRIVATE, no public access**
1. Name: `gpt120b-inference-sg`
2. Inbound:
   - Type: Custom TCP, Port: 8001, Source: `gpt120b-portal-sg`
3. Outbound: All (for S3 access, package downloads via NAT)
4. Create

================================================================================
PHASE 4: COMPUTE — Launch instances
================================================================================

(Continue in next message due to length)
