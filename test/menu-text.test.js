import test from 'node:test'
import assert from 'node:assert/strict'
import { renderMainText,renderCategoryText } from '../src/lib/menu-text.js'
const categories=Object.fromEntries(['stickers','descargas','grupos','ia','herramientas','social','anime','diversion','general'].map(k=>[k,['test']]))
const clock={date:'07/12/2026',time:'16:38:08'}
test('all nine categories remain copyable with stable layout',()=>{
 const menu=renderMainText({name:'X'.repeat(40),isAdmin:true},'.',categories,{},clock)
 assert.match(menu,/OFFICIAL OWNER/)
 assert.match(menu,/Randy/)
 assert.match(menu,/Rango: 🛡️ ADMIN/)
 for(const k of Object.keys(categories)) assert.ok(menu.includes('.menu '+k))
 assert.ok(menu.length<2500, 'message length: '+menu.length)
 assert.ok(menu.includes('.menu 01'))
 assert.ok(menu.includes('.menu 09'))
 const owner=renderMainText({name:'Randy',isOwner:true},'.',categories,{},clock)
 assert.match(owner,/Rango: 👑 OWNER/)
})
test('category contains real commands and back navigation',()=>{
 const menu=renderCategoryText('diversion','.', ['trivia','ahorcado'],'Juegos')
 assert.ok(menu.includes('.trivia'))
 assert.ok(menu.includes('.ahorcado'))
 assert.ok(menu.includes('.menu'))
})

test('quick access displays only commands present in each module',()=>{
 const menu=renderMainText({name:'Randy'},'.',{stickers:['s','wm'],grupos:['admins']},{},clock)
 assert.ok(menu.includes('`.s` · `.wm`'))
 assert.ok(!menu.includes('.sa'))
 assert.ok(menu.includes('.admins'))
 assert.ok(!menu.includes('.kick'))
})

test('commands remain plain ASCII in code formatting',()=>{
 const menu=renderCategoryText('stickers','.', ['sa','wm','s'],'Stickers')
 assert.ok(menu.includes('`.sa`'))
 assert.ok(menu.includes('`.wm`'))
 assert.match(menu,/experimental/)
 assert.ok(menu.includes('`.menu`'))
 const main=renderMainText({name:'Randy'},'.',{stickers:['s','wm']},{},clock)
 assert.ok(main.includes('`.menu stickers`'))
 assert.ok(main.includes('`.s` · `.wm`'))
})
