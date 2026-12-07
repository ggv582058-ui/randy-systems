import test from 'node:test'
import assert from 'node:assert/strict'
import { renderMainText,renderCategoryText } from '../src/lib/menu-text.js'
const categories=Object.fromEntries(['stickers','descargas','grupos','ia','herramientas','social','anime','diversion','general'].map(k=>[k,['test']]))
const clock={date:'07/12/2026',time:'16:38:08'}
test('all nine categories remain copyable and fit within conservative caption limit',()=>{
 const menu=renderMainText({name:'X'.repeat(40),isAdmin:true},'.',categories,{},clock)
 assert.match(menu,/OFFICIAL OWNER/)
 assert.match(menu,/Randy/)
 assert.match(menu,/Rango: 🛡️ ADMIN/)
 for(const k of Object.keys(categories)) assert.ok(menu.includes('.menu '+k))
 assert.ok(menu.length<1024, 'caption length: '+menu.length)
 const owner=renderMainText({name:'Randy',isOwner:true},'.',categories,{},clock)
 assert.match(owner,/Rango: 👑 OWNER/)
})
test('category contains real commands and back navigation',()=>{
 const menu=renderCategoryText('diversion','.', ['trivia','ahorcado'],'Juegos')
 assert.ok(menu.includes('.trivia'))
 assert.ok(menu.includes('.ahorcado'))
 assert.ok(menu.includes('.menu'))
})
