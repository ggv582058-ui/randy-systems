import { config } from './config.js'
import { timeAndDate, normalizeCommand } from './lib/utils.js'

const categories = {
  stickers: ['sticker', 's', 'sa', 's2', 'saudio', 'stickeraudio', 'cl', 'ske', 'letr', 'sck', 'cleansticker', 'swm', 'wm', 'stickerwm', 'toimg', 'toimage', 'stickerinfo', 'soundinfo', 'guiasonido'],
  descargas: ['play', 'ytplay', 'youtube.play', 'spotify', 'sp', 'ytmp3', 'yta', 'ytmp4', 'ytvideo', 'playvideo', 'youtube.video', 'tiktok', 'tt', 'tiktoknowm', 'ttnowm', 'instagram', 'ig', 'mediahelp', 'descargas', 'reel', 'play2', 'mp3', 'mp4'],
  grupos: ['admins', 'tagall', 'hidetag', 'kick', 'kill', 'add', 'promote', 'demote', 'link', 'revoke', 'subject', 'desc', 'open', 'close', 'groupinfo', 'nomegp', 'descgp', 'rmfotogp', 'requestgp-list', 'requestgp'],
  ia: ['ia', 'ai', 'pregunta', 'chatgpt', 'resumir', 'traducir', 'resetia'],
  herramientas: ['hora', 'fecha', 'calc', 'qr', 'id', 'jid', 'runtime', 'avatar', 'getpic', 'pfp', 'qrcode', 'resize', 'redimensionar', 'say', 'ver'],
  social: ['perfil', 'profile', 'me', 'owner', 'grupo', 'saludar'],
  anime: ['kiss', 'muak', 'beso', 'hug', 'abrazo', 'pat', 'slap', 'highfive', 'poke', 'dance', 'wave', 'smile', 'wink', 'cuddle', 'blush', 'cry', 'happy', 'bonk', 'handhold'],
  diversion: ['dado', 'moneda', '8ball', 'ship', 'rate', 'chiste', 'reto', 'verdad', 'ahorcado', 'hangman', 'trivia', 'quiz'],
  general: ['menu', 'ping', 'botinfo', 'ayuda', 'prefix', 'estado', 'uptime', 'comandos', 'setppbot', 'allmenu', 'info', 'status', 'p']
}

const labels = { stickers: '🎨 STICKER STUDIO', descargas: '🎧 MEDIA CENTER', grupos: '🛡️ ADMINISTRACIÓN', ia: '🤖 INTELIGENCIA ARTIFICIAL', herramientas: '⚙️ UTILIDADES', social: '💎 SOCIAL', anime: '🌌 ANIME EXPERIENCE', diversion: '🎮 ENTRETENIMIENTO', general: '📡 SISTEMA' }
const aliases = { sticker:'stickers', media:'descargas', descargas:'descargas', admin:'grupos', administracion:'grupos', grupo:'grupos', inteligencia:'ia', ai:'ia', utilidades:'herramientas', entretenimiento:'diversion', juegos:'diversion', sistema:'general', todo:'todos', all:'todos' }
export function normalizeCategory(name = '') {
  const key = normalizeCommand(name)
  return Object.hasOwn(aliases,key) ? aliases[key] : key
}
const line = '━━━━━━━━━━━━━━'
const header = ['*𝗥𝗔𝗡𝗗𝗬 𝗦𝗬𝗦𝗧𝗘𝗠𝗦*', '💎  ᴘʀᴇᴍɪᴜᴍ ᴄᴏɴᴛʀᴏʟ', line]
const footer = ['✦ ᴅᴇᴠᴇʟᴏᴘᴇᴅ ʙʏ ʀᴀɴᴅʏ', '© RS SYSTEMS 2026']
export function mainMenu(profile = {}) {
  const { time, date } = timeAndDate()
  const p = config.prefix
  const name = String(profile.name || 'Usuario').replace(/[\r\n*_`~]/g,' ').slice(0,60)
  return [...header, '*01 / PERFIL DIGITAL*', '› Propietario: Randy 👑', '› Usuario: ' + name, '› Acceso: ' + (profile.isOwner ? 'OWNER' : profile.isAdmin ? 'ADMIN' : 'MEMBER'), '› ' + date + ' · ' + time, '› Prefijo: ' + p, line, '*02 / EXPLORAR MÓDULOS*', '', ...Object.keys(categories).map((k,i) => '◈ ' + String(i+1).padStart(2,'0') + '  *' + labels[k] + '*\n    ' + p + 'menu ' + k + '  ·  ' + categories[k].length), '', line, '📚 ' + p + 'menu todos  |  ⚡ ' + p + 'ping', ...footer].join('\n')
}
const examples = {sa:' (video con sonido; experimental)',wm:' Nombre | Autor',swm:' Nombre | Autor',ske:' Nombre',kill:' @all',requestgp:' -a o -r @usuario',nomegp:' Nuevo nombre',descgp:' Nueva descripción',rmfotogp:'',ahorcado:' [letra]',trivia:' [respuesta]'}
export function categoryMenu(name) {
  const key = normalizeCategory(name)
  if (!Object.hasOwn(categories,key)) return null
  return [...header, '*' + labels[key] + '*  ·  ' + categories[key].length + ' accesos', '', ...categories[key].map(c => '› ' + config.prefix + c + (examples[c] ?? (key === 'anime' ? ' @usuario' : ''))), '', ...(key === 'stickers' ? ['🔊 Audio nativo en pruebas. Usa ' + config.prefix + 'guiasonido.', ''] : []), line, '↩ ' + config.prefix + 'menu', ...footer].join('\n')
}
export function allCommandsMenu() { return Object.keys(categories).map(k => categoryMenu(k)).join('\n\n') }
export { categories }
