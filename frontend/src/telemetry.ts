export async function trackAi(node: string, event: string, attemptId: string, data: object) {
  const options: RequestInit = {
    method: "POST", credentials: "same-origin", keepalive: true,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ node, event, attempt_id: attemptId, data }),
  };
  // Retry a transient failure with the same key. Navigation may already be in progress.
  for (let attempt = 0; attempt < 2; attempt++) {
    const response = await fetch("/api/v1/telemetry/events", options).catch(() => null);
    if (response && response.status < 500) return;
  }
}
