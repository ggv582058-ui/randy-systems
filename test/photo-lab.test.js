import test from 'node:test'
import assert from 'node:assert/strict'
import {photoPlan,createPhotoCommands} from '../src/commands/photo-lab.js'
import {extraCommands} from '../src/commands/extra.js'
import {getCommandGuide} from '../src/lib/command-guide.js'
test('photo commands validate bounded arguments and have help',()=>{
 assert.deepEqual(photoPlan('rotar',['90']),{name:'rotar',n:90})
 assert.equal(photoPlan('rotar',['13']),null)
 assert.equal(photoPlan('blur',['99']),null)
 assert.equal(photoPlan('hd',['x']),null)
 for(const name of Object.keys(createPhotoCommands()))assert.ok(getCommandGuide(name))
})
test('photo command sends transformed bytes and proper document format',async()=>{
 const calls=[]
 const commands=createPhotoCommands(async(buffer,plan)=>{assert.equal(plan.name,'png');return Buffer.from('edited')})
 const ctx={args:[],jid:'test',msg:{},downloadQuotedOrCurrent:async()=>({type:'imageMessage',buffer:Buffer.from('photo')}),reply:async x=>calls.push(x),sock:{sendMessage:async(j,p)=>calls.push(p)}}
 await commands.png(ctx)
 assert.equal(calls[0].mimetype,'image/png')
 assert.equal(calls[0].document.toString(),'edited')
 ctx.downloadQuotedOrCurrent=async()=>({type:'videoMessage',buffer:Buffer.from('video')})
 await commands.hd(ctx)
 assert.match(calls[1],/imagen/)
})
test('group queries require group metadata and report actual count',async()=>{
 const calls=[]
 const ctx={isGroup:true,groupMetadata:{desc:'Regla 1',participants:[{admin:'admin'},{}]},reply:async x=>calls.push(x)}
 await extraCommands.miembros(ctx)
 await extraCommands.reglas(ctx)
 assert.match(calls[0],/Miembros: 2/)
 assert.match(calls[0],/Administradores: 1/)
 assert.match(calls[1],/Regla 1/)
})
