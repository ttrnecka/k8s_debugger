# Setup
```
uv sync
```

# TEST
```
npx -y @modelcontextprotocol/inspector uv run server.py
```

# Claude
```
claude mcp add k8s-debugger -- uv run "$(pwd)/server.py"
```

# K8s

```
kubectl apply -f k8s/
```

Connect in cluster internally with http://k8s-debugger-mcp.platform-tools.svc.cluster.local:8080