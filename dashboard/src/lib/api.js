// Thin client for the `sts dash` backend (soartest/dashboard_server.py).
async function req(method, path, body) {
  const r = await fetch(path, {
    method,
    headers: body ? { 'Content-Type': 'application/json' } : undefined,
    body: body ? JSON.stringify(body) : undefined
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || `${method} ${path} failed (${r.status})`);
  return data;
}

export const api = {
  state: () => req('GET', '/api/state'),
  readings: (dev) => req('GET', `/api/readings?dev=${encodeURIComponent(dev)}`),
  poll: (p) => req('POST', '/api/poll', p),
  run: (r) => req('POST', '/api/run', r),
  stop: () => req('POST', '/api/stop', {}),
  send: (line) => req('POST', '/api/send', { line }),
  saveConfig: (sections) => req('POST', '/api/config', sections),
  proto: () => req('GET', '/api/proto'),
  protoPreview: (text) => req('POST', '/api/proto/preview', { text }),
  protoSend: (text) => req('POST', '/api/proto/send', { text }),
  protoConnect: (port) => req('POST', '/api/proto/connect', { port }),
  ports: () => req('GET', '/api/ports'),
  profile: () => req('POST', '/api/profile', {}),
  reconnect: (port, proto_port) => req('POST', '/api/reconnect', { ...(port ? { port } : {}), ...(proto_port !== undefined ? { proto_port } : {}) })
};
