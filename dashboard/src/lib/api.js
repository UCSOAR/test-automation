// Thin client for the `sts dash` backend (soartest/dashboard_server.py).
export const SERVER_DOWN = 'soar-test is not running: start ./sts again (this page reconnects by itself)';

async function req(method, path, body) {
  let r;
  try {
    r = await fetch(path, {
      method,
      headers: body ? { 'Content-Type': 'application/json' } : undefined,
      body: body ? JSON.stringify(body) : undefined
    });
  } catch {
    // "Failed to fetch": the page is open but nothing answers on this port
    throw new Error(SERVER_DOWN);
  }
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
  pause: () => req('POST', '/api/pause', {}),
  resume: () => req('POST', '/api/resume', {}),
  discover: () => req('POST', '/api/discover', {}),
  tag: (payload) => req('POST', '/api/tag', payload),
  saveConfig: (sections) => req('POST', '/api/config', sections),
  proto: () => req('GET', '/api/proto'),
  protoPreview: (text) => req('POST', '/api/proto/preview', { text }),
  protoSend: (text) => req('POST', '/api/proto/send', { text }),
  protoConnect: (port) => req('POST', '/api/proto/connect', { port }),
  ports: () => req('GET', '/api/ports'),
  profile: () => req('POST', '/api/profile', {}),
  reconnect: (port, proto_port) => req('POST', '/api/reconnect', { ...(port ? { port } : {}), ...(proto_port !== undefined ? { proto_port } : {}) })
};
