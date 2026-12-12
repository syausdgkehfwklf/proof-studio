import http from 'node:http'
import {DatabaseSync} from 'node:sqlite'
import {readFileSync} from 'node:fs'
import {handle} from './lib/api.mjs'
import {fileURLToPath} from 'node:url'
import {execFile} from 'node:child_process'
process.chdir(fileURLToPath(new URL('.',import.meta.url)))
const sql=new DatabaseSync(process.env.CLASS_DB||'classroom.sqlite')
if(!sql.prepare("SELECT name FROM sqlite_master WHERE name='classroom'").get())sql.exec(readFileSync('drizzle/0001_classroom.sql','utf8'))
const db={prepare(query){const q=sql.prepare(query);return{bind(...args){return{first:()=>q.get(...args),all:()=>({results:q.all(...args)}),run:()=>q.run(...args)}}}}}
const port=Number(process.env.PORT||3718),host='127.0.0.1:'+port
const launch=()=>{if(process.argv.includes('--open')&&process.platform==='win32')execFile('explorer.exe',['http://'+host+'/'])}
http.createServer(async(req,res)=>{
 try{
 if(req.headers.host!==host)throw Error()
 res.setHeader('Cache-Control','no-store')
 const path=req.url.split('?')[0]
 if(path==='/api'&&req.method==='POST'){
 const body=[];for await(const chunk of req)body.push(chunk)
 const r=await handle(new Request('http://'+host+'/api',{method:'POST',body:Buffer.concat(body),headers:req.headers}),db)
 res.writeHead(r.status,{'Content-Type':'application/json'});return res.end(await r.text())
 }
 if(path==='/') {res.setHeader('Content-Type','text/html;charset=utf-8');return res.end('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>证理 · 证明导学智能体</title><link rel="icon" href="/favicon.svg"><main id="studio"></main><script type="module" src="/studio.js"></script></html>')}
 if(!/^\/[\w.-]+\.(js|mjs|css|svg|txt)$/.test(path))throw Error()
 const data=readFileSync('public'+path)
 res.setHeader('Content-Type',({'css':'text/css','svg':'image/svg+xml','txt':'text/plain'}[path.split('.').pop()]||'text/javascript')+';charset=utf-8');res.end(data)
 }catch{res.writeHead(404);res.end()}
}).on('error',e=>{if(e.code==='EADDRINUSE')launch();else throw e}).listen(port,'127.0.0.1',()=>{console.log('http://'+host+'/');launch()})
