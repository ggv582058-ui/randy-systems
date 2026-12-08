import { generalCommands } from './general.js'
import { toolCommands } from './tools.js'
import { mediaCommands } from './media.js'
import { aiCommands } from './ai.js'
import { groupCommands } from './groups.js'
import { stickerCommands } from './stickers.js'
import { socialCommands } from './social.js'
import { funCommands } from './fun.js'
import { downloadCommands } from './downloads.js'
import { ownerCommands } from './owner.js'
import { premiumCommands } from './premium.js'

import { photoCommands } from './photo-lab.js'
import { extraCommands } from './extra.js'

export const commands = {
  ...photoCommands,
  ...extraCommands,
  ...generalCommands,
  ...toolCommands,
  ...mediaCommands,
  ...aiCommands,
  ...groupCommands,
  ...stickerCommands,
  ...socialCommands,
  ...funCommands,
  ...downloadCommands,
  ...ownerCommands,
  ...premiumCommands,
  wm: stickerCommands.swm,
  nomegp: groupCommands.subject,
  descgp: groupCommands.desc,
  s2: stickerCommands.sa,
  toimage: stickerCommands.toimg,
  getpic: toolCommands.avatar,
  pfp: toolCommands.avatar,
  qrcode: toolCommands.qr,
  reel: downloadCommands.ig,
  play2: downloadCommands.playvideo,
  mp4: downloadCommands.playvideo,
  mp3: downloadCommands.play,
  profile: socialCommands.perfil,
  allmenu: generalCommands.comandos,
  info: generalCommands.botinfo,
  status: generalCommands.estado,
  p: generalCommands.ping
}

// Compare the public catalog against actual handlers; surface drift in runtime logs.
import { categories } from '../lib/command-catalog.js'
const listed = new Set(Object.values(categories).flat())
const missingHandlers = [...listed].filter(name=>typeof commands[name]!=='function')
const unlisted = Object.keys(commands).filter(name=>!listed.has(name))
if(missingHandlers.length||unlisted.length) console.warn('RS command catalog mismatch:',{missingHandlers,unlisted})
