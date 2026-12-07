import test from 'node:test'
import assert from 'node:assert/strict'
import { renderMainText,renderCategoryText } from '../src/lib/menu-text.js'
test('main menu has selectable command text and distinguishes owner from visitor',()=>{
 const cats={stickers:['s'],diversion:['trivia']}
 const menu=renderMainText({name:'Visitante',isAdmin:true},'.',cats,{}, {date:'07/12/2026',time:'16:38:08'})
 assert.match(menu,/OFFICIAL OWNER/)
 assert.match(menu,/Randy/)
 assert.match(menu,/Rango: 🛡️ ADMIN/)
 assert.ok(menu.includes('.menu diversion'))
 assert.ok(menu.length<1024)
 const owner=renderMainText({name:'Randy',isOwner:true},'.',cats,{}, {date:'07/12/2026',time:'16:38:08'})
 assert.match(owner,/Rango: 👑 OWNER/)
})
test('category contains real commands and back navigation',()=>{
 const menu=renderCategoryText('diversion','.', ['trivia','ahorcado'],'Juegos')
 assert.ok(menu.includes('.trivia'))
 assert.ok(menu.includes('.ahorcado'))
 assert.ok(menu.includes('.menu'))
})
