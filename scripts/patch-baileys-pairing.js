import fs from 'node:fs'
import path from 'node:path'
import { spawnSync } from 'node:child_process'

const target = path.resolve('node_modules/@whiskeysockets/baileys/lib/Socket/messages-recv.js')

if (!fs.existsSync(target)) {
  console.warn('[pairing-patch] Baileys messages-recv.js not found; skipping')
  process.exit(0)
}

let source = fs.readFileSync(target, 'utf8')

// WhatsApp can deliver top-level status stanzas. ACK them through both
// live and offline paths so the offline batch can finish.
if (!source.includes("CB:status")) {
  const processor = /const offlineNodeProcessor\s*=\s*makeOfflineNodeProcessor\s*\(/
  const mapping = /\[['"]notification['"],\s*handleNotification\]/
  const listener = /ws\.on\(['"]CB:notification['"],/
  for (const [name, pattern] of [['processor', processor], ['map', mapping], ['listener', listener]]) {
    if (!pattern.test(source)) throw new Error('[status-ack] Missing expected Baileys ' + name + ' anchor; refusing unverified patch')
  }
  source = source.replace(processor, match => "const handleStatus = async (node) => {\n        try { await sendMessageAck(node); }\n        catch (error) { onUnexpectedError(error, 'acking status stanza'); }\n    };\n    " + match)
  source = source.replace(mapping, match => match + ",\n            ['status', handleStatus]")
  source = source.replace(listener, match => "ws.on('CB:status', async (node) => {\n        await processNode('status', node, 'acking status stanza', handleStatus);\n    });\n    " + match)
  const checked = spawnSync(process.execPath, ['--input-type=module', '--check'], { input: source, encoding: 'utf8' })
  if (checked.status !== 0) throw new Error('[status-ack] Syntax validation failed: ' + checked.stderr)
  fs.writeFileSync(target, source)
  console.log('[status-ack] Live and offline status acknowledgement installed')
} else {
  console.log('[status-ack] Existing status handler detected')
}


if (source.includes('[RANDY_PAIRING_GUARD]')) {
  console.log('[pairing-patch] already applied')
  process.exit(0)
}

const pattern = /const primaryIdentityPublicKey = toRequiredBuffer\(\s*getBinaryNodeChildBuffer\(linkCodeCompanionReg, ['"]primary_identity_pub['"]\)\s*\);?/

if (!pattern.test(source)) {
  console.warn('[pairing-patch] target pattern not found; leaving Baileys unchanged')
  process.exit(0)
}

source = source.replace(
  pattern,
  `/* [RANDY_PAIRING_GUARD] WhatsApp can send an empty link_code_companion_reg notification before the real pairing payload. */\n                const primaryIdentityBuffer = getBinaryNodeChildBuffer(linkCodeCompanionReg, 'primary_identity_pub');\n                if (!primaryIdentityBuffer) {\n                    logger.debug({ node }, 'ignoring empty link_code_companion_reg notification');\n                    break;\n                }\n                const primaryIdentityPublicKey = toRequiredBuffer(primaryIdentityBuffer);`
)

fs.writeFileSync(target, source)
console.log('[pairing-patch] applied successfully')
