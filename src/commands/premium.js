import axios from 'axios'
import sharp from 'sharp'
import ffmpegPath from 'ffmpeg-static'
import { spawn } from 'node:child_process'
import { mkdtemp, writeFile, readFile, rm, stat } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { jidToNumber } from '../lib/utils.js'

const actions = {
  kiss: ['kiss','le mandó un beso a','💙'], hug: ['hug','abrazó a','🫂'],
  pat: ['pat','acarició a','✨'], slap: ['slap','le dio una bofetada de broma a','💫'],
  highfive: ['highfive','chocó los cinco con','🙌'], poke: ['poke','le dio un toque a','👉'],
  dance: ['dance','está bailando con','🎶'], wave: ['wave','saludó a','👋'],
  smile: ['smile','le sonrió a','😊'], wink: ['wink','le guiñó un ojo a','😉'],
  cuddle: ['cuddle','se acurrucó con','🫶'], blush: ['blush','se sonrojó frente a','🌸'],
  cry: ['cry','está llorando junto a','🥺'], happy: ['happy','celebra con','🎉'],
  bonk: ['bonk','le dio un golpecito de caricatura a','⭐'], handhold: ['handhold','tomó de la mano a','🤝']
}
const http = { timeout: 8000, maxRedirects: 0, headers: { 'User-Agent': 'RandySystems/2.0 (+https://github.com/ggv582058-ui/randy-systems)' } }
let mediaBusy = false
async function convertGif(buffer) {
  const dir = await mkdtemp(join(tmpdir(), 'rs-gif-'))
  try {
    const input = join(dir, 'in.gif'), output = join(dir, 'out.mp4')
    await writeFile(input, buffer)
    await new Promise((resolve, reject) => {
      const child = spawn(ffmpegPath, ['-nostdin','-y','-threads','1','-i',input,'-t','6','-filter_threads','1','-vf','fps=20,scale=480:480:force_original_aspect_ratio=decrease:force_divisible_by=2','-an','-c:v','libx264','-threads','1','-preset','ultrafast','-crf','24','-pix_fmt','yuv420p','-movflags','+faststart',output], {stdio:'ignore'})
      const timer = setTimeout(() => child.kill('SIGKILL'), 12000)
      child.once('error', e => { clearTimeout(timer); reject(e) })
      child.once('close', code => { clearTimeout(timer); code === 0 ? resolve() : reject(new Error('gif conversion failed')) })
    })
    const size = (await stat(output)).size
    if (!size || size > 4 * 1024 * 1024) throw new Error('gif size')
    return await readFile(output)
  } finally { await rm(dir, {recursive:true,force:true}).catch(()=>{}) }
}


// Real SFW anime GIFs only; never substitute generated cards.
const gifCache = new Map()
const maxGifBytes = 12 * 1024 * 1024
const waifuCategories = new Set(['kiss','hug','pat','slap','highfive','poke','dance','wave','smile','wink','cuddle','blush','cry','happy','bonk','handhold'])
async function fetchAnimeGif(rawUrl, hostname) {
  const url = new URL(rawUrl)
  if (url.protocol !== 'https:' || url.hostname !== hostname || url.username || url.password || url.port) throw new Error('unexpected asset host')
  const asset = await axios.get(url.href, {...http,timeout:6500,responseType:'arraybuffer',maxContentLength:maxGifBytes})
  const bytes = Buffer.from(asset.data)
  if (bytes.length > maxGifBytes || !/^GIF8[79]a$/.test(bytes.subarray(0,6).toString())) throw new Error('invalid gif content')
  const metadata = await sharp(bytes, {limitInputPixels: 16000000}).metadata()
  if (metadata.format !== 'gif' || !(metadata.pages > 1) || metadata.width > 1600 || (metadata.pageHeight || metadata.height) > 1600) throw new Error('invalid animated gif')
  return convertGif(bytes)
}
async function remoteReaction(category) {
  const providers = [
    async () => {
      const response = await axios.get('https://nekos.best/api/v2/' + category, {...http,timeout:4500,maxContentLength:32000})
      return fetchAnimeGif(response.data?.results?.[0]?.url, 'nekos.best')
    }
  ]
  if (waifuCategories.has(category)) providers.push(async () => {
    const response = await axios.get('https://api.waifu.pics/sfw/' + category, {...http,timeout:4500,maxContentLength:16000})
    return fetchAnimeGif(response.data?.url, 'i.waifu.pics')
  })
  for (const provider of providers) {
    try {
      const video = await provider()
      // Small bounded cache for provider outages, per reaction.
      gifCache.delete(category)
      gifCache.set(category,video)
      while ([...gifCache.values()].reduce((n,b)=>n+b.length,0)>8*1024*1024) gifCache.delete(gifCache.keys().next().value)
      return video
    } catch (error) {
      console.warn('RS anime provider failed:',category,error?.response?.status || error?.code || String(error?.message||'unknown').slice(0,100))
    }
  }
  if (gifCache.has(category)) return gifCache.get(category)
  throw new Error('anime GIF providers unavailable')
}

async function anime(ctx, action) {
  const [category, phrase, icon] = actions[action]
  const target = ctx.getTargetJid()
  if (!target || target === ctx.sender) return ctx.reply('💎 Etiqueta a otra persona o responde a su mensaje con .' + action)
  if (!/^\d+(?::\d+)?@(lid|s\.whatsapp\.net)$/.test(target)) return ctx.reply('❌ Mención inválida.')
  if (mediaBusy) return ctx.reply('⏳ Otra animación está en proceso. Intenta en unos segundos.')
  const text = icon + ' *RS ANIME EXPERIENCE*\n\n@' + jidToNumber(ctx.sender) + ' ' + phrase + ' @' + jidToNumber(target) + '\n\n✦ RANDY SYSTEMS'
  const mentions = [...new Set([ctx.sender,target])]
  mediaBusy = true
  try {
    const video = await remoteReaction(category)
    try {
      return await ctx.sock.sendMessage(ctx.jid,{video,gifPlayback:true,mimetype:'video/mp4',caption:text,mentions},{quoted:ctx.msg})
    } catch (error) {
      console.warn('RS anime GIF upload failed:', category, error?.code || String(error?.message||'unknown').slice(0,100))
      return await ctx.sock.sendMessage(ctx.jid,{video,mimetype:'video/mp4',caption:text,mentions},{quoted:ctx.msg})
    }
  } catch (error) {
    console.error('RS anime delivery failed:', category, error?.code || String(error?.message||'unknown').slice(0,100))
    return await ctx.sock.sendMessage(ctx.jid,{text:text+'\n⚠️ No pude cargar el GIF de anime. Intenta de nuevo en unos segundos.',mentions},{quoted:ctx.msg})
  } finally { mediaBusy = false }
}

const games = new Map()
const words = ['sistema','planeta','cristal','codigo','galaxia','robot','diamante','musica','estrella','teclado']
const quiz = [
  ['¿Cuál es el planeta rojo?','marte'],['¿Cuántos lados tiene un hexágono?','6'],
  ['¿Cuál es la capital de Japón?','tokio'],['¿Qué lenguaje se usa normalmente para dar estilo a una web?','css'],
  ['¿Cuál es el océano más grande?','pacifico'],['¿Cuánto es 9 × 7?','63']
]
const normalize = s => String(s||'').trim().toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g,'')
const key = (ctx,game) => JSON.stringify([ctx.sock.user?.id,ctx.jid,ctx.sender,game])
function getGame(k) { const g = games.get(k); if (!g || g.expires <= Date.now()) {games.delete(k);return null} return g }
function setGame(k,g) { if(games.size>=200 && !games.has(k)) games.delete(games.keys().next().value);games.set(k,{...g,expires:Date.now()+10*60*1000}) }
const board = g => [...g.word].map(c=>g.guesses.includes(c)?c:'_').join(' ')
async function hangman(ctx) {
  const k=key(ctx,'hangman'), arg=normalize(ctx.argText)
  let g=getGame(k)
  if (!arg || arg==='nuevo') {
    if (g && !arg) return ctx.reply('🎮 *RS AHORCADO*\n'+board(g)+'\nIntentos restantes: '+g.left+'\n.ahorcado letra')
    g={word:words[Math.floor(Math.random()*words.length)],guesses:[],left:6}
    setGame(k,g)
    return ctx.reply('🎮 *RS AHORCADO*\n'+board(g)+'\n6 intentos. Usa .ahorcado letra')
  }
  if (!g) return ctx.reply('Inicia con .ahorcado')
  if (arg==='salir') {games.delete(k);return ctx.reply('Juego cerrado.')}
  if (!/^[a-z]$/.test(arg)) return ctx.reply('Escribe una letra: .ahorcado a')
  if (g.guesses.includes(arg)) return ctx.reply('Ya usaste esa letra.\n'+board(g))
  g.guesses.push(arg)
  if(!g.word.includes(arg))g.left--
  if([...g.word].every(c=>g.guesses.includes(c))){games.delete(k);return ctx.reply('🏆 ¡Ganaste! Palabra: '+g.word)}
  if(g.left<=0){games.delete(k);return ctx.reply('Fin del juego. Palabra: '+g.word)}
  setGame(k,g);return ctx.reply('🎮 '+board(g)+'\nIntentos restantes: '+g.left)
}
async function trivia(ctx) {
  const k=key(ctx,'quiz'),arg=normalize(ctx.argText),g=getGame(k)
  if(!arg || arg==='nuevo'){
    if(g&&!arg)return ctx.reply('🧠 '+g.question+'\nResponde con .trivia respuesta')
    const [question,answer]=quiz[Math.floor(Math.random()*quiz.length)];setGame(k,{question,answer,left:3})
    return ctx.reply('🧠 *RS TRIVIA*\n'+question+'\nResponde con .trivia respuesta')
  }
  if(!g)return ctx.reply('Inicia con .trivia')
  if(arg===g.answer){games.delete(k);return ctx.reply('🏆 ¡Correcto!')}
  if(--g.left===0){games.delete(k);return ctx.reply('La respuesta era: '+g.answer)}
  setGame(k,g);return ctx.reply('❌ Incorrecto. Intentos restantes: '+g.left)
}
async function resize(ctx) {
  const [w,h]=ctx.args.map(Number)
  if(ctx.args.length!==2||![w,h].every(n=>Number.isInteger(n)&&n>=32&&n<=2048)||w*h>4000000)return ctx.reply('Uso: .resize 720 720 (32–2048 px)')
  try {
    const {buffer,type}=await ctx.downloadQuotedOrCurrent()
    if(!['imageMessage','stickerMessage'].includes(type))return ctx.reply('Responde a una imagen o sticker.')
    const image=await sharp(buffer,{limitInputPixels:16000000}).resize(w,h,{fit:'contain',background:'#0a1424'}).png().toBuffer()
    return ctx.sock.sendMessage(ctx.jid,{image,caption:'💎 RANDY SYSTEMS · '+w+' × '+h},{quoted:ctx.msg})
  }catch{return ctx.reply('❌ No pude redimensionar la imagen.')}
}
export const premiumCommands = {
  ...Object.fromEntries(Object.keys(actions).map(action=>[action,ctx=>anime(ctx,action)])),
  muak:ctx=>anime(ctx,'kiss'), beso:ctx=>anime(ctx,'kiss'), abrazo:ctx=>anime(ctx,'hug'),
  ahorcado:hangman, hangman, trivia, quiz:trivia,
  resize, redimensionar:resize,
  say:async ctx=>ctx.argText&&ctx.argText.length<=1000?ctx.reply('💬 RS · '+ctx.argText):ctx.reply('Uso: .say texto (máx. 1000 caracteres)')
}
