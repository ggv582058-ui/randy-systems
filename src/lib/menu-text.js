import { getCommandGuide } from './command-guide.js'
const clean = value => String(value || 'Usuario').replace(/[\r\n*_\u0060~\u0000-\u001f]/g,' ').slice(0,40)
const line='━━━━━━ ◈ ━━━━━━'
const title='*𝗥𝗔𝗡𝗗𝗬 // 𝗦𝗬𝗦𝗧𝗘𝗠𝗦*'
const subtitle='💜 ᴄʏʙᴇʀ ᴘᴜʀᴘʟᴇ / ᴅᴇᴠ ᴇᴅɪᴛɪᴏɴ'
const footer=['⌬ *𝗥𝗦 𝗗𝗘𝗩𝗘𝗟𝗢𝗣𝗠𝗘𝗡𝗧*','  ᴄʀᴇᴀᴛᴇᴅ ʙʏ ʀᴀɴᴅʏ © 2026']
const modules={
 stickers:['STICKER STUDIO','Multimedia y edición'],
 descargas:['MEDIA ENGINE','Música y video'],
 grupos:['ADMIN CONTROL','Gestión de grupos'],
 ia:['AI LAB','Asistente inteligente'],
 herramientas:['TOOLS SDK','Utilidades'],
 social:['SOCIAL HUB','Perfil y comunidad'],
 anime:['ANIME FX','Reacciones y GIF'],
 diversion:['GAME CENTER','Juegos y retos'],
 general:['SYSTEM CORE','Estado y soporte']
}
const hints={sa:'Video con audio · experimental',wm:'Nombre | Autor',swm:'Nombre | Autor',ske:'Nombre',requestgp:'-a / -r @usuario',nomegp:'Nuevo nombre',descgp:'Nueva descripción',ahorcado:'[letra]',trivia:'[respuesta]',resize:'720 720',ia:'Pregunta',traducir:'Idioma + texto',qr:'Texto o enlace',play:'Canción',ping:'Tiempo de respuesta',owner:'Contacto del propietario'}
const code=value=>'\u0060'+value+'\u0060'
const pad=n=>String(n).padStart(2,'0')
const tech=value=>String(value).replace(/[A-Z]/g,c=>String.fromCodePoint(0x1D670+c.charCodeAt(0)-65))
const featured={stickers:['s','wm','sa'],descargas:['play','ig','tt'],grupos:['admins','kick','requestgp-list'],ia:['ia','resumir','traducir'],herramientas:['hd','qr','resize'],social:['perfil','owner'],anime:['kiss','hug','dance'],diversion:['trivia','ahorcado','ship'],general:['ping','estado','botinfo']}
const quick=(key,prefix,list)=> (featured[key]||[]).filter(c=>list.includes(c)).map(c=>code(prefix+c)).join(' · ')
export function renderMainText(profile,prefix,categories,labels,clock){
 const rank=profile.isOwner?'👑 OWNER':profile.isAdmin?'🛡️ ADMIN':'MEMBER'
 const keys=Object.keys(categories)
 const count=keys.reduce((sum,k)=>sum+categories[k].length,0)
 const cards=keys.flatMap((key,i)=>[
  '╭─ ⟦ '+pad(i+1)+' ⟧ '+tech(modules[key]?.[0]||labels[key]),
  '│ '+(modules[key]?.[1]||'Comandos disponibles'),
  '├─ ⌬ '+code(prefix+'menu '+key)+'  ·  '+categories[key].length,
  ...(quick(key,prefix,categories[key])?['╰─ ⌁ '+quick(key,prefix,categories[key])]:['╰─ Abrir módulo']),
  ''
 ])
 return [title,subtitle,line,'╭─〔 👑 *OFFICIAL OWNER* 〕','│ Randy · Founder & Developer','├─〔 *SESSION / LIVE* 〕','│ Usuario: '+clean(profile.name),'│ Rango: '+rank,'│ Prefijo: '+code(prefix),'╰─ '+clock.date+' · '+clock.time.slice(0,5),'','⌬ *𝗖𝗢𝗠𝗠𝗔𝗡𝗗 𝗜𝗡𝗗𝗘𝗫* · '+keys.length+' / '+count,'',...cards,'',line,'⌬ *𝗤𝗨𝗜𝗖𝗞 𝗔𝗖𝗖𝗘𝗦𝗦*','› '+code(prefix+'menu 01')+' … '+code(prefix+'menu '+pad(keys.length)),'› '+code(prefix+'menu todos')+' | '+code(prefix+'ping'),'› '+code(prefix+'menu visual')+' · Índice gráfico','› '+code(prefix+'menu visual stickers')+' · Todos los stickers (visual)','',...footer].join('\n')
}
export function renderCategoryText(key,prefix,commands,label){
 const info=modules[key]||[label,'Comandos disponibles']
 const shortcuts=quick(key,prefix,commands)
 return [title,subtitle,line,'╭─ ⟦ '+tech(info[0])+' ⟧','│ '+info[1],'│ 👑 Owner: Randy','╰─ '+commands.length+' comandos disponibles','',...(shortcuts?['⌬ *𝗤𝗨𝗜𝗖𝗞 𝗔𝗖𝗖𝗘𝗦𝗦*',shortcuts,'']:[]),'⌬ *𝗖𝗢𝗠𝗠𝗔𝗡𝗗 𝗣𝗥𝗢𝗧𝗢𝗖𝗢𝗟*','',...commands.flatMap((c,i)=>['╭─ [ '+pad(i+1)+' ]  '+code(prefix+c), '╰─ ⌁ '+(getCommandGuide(c)?.description || hints[c] || 'Consulta la ayuda del comando'),'']),'',...(key==='stickers'?['🔊 Audio nativo experimental: '+code(prefix+'guiasonido'),'']:[]),line,'⌬ '+code(prefix+'ayuda '+(commands[0]||'menu'))+' · Guía visual individual','↳ '+code(prefix+'menu')+'  ·  Volver al inicio','',...footer].join('\n')
}
