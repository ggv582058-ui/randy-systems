const clean = value => String(value || 'Usuario').replace(/[\r\n*_\u0060~\u0000-\u001f]/g,' ').slice(0,40)
const line='━━━━━━━━━━━━━━'
const title='*𝗥𝗔𝗡𝗗𝗬 // 𝗦𝗬𝗦𝗧𝗘𝗠𝗦*'
const subtitle='💜 ᴄʏʙᴇʀ ᴘᴜʀᴘʟᴇ / ᴅᴇᴠ ᴇᴅɪᴛɪᴏɴ'
const footer=['⌬ *RS DEVELOPMENT*','  ᴄʀᴇᴀᴛᴇᴅ ʙʏ ʀᴀɴᴅʏ © 2026']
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
const featured={stickers:['s','wm','sa'],descargas:['play','ig','tt'],grupos:['admins','kick','requestgp-list'],ia:['ia','resumir','traducir'],herramientas:['qr','resize','calc'],social:['perfil','owner'],anime:['kiss','hug','dance'],diversion:['trivia','ahorcado','ship'],general:['ping','estado','botinfo']}
const quick=(key,prefix,list)=> (featured[key]||[]).filter(c=>list.includes(c)).map(c=>prefix+c).join(' · ')
export function renderMainText(profile,prefix,categories,labels,clock){
 const rank=profile.isOwner?'👑 OWNER':profile.isAdmin?'🛡️ ADMIN':'MEMBER'
 const keys=Object.keys(categories)
 const count=keys.reduce((sum,k)=>sum+categories[k].length,0)
 const cards=keys.flatMap((key,i)=>[
  '╭─〔 '+pad(i+1)+' / *'+(modules[key]?.[0]||labels[key])+'* 〕',
  '│ '+code(prefix+'menu '+key)+' · '+categories[key].length,
  ...(quick(key,prefix,categories[key])?['╰─ '+quick(key,prefix,categories[key])]:['╰─ Abrir módulo'])
 ])
 return [title,subtitle,line,'╭─〔 👑 *OFFICIAL OWNER* 〕','│ Randy · Founder & Developer','├─〔 *SESSION / LIVE* 〕','│ Usuario: '+clean(profile.name),'│ Rango: '+rank,'│ Prefijo: '+code(prefix),'╰─ '+clock.date+' · '+clock.time.slice(0,5),'','⌬ *MODULES.INDEX* · '+keys.length+' / '+count,'',...cards,'',line,'⌬ *QUICK ACCESS*','› '+code(prefix+'menu 01')+' … '+code(prefix+'menu '+pad(keys.length)),'› '+code(prefix+'menu todos')+' | '+code(prefix+'ping'),'',...footer].join('\n')
}
export function renderCategoryText(key,prefix,commands,label){
 const info=modules[key]||[label,'Comandos disponibles']
 const shortcuts=quick(key,prefix,commands)
 return [title,subtitle,line,'╭─〔 *'+info[0]+'* 〕','│  '+info[1],'│  owner: Randy','╰─ '+commands.length+' accesos · COMMAND LIST','',...(shortcuts?['⌬ *QUICK ACCESS*',shortcuts,'']:[]),'⌬ *EXECUTE COMMAND*','',...commands.flatMap((c,i)=>['  '+pad(i+1)+'  › '+code(prefix+c),...(hints[c]?['       '+hints[c]]:key==='anime'?['       @usuario']:[])]),'',...(key==='stickers'?['🔊 Audio nativo experimental: '+code(prefix+'guiasonido'),'']:[]),line,'↳ '+code(prefix+'menu')+'  ·  Volver al inicio','',...footer].join('\n')
}
