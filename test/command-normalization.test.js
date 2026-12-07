import test from 'node:test'
import assert from 'node:assert/strict'
import { parseCommand, normalizeCommand } from '../src/lib/utils.js'
test('accented and uppercase commands work without modifying arguments', () => {
  assert.deepEqual(parseCommand('.MENÚ diversión', '.'), {command:'menu', args:['diversión'], argText:'diversión'})
  assert.equal(normalizeCommand('DIVERSIÓN'),'diversion')
  assert.equal(parseCommand('.wm José | Randy', '.').command,'swm')
  assert.equal(parseCommand('.wm José | Randy', '.').argText,'José | Randy')
  assert.equal(parseCommand('.nomegp Mi grupo','.').command,'subject')
  assert.equal(parseCommand('.descgp Hola','.').command,'desc')
  assert.equal(parseCommand('.memu','.').command,'menu')
  assert.equal(parseCommand('hola','.'),null)
})
