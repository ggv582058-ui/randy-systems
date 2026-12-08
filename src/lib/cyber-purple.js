export function cyberPurpleSvg() {
 return '<svg xmlns="http://www.w3.org/2000/svg" width="1080" height="450" viewBox="0 0 1080 450"><defs><linearGradient id="bg" x2="1" y2="1"><stop stop-color="#090611"/><stop offset=".55" stop-color="#241344"/><stop offset="1" stop-color="#10091e"/></linearGradient><radialGradient id="glow"><stop stop-color="#a34df8" stop-opacity=".6"/><stop offset="1" stop-color="#a34df8" stop-opacity="0"/></radialGradient><linearGradient id="metal" x2="0" y2="1"><stop stop-color="#fff"/><stop offset=".48" stop-color="#e3c3ff"/><stop offset=".53" stop-color="#9a66d9"/><stop offset="1" stop-color="#f4e9ff"/></linearGradient><linearGradient id="glass" x2=".5" y2="1"><stop stop-color="#513079" stop-opacity=".85"/><stop offset="1" stop-color="#180f2b" stop-opacity=".8"/></linearGradient><radialGradient id="planet"><stop stop-color="#ad65ef"/><stop offset=".45" stop-color="#5c258d"/><stop offset="1" stop-color="#10091e"/></radialGradient><linearGradient id="edge" x2="1" y2="1"><stop stop-color="#fbdeff"/><stop offset=".35" stop-color="#b352ff"/><stop offset=".7" stop-color="#4d1d79"/><stop offset="1" stop-color="#e3a4ff"/></linearGradient><pattern id="grid" width="36" height="36" patternUnits="userSpaceOnUse"><path d="M36 0H0V36" fill="none" stroke="#ac77e9" stroke-opacity=".10"/></pattern></defs><rect width="1080" height="450" fill="url(#bg)"/><rect width="1080" height="450" fill="url(#grid)"/><ellipse cx="805" cy="85" rx="385" ry="300" fill="url(#glow)"/><circle cx="996" cy="75" r="145" fill="url(#planet)" stroke="#c38aff" stroke-width="2" opacity=".8"/><path d="M855 70Q966 30 1075 98M858 100Q980 58 1080 127M878 136Q991 95 1080 151" stroke="#efb5ff" opacity=".18" fill="none"/><path d="M0 0H160L0 150ZM1080 450H900L1080 285Z" fill="#7b38c0" opacity=".45"/><path d="M0 100L100 0M980 450L1080 350M350 0L310 44H680L724 0M360 450L400 408H770L814 450" fill="none" stroke="#d2a3ff" stroke-opacity=".55" stroke-width="2"/><path d="M49 18H1031L1062 49V401L1031 432H49L18 401V49Z" fill="none" stroke="url(#edge)" stroke-width="4"/><path d="M22 150V49L49 22H177M1060 300V400L1031 430H905" stroke="#d28bff" stroke-width="7" fill="none" opacity=".7"/><rect x="39" y="39" width="362" height="372" rx="23" fill="url(#glass)" stroke="#c39afa" stroke-width="2"/><rect x="55" y="55" width="330" height="330" rx="17" fill="#150c28" stroke="#efccff" stroke-width="2"/><text x="220" y="252" text-anchor="middle" font-family="DejaVu Sans,sans-serif" font-size="92" font-weight="bold" fill="url(#metal)">RS</text><g transform="translate(446 51)"><path d="M0 5L14 19L29 0L44 19L58 5L52 37H6Z" fill="url(#metal)" stroke="#f0d8ff" stroke-width="2"/><path d="M7 43H51" stroke="#bc78ff" stroke-width="3"/></g><g font-family="DejaVu Sans,sans-serif"><text x="523" y="80" fill="#e4c7ff" font-size="19" font-weight="bold" letter-spacing="3">OFFICIAL OWNER</text><text x="444" y="157" fill="url(#metal)" font-size="58" font-style="italic" font-weight="bold">RANDY</text><text x="444" y="211" fill="url(#metal)" font-size="48" font-style="italic" font-weight="bold">SYSTEMS</text><path d="M446 237H1006" stroke="#ce92ff" stroke-opacity=".8" stroke-width="2"/><text x="446" y="271" fill="#f0deff" font-size="26" font-weight="bold">CYBER PURPLE</text><text x="446" y="307" fill="#c4a7e5" font-size="18" letter-spacing="2">CRYSTAL CORE / DEV EDITION</text><rect x="444" y="330" width="555" height="59" rx="14" fill="url(#glass)" stroke="#ac71ea"/><text x="461" y="354" fill="#fff" font-size="19" font-weight="bold">Randy • Founder &amp; Developer</text><text x="461" y="376" fill="#c7abe5" font-size="14">RS NETWORK  /  © 2026</text></g></svg>'
}
export async function renderCyberPurpleCover(photo) {
 const { default: sharp } = await import('sharp')
 const svg = Buffer.from(cyberPurpleSvg())
 let overlays = []
 if (photo?.length) {
   try {
     const mask=Buffer.from('<svg width="330" height="330"><path d="M25 0H305L330 25V305L305 330H25L0 305V25Z" fill="white"/></svg>')
     const portrait=await sharp(photo,{limitInputPixels:16000000}).rotate().resize(330,330,{fit:'cover'}).ensureAlpha().composite([{input:mask,blend:'dest-in'}]).png().toBuffer()
     overlays=[{input:portrait,left:55,top:55}]
   } catch {}
 }
 const img=sharp(svg)
 if(overlays.length) img.composite(overlays)
 return img.jpeg({quality:91,mozjpeg:true}).toBuffer()
}

const xml=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&apos;'}[c]))
export function cyberPurpleIndexSvg(categories,prefix='.') {
 const rows=[
 ['stickers','STICKER STUDIO','Creación y edición de stickers','ST',['s','ske','sa']],
 ['descargas','MEDIA ENGINE','Descargas y multimedia','ME',['play','ig','tt']],
 ['grupos','ADMIN CONTROL','Administración de grupos','AC',['admins','kick','requestgp-list']],
 ['ia','AI LAB','Inteligencia artificial','AI',['ia','resumir','traducir']],
 ['herramientas','TOOLS SDK','Herramientas y utilidades','SDK',['hd','qr','resize']],
 ['social','SOCIAL HUB','Redes y perfil','SH',['perfil','owner']],
 ['anime','ANIME FX','Reacciones y multimedia','FX',['kiss','hug','dance']],
 ['diversion','GAME CENTER','Juegos y entretenimiento','GC',['trivia','ahorcado','ship']],
 ['general','SYSTEM CORE','Sistema y estado del bot','RS',['ping','estado','botinfo']]
 ].filter(r=>Object.hasOwn(categories,r[0]))
 const height=190+rows.length*100
 const panels=rows.map(([key,title,desc,icon,commands],i)=>{
 const y=105+i*100
 const available=commands.filter(c=>categories[key].includes(c))
 return '<rect x="24" y="'+y+'" width="1032" height="88" rx="16" fill="url(#glass)" stroke="#bd79fa"/><rect x="40" y="'+(y+12)+'" width="64" height="64" rx="15" fill="#4a226a" stroke="#e5b3ff"/><text x="72" y="'+(y+51)+'" text-anchor="middle" font-size="21" font-weight="bold" fill="#efd6ff">'+icon+'</text><text x="123" y="'+(y+33)+'" font-size="23" font-weight="bold" fill="#fff">'+String(i+1).padStart(2,'0')+' / '+title+'</text><text x="123" y="'+(y+60)+'" font-size="17" fill="#c9a9e8">'+desc+' · '+categories[key].length+' comandos</text><path d="M540 '+(y+16)+'V'+(y+72)+'" stroke="#a359d9"/>'+available.map((cmd,j)=>{const x=557+j*162;return '<rect x="'+x+'" y="'+(y+22)+'" width="154" height="42" rx="11" fill="#231135" stroke="#d495ff"/><text x="'+(x+77)+'" y="'+(y+49)+'" text-anchor="middle" font-size="'+(cmd.length>13?15:20)+'" font-weight="bold" fill="#f5e5ff">'+xml(prefix+cmd)+'</text>'}).join('')
 }).join('')
 return '<svg xmlns="http://www.w3.org/2000/svg" width="1080" height="'+height+'" viewBox="0 0 1080 '+height+'"><defs><linearGradient id="glass" x2="0" y2="1"><stop stop-color="#432161"/><stop offset="1" stop-color="#120b20"/></linearGradient><linearGradient id="bg" x2="1" y2="1"><stop stop-color="#1f0d35"/><stop offset="1" stop-color="#06040b"/></linearGradient></defs><rect width="1080" height="'+height+'" fill="url(#bg)"/><g font-family="DejaVu Sans,sans-serif"><text x="30" y="44" font-size="32" font-weight="bold" fill="#f1dfff">RS // COMMAND INDEX</text><text x="30" y="76" font-size="19" fill="#cba1f4">CYBER PURPLE  /  OFFICIAL OWNER: RANDY</text>'+panels+'<text x="30" y="'+(height-25)+'" font-size="20" fill="#d8afff">RS DEVELOPMENT © 2026  /  Accesos destacados · .menu visual [módulo]</text></g></svg>'
}
export async function renderCyberPurpleIndex(categories,prefix) {
 const {default:sharp}=await import('sharp')
 return sharp(Buffer.from(cyberPurpleIndexSvg(categories,prefix))).jpeg({quality:91,mozjpeg:true}).toBuffer()
}

export function cyberPurpleCategorySvg(key,commands,prefix='.') {
 const height=180+Math.ceil(commands.length/2)*76
 const panels=commands.map((command,i)=>{
   const x=24+(i%2)*522,y=100+Math.floor(i/2)*76
   return '<rect x="'+x+'" y="'+y+'" width="510" height="64" rx="13" fill="#241333" stroke="#bd79fa"/><text x="'+(x+18)+'" y="'+(y+40)+'" fill="#bfa0ed" font-size="19">'+String(i+1).padStart(2,'0')+'</text><text x="'+(x+65)+'" y="'+(y+40)+'" font-size="26" font-weight="bold" fill="#f7eaff">'+xml(prefix+command)+'</text>'
 }).join('')
 return '<svg xmlns="http://www.w3.org/2000/svg" width="1080" height="'+height+'" viewBox="0 0 1080 '+height+'"><defs><linearGradient id="bg" x2="1" y2="1"><stop stop-color="#32184f"/><stop offset="1" stop-color="#090511"/></linearGradient></defs><rect width="1080" height="'+height+'" fill="url(#bg)"/><g font-family="DejaVu Sans,sans-serif"><text x="30" y="42" font-size="32" font-weight="bold" fill="#f5eaff">RS // '+xml(key.toUpperCase())+'</text><text x="30" y="74" font-size="19" fill="#d3b2ff">CYBER PURPLE  /  '+commands.length+' COMANDOS</text>'+panels+'<text x="30" y="'+(height-25)+'" font-size="20" fill="#d8afff">OWNER: RANDY  /  RS DEVELOPMENT © 2026</text></g></svg>'
}
export async function renderCyberPurpleCategory(key,commands,prefix) {
 const {default:sharp}=await import('sharp')
 return sharp(Buffer.from(cyberPurpleCategorySvg(key,commands,prefix))).jpeg({quality:91,mozjpeg:true}).toBuffer()
}
