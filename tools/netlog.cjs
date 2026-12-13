// Diagnostic preload: logs every outbound connection attempt (host:port) made by a Node process, and
// optionally blocks non-loopback ones (PHARMACORTEX_NET=block). Used to verify Ruflo's network behaviour.
// Usage: NODE_OPTIONS="--require ./tools/netlog.cjs" PHARMACORTEX_NETLOG=.tmp/net.log node ...
const fs = require('node:fs'), net = require('node:net'), dns = require('node:dns')
const log = process.env.PHARMACORTEX_NETLOG
const block = process.env.PHARMACORTEX_NET === 'block'
const loop = (h) => !h || /^(localhost|127\.|::1|\[::1\])/.test(String(h))
const note = (kind, target, blocked) => { if (log) try { fs.appendFileSync(log, `${new Date().toISOString()} pid=${process.pid} ${kind} ${target}${blocked ? ' BLOCKED' : ''}\n`) } catch {} }
const origConnect = net.Socket.prototype.connect
net.Socket.prototype.connect = function (...args) {
  const o = args[0]
  const host = o && typeof o === 'object' ? o.host : typeof args[1] === 'string' ? args[1] : undefined
  const port = o && typeof o === 'object' ? o.port : args[0]
  if (o && typeof o === 'object' && o.path) return origConnect.apply(this, args)
  if (!loop(host)) { note('connect', `${host}:${port}`, block); if (block) { process.nextTick(() => this.destroy(new Error('PharmaCortex netlog: outbound blocked'))); return this } }
  return origConnect.apply(this, args)
}
for (const fn of ['lookup', 'resolve', 'resolve4', 'resolve6']) {
  const orig = dns[fn]
  dns[fn] = function (host, ...rest) { if (!loop(host)) note('dns', host, false); return orig.call(this, host, ...rest) }
}
