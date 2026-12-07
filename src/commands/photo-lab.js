const specs=Object.freeze({
 hd:['Mejora nitidez y contraste; no recupera detalle perdido.','hd'],
 gris:['Convierte a blanco y negro.','gris'],
 espejo:['Invierte horizontalmente.','espejo'],
 rotar:['Gira 90, 180 o 270 grados.','rotar 90'],
 blur:['Desenfoca la imagen completa.','blur 5'],
 png:['Convierte a PNG.','png'],
 jpg:['Convierte a JPEG.','jpg']
})
export function photoPlan(name,args=[]){
 if(!Object.hasOwn(specs,name))return null
 if(name==='rotar'){const n=Number(args[0]??90);if(args.length>1||![90,180,270].includes(n))return null;return {name,n}}
 if(name==='blur'){const n=Number(args[0]??5);if(args.length>1||!Number.isFinite(n)||n<1||n>20)return null;return {name,n}}
 return args.length?null:{name}
}
export async function transformPhoto(buffer,plan){
 const {default:sharp}=await import('sharp')
 let image=sharp(buffer,{limitInputPixels:16000000,failOn:'error'}).rotate()
 // Restrict output and work size; upscaling HD is capped at 2x.
 const meta=await image.metadata()
 const w=meta.width||0,h=meta.height||0
 if(!w||!h)throw Error('invalid image')
 const edge=plan.name==='hd'?Math.min(2048,Math.max(w,h)*2):2048
 if(plan.name==='rotar'){
   const normalized=await image.resize({width:2048,height:2048,fit:'inside',withoutEnlargement:true}).png().toBuffer()
   image=sharp(normalized,{limitInputPixels:16000000}).rotate(plan.n)
 }else{
   image=image.resize({width:edge,height:edge,fit:'inside',withoutEnlargement:plan.name!=='hd'})
   if(plan.name==='hd')image=image.normalize().sharpen({sigma:1})
   if(plan.name==='gris')image=image.grayscale()
   if(plan.name==='espejo')image=image.flop()
   if(plan.name==='blur')image=image.blur(plan.n)
 }
 const png=plan.name==='png'
 const bytes=await (png?image.png():image.flatten({background:'#ffffff'}).jpeg({quality:92,mozjpeg:true})).toBuffer()
 if(!bytes.length||bytes.length>12*1024*1024)throw Error('output too large')
 return bytes
}
let busy=false
export function createPhotoCommands(transform=transformPhoto){
 return Object.fromEntries(Object.keys(specs).map(name=>[name,async ctx=>{
   const plan=photoPlan(name,ctx.args||[])
   if(!plan)return ctx.reply('Uso: .'+specs[name][1]+' — responde a una imagen.')
   if(busy)return ctx.reply('⏳ Otra edición está en proceso. Intenta de nuevo.')
   busy=true
   try{
     const {buffer,type}=await ctx.downloadQuotedOrCurrent()
     if(!['imageMessage','stickerMessage'].includes(type))return ctx.reply('Responde a una imagen o sticker.')
     const image=await transform(buffer,plan)
     if(name==='png'||name==='jpg')return await ctx.sock.sendMessage(ctx.jid,{document:image,mimetype:name==='png'?'image/png':'image/jpeg',fileName:'RS.'+name},{quoted:ctx.msg})
     return await ctx.sock.sendMessage(ctx.jid,{image,caption:'💜 RS // PHOTO LAB\n'+specs[name][0]},{quoted:ctx.msg})
   }catch(error){console.warn('RS photo edit:',name,error?.message);return ctx.reply('❌ No pude editar esa imagen. Prueba con una foto normal de menor tamaño.')}
   finally{busy=false}
 }]))
}
export const photoCommands=createPhotoCommands()
