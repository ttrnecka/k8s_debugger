# k8s_client.py
from kubernetes import client, config
from kubernetes.client.rest import ApiException
from typing import Optional


def load_k8s_config():
    """Load kubeconfig — works both locally and in-cluster."""
    try:
        # In-cluster: uses the pod's ServiceAccount token automatically
        config.load_incluster_config()
    except config.ConfigException:
        # Local: reads ~/.kube/config
        config.load_kube_config()


def get_failing_pods(namespace: str = "default") -> list[dict]:
    """Return all pods NOT in Running or Succeeded state."""
    load_k8s_config()
    v1 = client.CoreV1Api()

    pods = v1.list_namespaced_pod(namespace=namespace)
    failing = []

    for pod in pods.items:
        phase = pod.status.phase
        if phase not in ("Running", "Succeeded"):
            restart_count = sum(
                cs.restart_count
                for cs in (pod.status.container_statuses or [])
            )
            failing.append({
                "name": pod.metadata.name,
                "namespace": pod.metadata.namespace,
                "phase": phase,
                "restart_count": restart_count,
                "node": pod.spec.node_name,
            })

        # Also catch crash-looping Running pods
        elif phase == "Running":
            for cs in (pod.status.container_statuses or []):
                if cs.restart_count > 5:
                    failing.append({
                        "name": pod.metadata.name,
                        "namespace": pod.metadata.namespace,
                        "phase": f"Running (crash-looping, {cs.restart_count} restarts)",
                        "restart_count": cs.restart_count,
                        "node": pod.spec.node_name,
                    })
                    break

    return failing


def get_pod_logs(
    pod_name: str,
    namespace: str = "default",
    container: Optional[str] = None,
    previous: bool = False,
    tail_lines: int = 100,
) -> str:
    """Fetch pod logs. Set previous=True to get logs from the last crashed container."""
    load_k8s_config()
    v1 = client.CoreV1Api()

    try:
        logs = v1.read_namespaced_pod_log(
            name=pod_name,
            namespace=namespace,
            container=container,
            previous=previous,
            tail_lines=tail_lines,
        )
        return logs or "(no logs available)"
    except ApiException as e:
        if e.status == 404:
            return f"Pod '{pod_name}' not found in namespace '{namespace}'"
        return f"Error fetching logs: {e.reason}"


def describe_pod(pod_name: str, namespace: str = "default") -> dict:
    """Return structured pod description — conditions, container states, resource limits."""
    load_k8s_config()
    v1 = client.CoreV1Api()

    try:
        pod = v1.read_namespaced_pod(name=pod_name, namespace=namespace)
    except ApiException as e:
        return {"error": f"Pod not found: {e.reason}"}

    containers = []
    for cs in (pod.status.container_statuses or []):
        state = cs.state
        state_str = "unknown"
        reason = None

        if state.running:
            state_str = "running"
        elif state.waiting:
            state_str = "waiting"
            reason = state.waiting.reason
        elif state.terminated:
            state_str = "terminated"
            reason = state.terminated.reason

        containers.append({
            "name": cs.name,
            "ready": cs.ready,
            "restart_count": cs.restart_count,
            "state": state_str,
            "reason": reason,
        })

    conditions = [
        {"type": c.type, "status": c.status, "reason": c.reason}
        for c in (pod.status.conditions or [])
    ]

    return {
        "name": pod.metadata.name,
        "namespace": pod.metadata.namespace,
        "phase": pod.status.phase,
        "node": pod.spec.node_name,
        "conditions": conditions,
        "containers": containers,
        "labels": pod.metadata.labels,
    }


def get_namespace_events(
    namespace: str = "default",
    reason_filter: Optional[str] = None,
    limit: int = 20,
) -> list[dict]:
    """Fetch recent warning events. Optionally filter by reason (e.g. 'OOMKilling', 'BackOff')."""
    load_k8s_config()
    v1 = client.CoreV1Api()

    events = v1.list_namespaced_event(
        namespace=namespace,
        field_selector="type=Warning",
    )

    results = []
    for e in events.items:
        if reason_filter and reason_filter.lower() not in e.reason.lower():
            continue
        results.append({
            "reason": e.reason,
            "message": e.message,
            "object": f"{e.involved_object.kind}/{e.involved_object.name}",
            "count": e.count,
            "last_seen": str(e.last_timestamp),
        })

    # Most recent first
    results.sort(key=lambda x: x["last_seen"], reverse=True)
    return results[:limit]


def get_resource_usage(namespace: str = "default") -> list[dict]:
    """Fetch CPU/memory usage for pods via the Metrics API (requires metrics-server)."""
    load_k8s_config()
    api = client.CustomObjectsApi()

    try:
        metrics = api.list_namespaced_custom_object(
            group="metrics.k8s.io",
            version="v1beta1",
            namespace=namespace,
            plural="pods",
        )
    except ApiException as e:
        if e.status == 503:
            return [{"error": "metrics-server is not available. On EKS, install it with: kubectl apply -f https://github.com/kubernetes-sigs/metrics-server/releases/latest/download/components.yaml"}]
        if e.status == 404:
            return [{"error": "metrics.k8s.io APIService not found — metrics-server is not installed in this cluster."}]
        return [{"error": f"Metrics API error: {e.status} {e.reason}"}]
    except Exception as e:
        return [{"error": f"Cannot reach cluster: {e}"}]

    results = []
    for item in metrics.get("items", []):
        pod_name = item["metadata"]["name"]
        for container in item["containers"]:
            results.append({
                "pod": pod_name,
                "container": container["name"],
                "cpu": container["usage"]["cpu"],
                "memory": container["usage"]["memory"],
            })
    return results


def list_namespaces() -> list[str]:
    """Return all namespace names in the cluster."""
    load_k8s_config()
    v1 = client.CoreV1Api()
    return [ns.metadata.name for ns in v1.list_namespace().items]