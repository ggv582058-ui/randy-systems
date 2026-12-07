const clean = value => String(value || 'Usuario').replace(/[\r\n*_\u0060~\u0000-\u001f]/g,' ').slice(0,40)
const line='━━━━━━━━━━━━━━'
const title='*𝗥𝗔𝗡𝗗𝗬 // 𝗦𝗬𝗦𝗧𝗘𝗠𝗦*'
const subtitle='◈ ᴘʀɪᴠᴀᴛᴇ ᴄᴏʀᴇ · ᴅᴇᴠ ᴇᴅɪᴛɪᴏɴ'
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
export function renderMainText(profile,prefix,categories,labels,clock){
 const rank=profile.isOwner?'👑 OWNER':profile.isAdmin?'🛡️ ADMIN':'MEMBER'
 const keys=Object.keys(categories)
 const count=keys.reduce((sum,k)=>sum+categories[k].length,0)
 const cards=keys.flatMap((key,i)=>[
  '╭─〔 '+pad(i+1)+' / *'+(modules[key]?.[0]||labels[key])+'* 〕',
  '╰─ '+code(prefix+'menu '+key)+'  · '+categories[key].length
 ])
 return [title,subtitle,line,'╭─〔 👑 *OFFICIAL OWNER* 〕','│  Randy // Founder & Dev','├─〔 *SESSION.DATA* 〕','│  user: '+clean(profile.name),'│  Rango: '+rank,'│  status: ONLINE','╰─ '+clock.date+' · '+clock.time.slice(0,5),'','⌬ *MODULES.INDEX* · '+keys.length+' / '+count,'',...cards,'',line,'> '+code(prefix+'menu todos')+'  |  '+code(prefix+'ping'),' ',...footer].join('\n')
}
export function renderCategoryText(key,prefix,commands,label){
 const info=modules[key]||[label,'Comandos disponibles']
 return [title,subtitle,line,'╭─〔 *'+info[0]+'* 〕','│  '+info[1],'│  owner: Randy','╰─ '+commands.length+' accesos · COMMAND LIST','','⌬ *EXECUTE COMMAND*','',...commands.flatMap((c,i)=>['  '+pad(i+1)+'  › '+code(prefix+c),...(hints[c]?['       '+hints[c]]:key==='anime'?['       @usuario']:[])]),'',...(key==='stickers'?['🔊 Audio nativo experimental: '+code(prefix+'guiasonido'),'']:[]),line,'↳ '+code(prefix+'menu')+'  ·  Volver al inicio','',...footer].join('\n')
}
