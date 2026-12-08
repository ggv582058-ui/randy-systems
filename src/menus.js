import { config } from './config.js'
import { timeAndDate, normalizeCommand } from './lib/utils.js'

import { categories } from './lib/command-catalog.js'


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
