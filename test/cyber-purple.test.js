import test from 'node:test'
import assert from 'node:assert/strict'
import { cyberPurpleSvg } from '../src/lib/cyber-purple.js'
test('Cyber Purple is a compact brand cover without embedded commands',()=>{
 const svg=cyberPurpleSvg()
 assert.match(svg,/width="1080" height="450"/)
 assert.match(svg,/CYBER PURPLE/)
 assert.match(svg,/OFFICIAL OWNER/)
 assert.match(svg,/Randy/)
 assert.ok(!svg.includes('.menu'))
})
