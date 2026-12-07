import test from 'node:test'
import assert from 'node:assert/strict'
import { cyberPurpleSvg, cyberPurpleIndexSvg } from '../src/lib/cyber-purple.js'
test('Cyber Purple is a compact brand cover without embedded commands',()=>{
 const svg=cyberPurpleSvg()
 assert.match(svg,/width="1080" height="450"/)
 assert.match(svg,/CYBER PURPLE/)
 assert.match(svg,/OFFICIAL OWNER/)
 assert.match(svg,/Randy/)
 assert.ok(!svg.includes('.menu'))
})

test('visual index includes only listed commands and leaves native menu available',()=>{
 const svg=cyberPurpleIndexSvg({stickers:['s','wm'],ia:['ia']},'.')
 assert.match(svg,/CYBER PURPLE/)
 assert.match(svg,/\.wm/)
 assert.match(svg,/\.ia/)
 assert.doesNotMatch(svg,/\.sa/)
 assert.doesNotMatch(svg,/MEDIA ENGINE/)
})
