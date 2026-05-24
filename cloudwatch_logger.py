"""CloudWatch logging backend for production AWS deployment.

Replace SQLite logging with CloudWatch Logs for:
- Immutable append-only audit trail
- Better querying and alerting
- Integration with AWS security tools

Usage:
  Set environment variable: LOG_BACKEND=cloudwatch
  Requires IAM permissions: logs:CreateLogGroup, logs:CreateLogStream, logs:PutLogEvents
"""

import json
import os
from datetime import datetime

import boto3

LOG_BACKEND = os.getenv("LOG_BACKEND", "sqlite")  # "sqlite" | "cloudwatch"
LOG_GROUP = os.getenv("CLOUDWATCH_LOG_GROUP", "/aws/gpt120b/defense-api")
AWS_REGION = os.getenv("AWS_REGION", "us-east-2")

if LOG_BACKEND == "cloudwatch":
    cloudwatch_client = boto3.client("logs", region_name=AWS_REGION)
    
    # Ensure log group exists
    try:
        cloudwatch_client.create_log_group(logGroupName=LOG_GROUP)
    except cloudwatch_client.exceptions.ResourceAlreadyExistsException:
        pass


def log_to_cloudwatch(stream_name: str, message: dict):
    """Write a log entry to CloudWatch Logs."""
    try:
        # Create stream if it doesn't exist
        try:
            cloudwatch_client.create_log_stream(
                logGroupName=LOG_GROUP,
                logStreamName=stream_name
            )
        except cloudwatch_client.exceptions.ResourceAlreadyExistsException:
            pass
        
        # Put log event
        cloudwatch_client.put_log_events(
            logGroupName=LOG_GROUP,
            logStreamName=stream_name,
            logEvents=[
                {
                    "timestamp": int(datetime.utcnow().timestamp() * 1000),
                    "message": json.dumps(message, default=str)
                }
            ]
        )
    except Exception as e:
        # Fallback: print to stdout (captured by container logs)
        print(f"[CloudWatch Error] {e}")
        print(f"[Log Entry] {json.dumps(message, default=str)}")


def log_query_cloudwatch(*, api_key: str = "", ip: str = "", endpoint: str = "",
                         prompt: str = "", response: str = "", tokens_used: int = 0,
                         score: float = 0.0, action_taken: str = "none", sig: str = ""):
    """CloudWatch version of log_query."""
    stream_name = f"queries/{datetime.utcnow().strftime('%Y-%m-%d')}"
    message = {
        "event_type": "query",
        "api_key": api_key[:16] + "..." if api_key else "anon",
        "ip": ip,
        "endpoint": endpoint,
        "prompt_hash": sig,
        "prompt_preview": prompt[:200],
        "response_preview": response[:200],
        "tokens_used": tokens_used,
        "clone_score": score,
        "action_taken": action_taken,
        "timestamp": datetime.utcnow().isoformat(),
    }
    log_to_cloudwatch(stream_name, message)


def log_alert_cloudwatch(*, api_key: str = "", ip: str = "", severity: str = "low",
                        category: str = "other", detail: str = "", prompt_snippet: str = ""):
    """CloudWatch version of create_alert."""
    stream_name = "alerts"
    message = {
        "event_type": "alert",
        "api_key": api_key[:16] + "..." if api_key else "anon",
        "ip": ip,
        "severity": severity,
        "category": category,
        "detail": detail,
        "prompt_snippet": prompt_snippet[:500],
        "timestamp": datetime.utcnow().isoformat(),
    }
    log_to_cloudwatch(stream_name, message)


# Export the appropriate functions based on LOG_BACKEND
if LOG_BACKEND == "cloudwatch":
    log_query_fn = log_query_cloudwatch
    create_alert_fn = log_alert_cloudwatch
else:
    from db import log_query as log_query_fn, create_alert as create_alert_fn
