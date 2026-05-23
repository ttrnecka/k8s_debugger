# server.py
from fastmcp import FastMCP
from k8s_client import (
    get_failing_pods,
    get_pod_logs,
    describe_pod,
    get_namespace_events,
    get_resource_usage,
    list_namespaces,
)
from typing import Optional
import json

# ── Server initialization ─────────────────────────────────────────────────────
mcp = FastMCP(
    name="k8s-incident-debugger",
    instructions="""
    You are a Kubernetes incident debugger. When asked about cluster issues:
    1. First call list_failing_pods to get an overview of the problem
    2. Use describe_pod to understand the state of specific failing pods
    3. Use get_pod_logs (with previous=true) to read crash logs
    4. Use get_events to surface related Warning events
    5. Correlate the evidence and provide a structured root cause diagnosis
    Always suggest a remediation step, not just a diagnosis.
    """,
)


# ── Tools ─────────────────────────────────────────────────────────────────────

@mcp.tool()
def list_failing_pods(namespace: str = "default") -> str:
    """
    List all pods that are NOT in Running or Succeeded state,
    plus any Running pods with excessive restart counts (crash-looping).

    Args:
        namespace: Kubernetes namespace to check. Use 'all' to check all namespaces.
    """
    if namespace == "all":
        namespaces = list_namespaces()
        all_failing = []
        for ns in namespaces:
            all_failing.extend(get_failing_pods(ns))
        failing = all_failing
    else:
        failing = get_failing_pods(namespace)

    if not failing:
        return f"✅ No failing pods found in namespace '{namespace}'"

    return json.dumps(failing, indent=2, default=str)


@mcp.tool()
def get_logs(
    pod_name: str,
    namespace: str = "default",
    container: Optional[str] = None,
    previous: bool = False,
    tail_lines: int = 100,
) -> str:
    """
    Fetch logs from a specific pod.

    Args:
        pod_name: Name of the pod
        namespace: Kubernetes namespace
        container: Container name (required if pod has multiple containers)
        previous: Set True to get logs from the previously crashed container instance
        tail_lines: Number of lines to return from the end of the log (default 100)
    """
    return get_pod_logs(pod_name, namespace, container, previous, tail_lines)


@mcp.tool()
def inspect_pod(pod_name: str, namespace: str = "default") -> str:
    """
    Get a structured description of a pod: phase, container states,
    restart counts, readiness conditions, and node placement.
    Use this before fetching logs to understand what type of failure occurred.

    Args:
        pod_name: Name of the pod to inspect
        namespace: Kubernetes namespace
    """
    result = describe_pod(pod_name, namespace)
    return json.dumps(result, indent=2, default=str)


@mcp.tool()
def get_events(
    namespace: str = "default",
    reason_filter: Optional[str] = None,
    limit: int = 20,
) -> str:
    """
    Fetch recent Warning events from a namespace.
    Optionally filter by event reason to find specific issues.

    Common reason values: OOMKilling, BackOff, Failed, Unhealthy,
    FailedScheduling, FailedMount, Evicted

    Args:
        namespace: Kubernetes namespace
        reason_filter: Optional string to filter events by reason (case-insensitive)
        limit: Maximum number of events to return (default 20)
    """
    events = get_namespace_events(namespace, reason_filter, limit)
    if not events:
        return f"No warning events found in namespace '{namespace}'"
    return json.dumps(events, indent=2, default=str)


@mcp.tool()
def get_pod_resource_usage(namespace: str = "default") -> str:
    """
    Fetch current CPU and memory usage for all pods in a namespace.
    Requires metrics-server to be installed in the cluster.
    Use this to identify resource-hungry pods or potential OOMKill candidates.

    Args:
        namespace: Kubernetes namespace to check
    """
    usage = get_resource_usage(namespace)
    if not usage:
        return f"No metrics available for namespace '{namespace}'"
    return json.dumps(usage, indent=2, default=str)


# ── Resources ─────────────────────────────────────────────────────────────────

@mcp.resource("cluster://namespaces")
def cluster_namespaces() -> str:
    """Lists all namespaces available in the cluster."""
    namespaces = list_namespaces()
    return "\n".join(namespaces)


# ── Prompts ───────────────────────────────────────────────────────────────────

@mcp.prompt()
def incident_investigation(namespace: str, symptom: str) -> str:
    """
    Structured incident investigation workflow prompt.
    Guides the AI through a systematic debugging process.

    Args:
        namespace: The namespace where the incident is occurring
        symptom: Brief description of the symptom (e.g. 'pods crash-looping', 'service unreachable')
    """
    return f"""
    You are investigating a Kubernetes incident. Symptom: {symptom}
    Namespace: {namespace}

    Follow this investigation sequence:
    1. Call list_failing_pods(namespace="{namespace}") to identify affected pods
    2. For each failing pod, call inspect_pod to understand the failure mode
    3. For pods with crash loops, call get_logs with previous=true to read the crash logs
    4. Call get_events(namespace="{namespace}") to find related Warning events
    5. Synthesize findings into:
       - Root cause (with evidence)
       - Immediate remediation (what to run right now)
       - Prevention (what to fix long-term)
    """


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import os
    transport = os.getenv("MCP_TRANSPORT", "stdio")

    if transport == "http":
        mcp.run(transport="http", host="0.0.0.0", port=8080)
    else:
        mcp.run()  # stdio for local Claude Desktop / Cursor use