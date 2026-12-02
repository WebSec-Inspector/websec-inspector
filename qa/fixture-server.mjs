import http from 'node:http';
import https from 'node:https';
import { setTimeout as sleep } from 'node:timers/promises';
import selfsigned from 'selfsigned';

/**
 * Starts the only target allowed by the integrated QA flows. The fixture is
 * intentionally boring: a server-rendered meta tag, deterministic links and
 * optional response latency so a worker can be interrupted during ZAP.
 */
export async function startFixture({
  hostname = 'host.docker.internal',
  httpPort = 80,
  httpsPort = 443,
  delayMs = 0,
  links = 24,
} = {}) {
  let publishedToken = '';
  let requests = 0;
  const safeDelay = Number.isFinite(Number(delayMs)) && Number(delayMs) >= 0 ? Number(delayMs) : 0;
  const linkCount = Math.max(0, Math.min(100, Number.isInteger(Number(links)) ? Number(links) : 24));
  const linksHtml = Array.from({ length: linkCount }, (_, index) =>
    `<a href="/qa-page-${index}.html">QA page ${index}</a>`,
  ).join('');

  const page = async (_request, response) => {
    requests += 1;
    if (safeDelay > 0) await sleep(safeDelay);
    response.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' });
    response.end(`<!doctype html><html><head><title>QA fixture WebSec 52</title><meta name="websec-verification" content="${publishedToken}"></head><body><h1>Alvo local descartável de QA</h1>${linksHtml}</body></html>`);
  };

  const plain = http.createServer(page);
  const pem = selfsigned.generate([{ name: 'commonName', value: hostname }], {
    keySize: 2048,
    algorithm: 'sha256',
    days: 1,
    extensions: [{ name: 'subjectAltName', altNames: [{ type: 2, value: hostname }] }],
  });
  const tls = https.createServer({ cert: pem.cert, key: pem.private }, page);

  const listen = (server, port) => new Promise((resolve, reject) => {
    const onError = error => { server.removeListener('listening', onListening); reject(error); };
    const onListening = () => { server.removeListener('error', onError); resolve(); };
    server.once('error', onError);
    server.once('listening', onListening);
    server.listen(port, '0.0.0.0');
  });
  const closeServer = server => new Promise(resolve => {
    if (!server.listening) return resolve();
    server.close(() => resolve());
    server.closeAllConnections?.();
  });

  try {
    await listen(plain, httpPort);
    await listen(tls, httpsPort);
  } catch (error) {
    await Promise.all([closeServer(plain), closeServer(tls)]);
    throw error;
  }

  return {
    targetUrl: `https://${hostname}`,
    setToken(token) { publishedToken = String(token); },
    getRequests() { return requests; },
    async close() { await Promise.all([closeServer(plain), closeServer(tls)]); },
  };
}
