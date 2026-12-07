export function cyberPurpleSvg() {
 return '<svg xmlns="http://www.w3.org/2000/svg" width="1080" height="450" viewBox="0 0 1080 450"><defs><linearGradient id="bg" x2="1" y2="1"><stop stop-color="#090611"/><stop offset=".55" stop-color="#241344"/><stop offset="1" stop-color="#10091e"/></linearGradient><radialGradient id="glow"><stop stop-color="#a34df8" stop-opacity=".6"/><stop offset="1" stop-color="#a34df8" stop-opacity="0"/></radialGradient><linearGradient id="metal" x2="0" y2="1"><stop stop-color="#fff"/><stop offset=".48" stop-color="#e3c3ff"/><stop offset=".53" stop-color="#9a66d9"/><stop offset="1" stop-color="#f4e9ff"/></linearGradient><linearGradient id="glass" x2=".5" y2="1"><stop stop-color="#513079" stop-opacity=".85"/><stop offset="1" stop-color="#180f2b" stop-opacity=".8"/></linearGradient><pattern id="grid" width="36" height="36" patternUnits="userSpaceOnUse"><path d="M36 0H0V36" fill="none" stroke="#ac77e9" stroke-opacity=".10"/></pattern></defs><rect width="1080" height="450" fill="url(#bg)"/><rect width="1080" height="450" fill="url(#grid)"/><ellipse cx="805" cy="85" rx="385" ry="300" fill="url(#glow)"/><path d="M0 0H160L0 150ZM1080 450H900L1080 285Z" fill="#7b38c0" opacity=".45"/><path d="M0 100L100 0M980 450L1080 350M350 0L310 44H680L724 0M360 450L400 408H770L814 450" fill="none" stroke="#d2a3ff" stroke-opacity=".55" stroke-width="2"/><rect x="18" y="18" width="1044" height="414" rx="28" fill="none" stroke="#b77df1" stroke-width="2"/><rect x="39" y="39" width="362" height="372" rx="23" fill="url(#glass)" stroke="#c39afa" stroke-width="2"/><rect x="55" y="55" width="330" height="330" rx="17" fill="#150c28" stroke="#efccff" stroke-width="2"/><text x="220" y="252" text-anchor="middle" font-family="DejaVu Sans,sans-serif" font-size="92" font-weight="bold" fill="url(#metal)">RS</text><g transform="translate(446 51)"><path d="M0 5L14 19L29 0L44 19L58 5L52 37H6Z" fill="url(#metal)" stroke="#f0d8ff" stroke-width="2"/><path d="M7 43H51" stroke="#bc78ff" stroke-width="3"/></g><g font-family="DejaVu Sans,sans-serif"><text x="523" y="80" fill="#e4c7ff" font-size="19" font-weight="bold" letter-spacing="3">OFFICIAL OWNER</text><text x="444" y="157" fill="url(#metal)" font-size="58" font-weight="bold">RANDY</text><text x="444" y="211" fill="url(#metal)" font-size="48" font-weight="bold">SYSTEMS</text><path d="M446 237H1006" stroke="#ce92ff" stroke-opacity=".8" stroke-width="2"/><text x="446" y="271" fill="#f0deff" font-size="26" font-weight="bold">CYBER PURPLE</text><text x="446" y="307" fill="#c4a7e5" font-size="18" letter-spacing="2">CRYSTAL CORE / DEV EDITION</text><rect x="444" y="330" width="555" height="59" rx="14" fill="url(#glass)" stroke="#ac71ea"/><text x="461" y="354" fill="#fff" font-size="19" font-weight="bold">Randy • Founder &amp; Developer</text><text x="461" y="376" fill="#c7abe5" font-size="14">RS NETWORK  /  © 2026</text></g></svg>'
}
export async function renderCyberPurpleCover(photo) {
 const { default: sharp } = await import('sharp')
 const svg = Buffer.from(cyberPurpleSvg())
 let overlays = []
 if (photo?.length) {
   try {
     const mask=Buffer.from('<svg width="330" height="330"><rect width="330" height="330" rx="17" fill="white"/></svg>')
     const portrait=await sharp(photo,{limitInputPixels:16000000}).rotate().resize(330,330,{fit:'cover'}).ensureAlpha().composite([{input:mask,blend:'dest-in'}]).png().toBuffer()
     overlays=[{input:portrait,left:55,top:55}]
   } catch {}
 }
 const img=sharp(svg)
 if(overlays.length) img.composite(overlays)
 return img.jpeg({quality:91,mozjpeg:true}).toBuffer()
}
