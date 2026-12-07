export const extraCommands={
 miembros:async ctx=>{
   if(!ctx.isGroup)return ctx.reply('Solo funciona en grupos.')
   if(!ctx.groupMetadata)return ctx.reply('No pude consultar el grupo.')
   const p=ctx.groupMetadata.participants||[]
   const admins=p.filter(x=>Boolean(x.admin||x.isAdmin||x.isSuperAdmin)).length
   return ctx.reply('💜 *RS // GROUP DATA*\nMiembros: '+p.length+'\nAdministradores: '+admins+'\nMiembros sin rango: '+(p.length-admins))
 },
 reglas:async ctx=>{
   if(!ctx.isGroup)return ctx.reply('Solo funciona en grupos.')
   if(!ctx.groupMetadata)return ctx.reply('No pude consultar el grupo.')
   return ctx.reply('💜 *RS // REGLAS DEL GRUPO*\n'+(ctx.groupMetadata.desc||'El grupo no tiene una descripción configurada.'))
 }
}
