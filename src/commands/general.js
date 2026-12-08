import { renderCyberPurpleCover, renderCyberPurpleIndex, renderCyberPurpleCategory } from '../lib/cyber-purple.js'
import { renderModuleGuide } from '../lib/module-guide.js'
import { getCommandGuide } from '../lib/command-guide.js'
import { normalizeCommand } from '../lib/utils.js'
import axios from 'axios'
import { mainMenu, categoryMenu, allCommandsMenu, normalizeCategory, commandCategory, categories } from '../menus.js'
import { config } from '../config.js'
import { formatUptime } from '../lib/utils.js'

const MENU_IMAGE = Buffer.from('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', 'base64')

const pictures = new Map()
export function setMenuPicture(sock, buffer) {
  const id = sock.user?.id
  if (!id) return
  if (pictures.size >= 8 && !pictures.has(id)) pictures.delete(pictures.keys().next().value)
  pictures.set(id, { buffer, at: Date.now() })
}
async function menuPicture(sock) {
  const cachedPicture = pictures.get(sock.user?.id)
  if (cachedPicture && Date.now() - cachedPicture.at < 300000) return cachedPicture.buffer
  try {
    if (!sock.user?.id || typeof sock.profilePictureUrl !== 'function') return cachedPicture?.buffer || MENU_IMAGE
    const url = await Promise.race([
      sock.profilePictureUrl(sock.user.id, 'image'),
      new Promise(resolve => { const timer = setTimeout(() => resolve(null), 2500); timer.unref?.() })
    ])
    if (!url || !url.startsWith('https://')) return cachedPicture?.buffer || MENU_IMAGE
    const response = await axios.get(url, { responseType: 'arraybuffer', timeout: 3000, maxContentLength: 4 * 1024 * 1024, maxRedirects: 0 })
    if (!String(response.headers['content-type'] || '').startsWith('image/')) return cachedPicture?.buffer || MENU_IMAGE
    const buffer = Buffer.from(response.data)
    setMenuPicture(sock, buffer)
    return buffer
  } catch {
    return cachedPicture?.buffer || MENU_IMAGE
  }
}

async function sendFullMenu(ctx) {
  for(const key of Object.keys(categories)) await ctx.reply(categoryMenu(key))
}

export const generalCommands = {
  menu: async ctx => {
    const args=ctx.argText.trim().split(/\s+/)
    const category = normalizeCategory(ctx.argText)
    if(args[0]?.toLowerCase()==='visual' && args[1]) {
      const key=normalizeCategory(args[1]); const m=categoryMenu(key)
      if(!m)return ctx.reply('Categoría no encontrada. Usa '+config.prefix+'menu visual para ver los módulos.')
      try { await ctx.sock.sendMessage(ctx.jid,{image:await renderCyberPurpleCategory(key,categories[key],config.prefix),caption:'💜 RS // CYBER PURPLE · '+categories[key].length+' comandos. Escribe '+config.prefix+'menu '+key+' para copiarlos.'},{quoted:ctx.msg}) }
      catch(error){console.warn('RS visual category:',error?.message);return ctx.reply(m)}
      return
    }
    if (category === 'visual') {
      try { return await ctx.sock.sendMessage(ctx.jid,{image:await renderCyberPurpleIndex(categories,config.prefix),caption:'💜 RS // CYBER PURPLE · Índice gráfico (accesos destacados). Usa '+config.prefix+'menu visual stickers o '+config.prefix+'menu visual herramientas para ver todos los comandos de cada módulo. Escribe '+config.prefix+'menu para copiarlos.'},{quoted:ctx.msg}) }
      catch(error){ console.warn('RS visual index:',error?.message); return ctx.reply(mainMenu({name:ctx.msg.pushName,isAdmin:ctx.isAdmin,isOwner:ctx.isOwner})) }
    }
    if (category === 'todos') return sendFullMenu(ctx)
    if (category) {
      const m = categoryMenu(category)
      if (!m) return ctx.reply('💎 *RS SYSTEMS*\nCategoría no encontrada. Usa ' + config.prefix + 'menu para explorar los módulos.')
      try { await ctx.sock.sendMessage(ctx.jid,{image:await renderModuleGuide(category),caption:'💜 RS SYSTEMS · CYBER PURPLE'},{quoted:ctx.msg}) }
      catch(error){ console.warn('RS module cover:',error?.message) }
      return ctx.reply(m)
    }
    const name = ctx.msg.pushName || 'Usuario'
    const caption = mainMenu({ name, number: ctx.senderNumber, isAdmin: ctx.isAdmin, isOwner: ctx.isOwner })
    // Keep the full native text even when the image caption would exceed the limit.
    if (caption.length > 1000) {
      try { await ctx.sock.sendMessage(ctx.jid,{image:await renderCyberPurpleCover(await menuPicture(ctx.sock)),caption:'💜 RS SYSTEMS · CYBER PURPLE'},{quoted:ctx.msg}) }
      catch(error){ console.warn('RS menu cover:',error?.message) }
      return ctx.reply(caption)
    }
    try { return await ctx.sock.sendMessage(ctx.jid,{image:await renderCyberPurpleCover(await menuPicture(ctx.sock)),caption},{quoted:ctx.msg}) }
    catch(error){ console.warn('RS menu cover:',error?.message); return ctx.reply(caption) }
  },
  guiasonido: async ctx => ctx.reply('🔊 *𝗦𝗧𝗜𝗖𝗞𝗘𝗥 𝗦𝗢𝗨𝗡𝗗 • GUÍA*\n━━━━━━━━━━━━━━━━\n1. Abre un chat y el apartado de stickers.\n2. Pulsa Crear sticker y elige una foto o video.\n3. Toca el icono de ondas de sonido.\n4. Graba o selecciona un audio y recorta hasta 5 segundos.\n5. Guarda y envía el sticker.\n━━━━━━━━━━━━━━━━\nDisponible si tu versión de WhatsApp muestra esa opción. El comando .sa sigue en pruebas para audio nativo.'),
  comandos: sendFullMenu,
  ping: async ctx => { const start = Date.now(); await Promise.resolve().then(() => ctx.react('⚡')).catch(() => {}); return ctx.reply(`⚡ *LATENCIA* · ${Date.now() - start} ms`) },
  botinfo: async ctx => ctx.reply(`🤖 *${config.botName}*\nPrefijo: ${config.prefix}\nRuntime: ${formatUptime(process.uptime())}\nMotor: Baileys\nGrupo: ${config.groupLink}`),
  ayuda: async ctx => {
    const raw=normalizeCommand(ctx.args[0]||'')
    const name=raw.startsWith(config.prefix)?raw.slice(config.prefix.length):raw
    if(!name)return ctx.reply('💜 *RS VISUAL GUIDE*\nUsa '+config.prefix+'ayuda sticker o '+config.prefix+'ayuda qr para ver la ficha de un comando.')
    const key=commandCategory(name),guide=getCommandGuide(name)
    if(!key||!guide)return ctx.reply('Comando no encontrado. Usa '+config.prefix+'menu todos.')
    const example=guide.example.replace(/(^|[\s/])\.(?=[a-z0-9])/gi,(_,lead)=>lead+config.prefix)
    const body=['💜 *RS // COMMAND GUIDE*','━━━━━━ ◈ ━━━━━━','╭─ '+config.prefix+name,'├─ '+guide.description,'╰─ Uso: '+example,'👑 Owner: Randy','↳ '+config.prefix+'menu '+key].join('\n')
    try{await ctx.sock.sendMessage(ctx.jid,{image:await renderModuleGuide(key,config.prefix+name),caption:body},{quoted:ctx.msg})}
    catch(error){console.warn('RS command guide:',error?.message);return ctx.reply(body)}
  },
  prefix: async ctx => ctx.reply(`Mi prefijo actual es: *${config.prefix}*`),
  estado: async ctx => ctx.reply('🟢 Bot conectado y operativo.'),
  uptime: async ctx => ctx.reply(`⏱️ Activo: ${formatUptime(process.uptime())}`),
  runtime: async ctx => ctx.reply(`⏱️ ${formatUptime(process.uptime())}`)
}
