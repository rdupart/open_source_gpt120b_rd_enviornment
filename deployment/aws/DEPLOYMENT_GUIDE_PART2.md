================================================================================
PHASE 4: COMPUTE — Launch GPU Inference Instance
================================================================================

STEP 4.1 — Launch GPU instance for vLLM
----------------------------------------
1. EC2 → Launch instance
2. Name: `gpt120b-inference-gpu`
3. AMI: Deep Learning AMI GPU PyTorch 2.1 (Ubuntu 20.04) or similar
   - Search for "Deep Learning AMI" in AWS Marketplace
4. Instance type: **g5.12xlarge** (4x A10G GPUs, 96 vCPUs, 192 GB RAM)
   - Alternative: **p4d.24xlarge** (8x A100) if budget allows
   - Note: g5.12xlarge is ~$5.22/hour, p4d.24xlarge is ~$32/hour
5. Key pair: create or select existing (you'll need this for setup)
6. Network settings:
   - VPC: `gpt120b-vpc`
   - Subnet: `gpt120b-private-1a` (IMPORTANT: private subnet)
   - Auto-assign public IP: Disable
   - Security group: `gpt120b-inference-sg`
7. IAM instance profile: `GPT120B-InferenceRole`
8. Storage: 500 GB gp3 (need space for model cache)
9. Advanced details:
   - User data (paste this to auto-install on boot):

```bash
#!/bin/bash
# Install dependencies
pip install vllm boto3 awscli

# Download weights from S3
aws s3 sync s3://secure-gpt120b-ohio/models/gpt-oss-120b /opt/models/gpt-oss-120b --region us-east-2

# This will take 20-30 minutes on first boot
echo "Model download complete" > /tmp/setup_done.txt
```

10. Launch instance

STEP 4.2 — Connect to GPU instance and start vLLM
--------------------------------------------------
Since it's in a private subnet, you need a bastion or SSM Session Manager.

**Option A: SSM Session Manager (recommended, no SSH key needed)**
1. Install Session Manager plugin on your local machine
2. Connect:
   ```
   aws ssm start-session --target i-INSTANCE-ID --region us-east-2
   ```

**Option B: Bastion host**
1. Launch a small t3.micro in the public subnet
2. SSH to bastion, then SSH to private instance

Once connected:

```bash
# Wait for user data to finish (check /tmp/setup_done.txt)
cat /tmp/setup_done.txt

# Test S3 access
aws s3 ls s3://secure-gpt120b-ohio/models/gpt-oss-120b/

# Start vLLM
python -m vllm.entrypoints.openai.api_server \
    --model /opt/models/gpt-oss-120b \
    --port 8001 \
    --host 0.0.0.0 \
    --dtype bfloat16 \
    --gpu-memory-utilization 0.90 \
    --max-model-len 8192 \
    --tensor-parallel-size 4 \
    --trust-remote-code
```

**IMPORTANT:** vLLM binds to 0.0.0.0:8001 but is only reachable from within the VPC
because the instance has no public IP and the security group only allows traffic
from the portal security group.

Test from within VPC:
```bash
curl http://PRIVATE-IP:8001/v1/models
```

================================================================================
PHASE 5: DEPLOY PORTAL & DEFENSE API
================================================================================

STEP 5.1 — Launch portal/control plane instance
------------------------------------------------
1. EC2 → Launch instance
2. Name: `gpt120b-portal`
3. AMI: Amazon Linux 2023 or Ubuntu 22.04
4. Instance type: t3.medium (2 vCPU, 4 GB RAM)
5. Key pair: same as before
6. Network:
   - VPC: `gpt120b-vpc`
   - Subnet: `gpt120b-public-1a` (public subnet)
   - Auto-assign public IP: Enable
   - Security group: `gpt120b-portal-sg`
7. IAM role: `GPT120B-ControlPlaneRole`
8. Storage: 50 GB gp3
9. User data:

```bash
#!/bin/bash
# Install Docker
yum update -y
yum install -y docker git
systemctl start docker
systemctl enable docker

# Install docker-compose
curl -L "https://github.com/docker/compose/releases/download/v2.20.0/docker-compose-$(uname -s)-$(uname -m)" -o /usr/local/bin/docker-compose
chmod +x /usr/local/bin/docker-compose

# Clone your repo (or upload manually)
cd /opt
# git clone YOUR_REPO_URL gpt120b-sandbox
# For now, you'll upload manually

echo "Portal instance ready" > /tmp/setup_done.txt
```

10. Launch

STEP 5.2 — Upload code to portal instance
------------------------------------------
From your local machine:

```powershell
# Zip the repo
cd c:\Users\rsocc\Downloads\open_source_gpt120b_rd_enviornment
tar -czf sandbox.tar.gz config.py db.py defense_api.py research_backend.py monitoring perturbations portal deployment

# Upload to instance (replace with your instance IP)
scp -i your-key.pem sandbox.tar.gz ec2-user@PORTAL-PUBLIC-IP:/opt/

# SSH in
ssh -i your-key.pem ec2-user@PORTAL-PUBLIC-IP

# Extract
cd /opt
tar -xzf sandbox.tar.gz
```

STEP 5.3 — Create docker-compose.yml on portal instance
--------------------------------------------------------
SSH to portal instance, create `/opt/docker-compose.yml`:

```yaml
version: '3.8'

services:
  defense-api:
    build:
      context: .
      dockerfile: deployment/Dockerfile.defense
    ports:
      - "8000:8000"
    environment:
      - VLLM_URL=http://PRIVATE-IP-OF-GPU:8001
      - MOCK_MODE=false
      - DB_PATH=sqlite:////data/defense.db
    volumes:
      - ./data:/data
    restart: unless-stopped

  portal:
    build:
      context: .
      dockerfile: deployment/Dockerfile.portal
    ports:
      - "5000:5000"
    environment:
      - FLASK_SECRET=YOUR-RANDOM-SECRET-HERE
      - JWT_SECRET=YOUR-RANDOM-JWT-SECRET-HERE
      - OWNER_PASSWORD=CHANGE-ME-IMMEDIATELY
      - DB_PATH=sqlite:////data/defense.db
    volumes:
      - ./data:/data
    restart: unless-stopped
    depends_on:
      - defense-api
```

Replace `PRIVATE-IP-OF-GPU` with the private IP of your GPU instance.
Generate secrets:
```bash
python3 -c "import secrets; print(secrets.token_hex(32))"
```

STEP 5.4 — Start services
--------------------------
```bash
cd /opt
docker-compose up -d

# Check logs
docker-compose logs -f
```

Now:
- Defense API is running on `http://PORTAL-PUBLIC-IP:8000`
- Portal is running on `http://PORTAL-PUBLIC-IP:5000`

================================================================================
PHASE 6: LOAD BALANCER & DOMAIN (Optional but recommended)
================================================================================

STEP 6.1 — Create Application Load Balancer
--------------------------------------------
1. EC2 → Load Balancers → "Create load balancer"
2. Type: Application Load Balancer
3. Name: `gpt120b-alb`
4. Scheme: Internet-facing
5. IP address type: IPv4
6. Network:
   - VPC: `gpt120b-vpc`
   - Subnets: Select `gpt120b-public-1a` (and another public subnet in a different AZ if you created one)
7. Security group: `gpt120b-alb-sg`
8. Listeners and routing:
   - Create target group for portal:
     - Target type: Instances
     - Name: `gpt120b-portal-tg`
     - Protocol: HTTP, Port: 5000
     - Health check path: /health
     - Register target: select `gpt120b-portal` instance
   - Create target group for API:
     - Name: `gpt120b-api-tg`
     - Port: 8000
     - Health check path: /health
     - Register: `gpt120b-portal` instance
9. Default action: Forward to `gpt120b-portal-tg`
10. Create load balancer

STEP 6.2 — Add listener rules
------------------------------
1. Go to your ALB → Listeners
2. Add rules to route traffic:
   - If path = `/v1/*` → forward to `gpt120b-api-tg`
   - Otherwise → forward to `gpt120b-portal-tg`

STEP 6.3 — Get a domain and SSL certificate (optional)
-------------------------------------------------------
1. Register domain or use existing (Route 53 or external)
2. Request SSL certificate in ACM (Certificate Manager):
   - Request public certificate
   - Domain: `research.yourdomain.com`
   - Validation: DNS (add CNAME to your DNS)
3. Once validated, add HTTPS listener to ALB:
   - Protocol: HTTPS, Port: 443
   - Certificate: select your ACM certificate
   - Default action: same as HTTP listener
4. Update Route 53:
   - Create A record: `research.yourdomain.com` → Alias to ALB

================================================================================
PHASE 7: CLOUDFRONT (OPTIONAL - for global distribution)
================================================================================

If you want to use CloudFront as a CDN:

1. CloudFront → Create distribution
2. Origin domain: your ALB DNS name
3. Origin protocol: HTTP only (ALB handles HTTPS termination)
4. Viewer protocol policy: Redirect HTTP to HTTPS
5. Allowed HTTP methods: GET, HEAD, OPTIONS, PUT, POST, PATCH, DELETE
6. Cache policy: CachingDisabled (since this is an API)
7. Origin request policy: AllViewer
8. Create

9. Get CloudFront domain name (e.g., `d123abc.cloudfront.net`)
10. Update your DNS to point to CloudFront instead of ALB if desired

================================================================================
PHASE 8: TESTING & VERIFICATION
================================================================================

1. **Test S3 custody**: Confirm only the inference role can read weights
   ```bash
   # From portal instance (should FAIL)
   aws s3 ls s3://secure-gpt120b-ohio/models/gpt-oss-120b/
   
   # From GPU instance (should SUCCEED)
   aws s3 ls s3://secure-gpt120b-ohio/models/gpt-oss-120b/
   ```

2. **Test portal access**:
   - Visit `http://ALB-DNS:5000` or your custom domain
   - Login with username `owner`, password from docker-compose
   - Create a researcher account
   - Generate API key
   - Test chat interface

3. **Test API**:
   ```bash
   curl http://ALB-DNS:8000/v1/chat/completions \
     -H "Content-Type: application/json" \
     -H "Authorization: Bearer YOUR-API-KEY" \
     -d '{
       "model": "openai/gpt-oss-120b",
       "messages": [{"role": "user", "content": "Hello!"}]
     }'
   ```

4. **Test CloudTrail**: Check that S3 access is logged
   - CloudTrail → Event history
   - Filter: Event source = s3.amazonaws.com
   - You should see GetObject events for model weights

================================================================================
COST OPTIMIZATION
================================================================================

- **Stop GPU instance when not in use**: Costs ~$5/hour, so stopping saves ~$120/day
- **Use Spot instances** for GPU if experimental (can save 70%)
- **Use S3 Intelligent-Tiering** for infrequently accessed logs
- **Set up CloudWatch billing alerts** to avoid surprises

================================================================================
SECURITY CHECKLIST
================================================================================

☑ S3 bucket is private (block all public access enabled)
☑ Model weights are encrypted at rest (SSE-KMS)
☑ CloudTrail logs all S3 object access
☑ Inference role can ONLY read model weights (no write, no other buckets)
☑ Portal role CANNOT read model weights
☑ GPU instance has NO public IP
☑ GPU instance is in private subnet
☑ Security group for GPU only allows traffic from portal
☑ vLLM binds to port 8001, not exposed through ALB
☑ Defense API (8000) is the only public model access point
☑ Portal uses strong secrets (not the defaults)
☑ KMS key policy restricts decryption to inference role only

================================================================================
NEXT STEPS
================================================================================

1. Test the full flow: researcher signup → API key → chat → check owner console
2. Run the benign vs malicious agent experiments
3. Monitor CloudTrail for any unexpected S3 access
4. Set up CloudWatch alarms for high request rates / unusual patterns
5. When ready for the challenge: publish the portal URL, set rules, offer bounty
