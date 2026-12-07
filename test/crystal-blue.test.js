import test from 'node:test'
import assert from 'node:assert/strict'
import { getCommandGuide, moduleVisuals } from '../src/lib/command-guide.js'
import { moduleGuideSvg } from '../src/lib/module-guide.js'
import { crystalBlueSvg } from '../src/lib/crystal-blue.js'
import { renderCategoryText } from '../src/lib/menu-text.js'
test('Crystal Blue cover contains brand but no commands',()=>{
 assert.match(crystalBlueSvg(),/CRYSTAL BLUE/)
 assert.match(crystalBlueSvg(),/OFFICIAL OWNER/)
 assert.ok(!crystalBlueSvg().includes('.menu'))
})
test('each module has a visual and guide safely escapes text',()=>{
 assert.equal(Object.keys(moduleVisuals).length,9)
 assert.match(moduleGuideSvg('stickers','.sa'),/\.sa/)
 assert.match(moduleGuideSvg('ia','<test>'),/&lt;test&gt;/)
 assert.notEqual(moduleGuideSvg('stickers'),moduleGuideSvg('ia'))
})
test('descriptions preserve experimental audio and actual syntax',()=>{
 assert.match(getCommandGuide('sa').description,/experimental/)
 assert.match(getCommandGuide('traducir').example,/\|/)
 assert.equal(getCommandGuide('nonexistent'),null)
 assert.match(renderCategoryText('stickers','.', ['sa','wm'],'Stickers'),/Cambia nombre y autor/)
})
