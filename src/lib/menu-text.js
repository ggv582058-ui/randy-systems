const clean = value => String(value || 'Usuario').replace(/[\r\n*_`~\u0000-\u001f]/g,' ').slice(0,40)
const line='━━━━━━━━━━━━━━'
const title='*ＲＡＮＤＹ  ＳＹＳＴＥＭＳ*'
const subtitle='💠  ᴘʀᴇᴍɪᴜᴍ • ᴄʀʏsᴛᴀʟ ᴇᴅɪᴛɪᴏɴ'
const footer=['┌─ 〔 *RS NETWORK* 〕','│ ✦ ᴅᴇᴠᴇʟᴏᴘᴇᴅ ʙʏ ʀᴀɴᴅʏ','└─ © RANDY SYSTEMS 2026']
const shortLabels={stickers:'🎨 STICKER STUDIO',descargas:'🎧 MEDIA CENTER',grupos:'🛡️ ADMIN CONTROL',ia:'🤖 AI INTELLIGENCE',herramientas:'⚙️ UTILITIES',social:'💎 SOCIAL CLUB',anime:'🌌 ANIME EXPERIENCE',diversion:'🎮 GAME CENTER',general:'📡 SYSTEM CORE'}
const examples={sa:'video con audio (experimental)',wm:'Nombre | Autor',swm:'Nombre | Autor',ske:'Nombre',requestgp:'-a / -r @usuario',nomegp:'Nuevo nombre',descgp:'Nueva descripción',ahorcado:'[letra]',trivia:'[respuesta]',resize:'720 720'}
const code = value => '\u0060'+value+'\u0060'
export function renderMainText(profile,prefix,categories,labels,clock){
 const rank=profile.isOwner?'👑 OWNER':profile.isAdmin?'🛡️ ADMIN':'💎 MEMBER'
 const cards=Object.keys(categories).flatMap((key,i)=>[
  '╭─〔 '+String(i+1).padStart(2,'0')+'  *'+(shortLabels[key]||labels[key])+'* 〕',
  '╰─ › '+code(prefix+'menu '+key)+'  · '+categories[key].length
 ])
 return [title,subtitle,line,'╭─〔 👑 *OFFICIAL OWNER* 〕','│  *Randy* · Fundador & Dev','├─〔 *USER PROFILE* 〕','│  Usuario: '+clean(profile.name),'│  Rango: '+rank,'│  Prefijo: '+code(prefix),'╰─ '+clock.date+' · '+clock.time.slice(0,5),'','◈ *COMMAND MODULES*','',...cards,'',line,'› '+code(prefix+'menu todos')+'  |  '+code(prefix+'ping'),'',...footer].join('\n')
}
export function renderCategoryText(key,prefix,commands,label){
 return [title,subtitle,line,'👑 *Owner:* Randy','╭─〔 *'+(shortLabels[key]||label)+'* 〕','│  '+commands.length+' accesos disponibles','╰─ Selecciona un comando','',...commands.map(c=>'◇ '+code(prefix+c)+(examples[c]?'  › '+examples[c]:key==='anime'?'  › @usuario':'')),'',...(key==='stickers'?['🔊 Audio nativo experimental: '+code(prefix+'guiasonido'),'']:[]),line,'↳ '+code(prefix+'menu')+'  ·  Volver al inicio','',...footer].join('\n')
}
