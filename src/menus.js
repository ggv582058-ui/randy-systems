import { config } from './config.js'
import { timeAndDate, normalizeCommand } from './lib/utils.js'

const categories = {
  stickers: ['sticker', 's', 'sa', 's2', 'saudio', 'stickeraudio', 'cl', 'ske', 'letr', 'sck', 'cleansticker', 'swm', 'wm', 'stickerwm', 'toimg', 'toimage', 'stickerinfo', 'soundinfo', 'guiasonido'],
  descargas: ['play', 'ytplay', 'youtube.play', 'spotify', 'sp', 'ytmp3', 'yta', 'ytmp4', 'ytvideo', 'playvideo', 'youtube.video', 'tiktok', 'tt', 'tiktoknowm', 'ttnowm', 'instagram', 'ig', 'mediahelp', 'descargas', 'reel', 'play2', 'mp3', 'mp4'],
  grupos: ['admins', 'tagall', 'hidetag', 'kick', 'kill', 'add', 'promote', 'demote', 'link', 'revoke', 'subject', 'desc', 'open', 'close', 'groupinfo', 'nomegp', 'descgp', 'rmfotogp', 'requestgp-list', 'requestgp', 'miembros', 'reglas'],
  ia: ['ia', 'ai', 'pregunta', 'chatgpt', 'resumir', 'traducir', 'resetia'],
  herramientas: ['hora', 'fecha', 'calc', 'qr', 'id', 'jid', 'runtime', 'avatar', 'getpic', 'pfp', 'qrcode', 'resize', 'redimensionar', 'say', 'ver', 'hd', 'gris', 'espejo', 'rotar', 'blur', 'png', 'jpg'],
  social: ['perfil', 'profile', 'me', 'owner', 'grupo', 'saludar'],
  anime: ['kiss', 'muak', 'beso', 'hug', 'abrazo', 'pat', 'slap', 'highfive', 'poke', 'dance', 'wave', 'smile', 'wink', 'cuddle', 'blush', 'cry', 'happy', 'bonk', 'handhold'],
  diversion: ['dado', 'moneda', '8ball', 'ship', 'rate', 'chiste', 'reto', 'verdad', 'ahorcado', 'hangman', 'trivia', 'quiz'],
  general: ['menu', 'ping', 'botinfo', 'ayuda', 'prefix', 'estado', 'uptime', 'comandos', 'setppbot', 'allmenu', 'info', 'status', 'p']
}

const labels = { stickers: '🎨 STICKER STUDIO', descargas: '🎧 MEDIA CENTER', grupos: '🛡️ ADMINISTRACIÓN', ia: '🤖 INTELIGENCIA ARTIFICIAL', herramientas: '⚙️ UTILIDADES', social: '💎 SOCIAL', anime: '🌌 ANIME EXPERIENCE', diversion: '🎮 ENTRETENIMIENTO', general: '📡 SISTEMA' }
const aliases = { sticker:'stickers', media:'descargas', descargas:'descargas', admin:'grupos', administracion:'grupos', grupo:'grupos', inteligencia:'ia', ai:'ia', utilidades:'herramientas', entretenimiento:'diversion', juegos:'diversion', sistema:'general', todo:'todos', all:'todos' }
export function normalizeCategory(name = '') {
  const key = normalizeCommand(name)
  if (/^\d{1,2}$/.test(key)) return Object.keys(categories)[Number(key)-1] || key
  return Object.hasOwn(aliases,key) ? aliases[key] : key
}
import { renderMainText, renderCategoryText } from './lib/menu-text.js'
export function mainMenu(profile = {}) {
  return renderMainText(profile, config.prefix, categories, labels, timeAndDate())
}
export function categoryMenu(name) {
  const key = normalizeCategory(name)
  if (!Object.hasOwn(categories,key)) return null
  return renderCategoryText(key,config.prefix,categories[key],labels[key])
}
export function allCommandsMenu() { return Object.keys(categories).map(k => categoryMenu(k)).join('\n\n') }
export { categories }

export function commandCategory(command) { return Object.keys(categories).find(key=>categories[key].includes(command)) || null }
