import sharp from 'sharp'
import { categories } from '../menus.js'
import { config } from '../config.js'

const modules = [
 ['stickers','STICKER STUDIO','Stickers, edición y multimedia','ST'],
 ['descargas','MEDIA CENTER','Música, videos y descargas','MD'],
 ['grupos','ADMINISTRACIÓN','Gestión de grupos','AD'],
 ['ia','INTELIGENCIA IA','Preguntas, traducción y resúmenes','AI'],
 ['herramientas','UTILIDADES','Herramientas y conversores','UT'],
 ['social','SOCIAL','Perfil y comunidad','SC'],
 ['anime','ANIME EXPERIENCE','Reacciones y animaciones','AN'],
 ['diversion','ENTRETENIMIENTO','Juegos, diversión y retos','GM'],
 ['general','SISTEMA','Estado, información y soporte','RS']
]
const escape = text => String(text).replace(/[&<>"']/g, c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&apos;'}[c]))
const txt = (x,y,value,size=22,fill='#eaf6ff',weight=400,anchor='start') => '<text x="'+x+'" y="'+y+'" font-family="DejaVu Sans,sans-serif" font-size="'+size+'" font-weight="'+weight+'" fill="'+fill+'" text-anchor="'+anchor+'">'+escape(value)+'</text>'
const panel=(x,y,w,h,r=20)=>'<rect x="'+x+'" y="'+y+'" width="'+w+'" height="'+h+'" rx="'+r+'" fill="url(#glass)" stroke="#438bc2" stroke-width="2"/><path d="M'+(x+18)+' '+(y+1)+' H'+(x+w-18)+'" stroke="#a4e7ff" stroke-opacity=".7" stroke-width="2"/>'
const crown=(x,y)=>'<g transform="translate('+x+' '+y+')"><path d="M0 4L12 16L24 0L36 16L48 4L43 29H5Z" fill="url(#metal)" stroke="#d7f1ff" stroke-width="1.5"/><path d="M6 34H42" stroke="#7ddaff" stroke-width="3"/></g>'
const defs='<defs><radialGradient id="bg" cx=".65" cy=".15" r=".85"><stop stop-color="#143f6c"/><stop offset=".55" stop-color="#081a2d"/><stop offset="1" stop-color="#030a13"/></radialGradient><linearGradient id="glass" x1="0" y1="0" x2=".7" y2="1"><stop stop-color="#173b59"/><stop offset=".45" stop-color="#0c2339"/><stop offset="1" stop-color="#06111e"/></linearGradient><linearGradient id="metal" x1="0" y1="0" x2="0" y2="1"><stop stop-color="#f4fbff"/><stop offset=".45" stop-color="#92d8ff"/><stop offset=".55" stop-color="#427fae"/><stop offset="1" stop-color="#d8efff"/></linearGradient><pattern id="grid" width="44" height="44" patternUnits="userSpaceOnUse"><path d="M44 0H0V44" fill="none" stroke="#3987c3" stroke-opacity=".10"/></pattern><clipPath id="photo"><rect x="47" y="249" width="300" height="300" rx="17"/></clipPath></defs>'
export function menuArtworkSvg(photoData='', category='') {
 const selected=modules.find(m=>m[0]===category)
 const rows=selected ? categories[category] : null
 const title=selected?selected[1]:'MENÚ PRINCIPAL'
 const header=panel(28,25,1024,163,24)+crown(85,44)+txt(109,137,'RS',77,'url(#metal)',900,'middle')+txt(194,95,'RANDY SYSTEMS',49,'url(#metal)',800)+txt(197,133,'WHATSAPP BOT  /  PREMIUM EDITION',22,'#8bd6ff',600)+txt(197,161,'OFFICIAL OWNER  •  RANDY',18,'#b5cde1',600)
 const photo=photoData?'<image xlink:href="'+photoData+'" x="47" y="249" width="300" height="300" preserveAspectRatio="xMidYMid slice" clip-path="url(#photo)"/>':txt(197,419,'RS',92,'url(#metal)',900,'middle')
 const owner=panel(28,221,338,839)+photo+'<rect x="47" y="249" width="300" height="300" rx="17" fill="none" stroke="#80cfff" stroke-width="3"/>'+crown(173,574)+txt(197,642,'OWNER',25,'#c9eaff',800,'middle')+txt(197,697,'Randy',52,'url(#metal)',800,'middle')+txt(197,733,'Desarrollador y propietario',18,'#d7edff',400,'middle')+'<path d="M55 765H339" stroke="#31648a"/>'+txt(55,808,'IDENTIDAD OFICIAL',18,'#7bcaff',700)+txt(55,851,'Marca   RS SYSTEMS',19)+txt(55,893,'Prefijo   '+config.prefix,19)+txt(55,935,'Acceso  por permisos',19)+txt(55,994,'BOT OFICIAL DE RANDY',17,'#9cdbff',700)
 let right=panel(386,221,666,100)+txt(409,263,title,30,'#eaf6ff',800)+txt(409,296,selected?'Escribe el comando que necesitas':'Selecciona una categoría con '+config.prefix+'menu',20,'#93cef5')
 if(!selected){
   modules.forEach(([key,label,desc,icon],i)=>{
     const x=386+(i%2)*337,y=340+Math.floor(i/2)*143
     right+=panel(x,y,329,130,17)+'<rect x="'+(x+13)+'" y="'+(y+15)+'" width="45" height="45" rx="11" fill="#143f64" stroke="#65caff"/>'+txt(x+35,y+44,icon,18,'#c2edff',800,'middle')+txt(x+68,y+31,String(i+1).padStart(2,'0')+' / '+label,15,'#eaf6ff',800)+txt(x+68,y+56,desc,13,'#a9c6df')+txt(x+19,y+98,config.prefix+'menu '+key,19,'#7cd6ff',700)
   })
 } else {
   rows.forEach((cmd,i)=>{
     const x=386+(i%2)*337,y=337+Math.floor(i/2)*57
     right+=panel(x,y,329,50,12)+txt(x+17,y+33,config.prefix+cmd,21,'#d1edff',600)
   })
   if(category==='stickers')right+=txt(400,1025,'Audio nativo experimental · '+config.prefix+'guiasonido',18,'#ffd69a')
 }
 const footer=panel(28,1085,1024,106,22)+txt(54,1126,'RS  /  DEVELOPED BY RANDY',26,'url(#metal)',800)+txt(54,1163,'© 2026 RANDY SYSTEMS   •   '+config.prefix+'menu todos   /   '+config.prefix+'ping',19,'#a0c4df')
 return '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="1080" height="1216" viewBox="0 0 1080 1216">'+defs+'<rect width="1080" height="1216" fill="url(#bg)"/><rect width="1080" height="1216" fill="url(#grid)"/><path d="M0 0L140 0L0 160Z M1080 1216L920 1216L1080 1050Z" fill="#14558b" opacity=".65"/><path d="M0 120L120 0M960 1216L1080 1096" stroke="#83d9ff" stroke-width="3"/>'+header+owner+right+footer+'</svg>'
}
export async function renderMenuArtwork(photo, category='') {
 let data=''
 if(photo?.length){
   try{
     const jpeg=await sharp(photo,{limitInputPixels:16000000}).rotate().resize(600,600,{fit:'cover'}).jpeg({quality:87}).toBuffer()
     data='data:image/jpeg;base64,'+jpeg.toString('base64')
   }catch{}
 }
 return sharp(Buffer.from(menuArtworkSvg(data,category))).jpeg({quality:91,mozjpeg:true}).toBuffer()
}
