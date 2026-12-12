const q=(q,a,b,c,answer,why)=>({q,options:[a,b,c],answer,why})
export const demo={title:'第一章 · 从整除到素数无穷',minutes:45,skip:true,topics:[
{title:'整除的性质',page:'10–12',goal:'从整除的定义出发，证明公因子也整除两数的差。',source:'设 a，b，d 为整数，d ≠ 0。若 d ∣ a 且 d ∣ b，则对任意整数 u，v，都有 d ∣ (ua + vb)。',hint:'试把 a 和 b 写成 d 的整数倍，再提取公因子。',pre:q('已知 d ∣ a，以下哪种写法一定成立？','d = ma，m 为整数','a = md，m 为整数','a = d + 1',1,'d 整除 a，表示 a 是 d 的整数倍。'),steps:['展开定义\n设 d ∣ a 且 d ∣ b。存在整数 m、n，使 a = md，b = nd。','构造差值\n代入两式并提取公因子，得 a − b = md − nd = (m − n)d。','回到定义\n由于 m − n 仍为整数，故 d ∣ (a − b)。同理，ua + vb = (um + vn)d，所以 d 整除任意整数线性组合。'],post:q('设 d > 0，且 d ∣ N，d ∣ (N + 1)。d 只能是多少？','1','2','N + 1',0,'相减得 d ∣ 1。1 的正因子只有 1。')},
{title:'合数的素因子',page:'13–14',goal:'用强归纳法说明每个合数至少有一个素因子。',source:'素数是大于 1 且正因子只有 1 和自身的整数。每个合数至少有一个素因子。',hint:'将合数分解为两个较小的因子，较小的因子也可能是合数。',pre:q('关于 18 的正因子，哪一个也是素数？','1','6','3',2,'3 是素数，且 18 = 3 × 6。1 既不是素数也不是合数。'),steps:['归纳基础\n最小的合数 4 = 2 × 2，有素因子 2。','分解合数\n设小于 m 的所有合数都有素因子。对合数 m > 4，写成 m = ab，其中 1 < a ≤ b < m。','分情况讨论\n若 a 为素数，它就是 m 的素因子。若 a 为合数，因 a < m，由归纳假设，存在素数 p ∣ a。','传递整除关系\n由 p ∣ a 且 a ∣ m 可得 p ∣ m。两种情况都能找到素因子，命题成立。'],post:q('在 m = ab 中，若 a 也是合数，为什么能对它使用归纳假设？','因为 a 一定是偶数','因为 a 是比 m 小的合数','因为 b 一定是素数',1,'强归纳假设覆盖所有小于 m 的合数，包括 a。')},
{title:'素数有无穷多个',page:'15',goal:'用反证法构造新整数，说明有限的素数列表无法包含所有素数。',source:'定理（Infinite Primes）\n素数有无穷多个。',hint:'假如已经列出所有素数，把它们全部相乘再加 1。新数除以表中的任何素数，余数是多少？',pre:q('若要用反证法证明素数有无穷多个，应从哪个假设开始？','所有素数恰好是有限个','每个合数都有素因子','所有奇数都是素数',0,'反证法从结论的否定出发，假设素数只有有限个。'),steps:['提出反设\n假设所有素数为 p₁，p₂，…，pₖ，记它们的乘积为 P = p₁p₂⋯pₖ。','构造新数\n令 N = P + 1。因为 N 大于列表中的每一个素数，在反设下它不可能是素数，所以 N 是合数。','选取素因子\n每个合数都有素因子。取素数 q ∣ N，由反设，q 必是某个 pᵢ，因此 q ∣ P。','推出矛盾\n由 q ∣ N 且 q ∣ P，得 q ∣ (N − P)，即 q ∣ 1。这与素数 q > 1 矛盾。','得到结论\n原假设不成立，故素数有无穷多个。注意，无需断言乘积加 1 一定是素数。'],post:q('任取有限个不同的素数，记乘积为 P。关于 P + 1，一定成立的是哪一项？','它必为素数','它能被所选的某个素数整除','它至少有一个不在原列表中的素因子',2,'P + 1 除以列表里的任何素数都余 1。它本身未必是素数，例如 2 × 5 × 11 + 1 = 111 = 3 × 37。')}
]}
export function topic(title,source,page='自编'){
 const match=demo.topics.find((x,i)=>[title==='整除的性质',title==='合数的性质'||title==='合数的素因子',/Infinite Primes|素数有无穷多个/.test(title+source)][i])
 if(match)return {...structuredClone(match),page,source}
 return {title,page,source,goal:'能用自己的话解释「'+title+'」，说明适用条件并举例。',pre:{q:'关于「'+title+'」，你已经知道哪些条件或结论？请写下你的初步判断。',why:'结合原课件检查概念与前提。'},hint:'先找出已知条件和要说明的结论，再用一个简单例子检验。',steps:['阅读课件\n'+source,'梳理推理\n区分前提和结论。尝试改变一个条件，判断结论是否仍然成立。'],post:{q:'请解释「'+title+'」的关键推理，并给出一个例子或证明。',why:'核对前提、推理依据及结论是否与课件相符。'}}
}
export async function readSlides(file){
 const buf=await file.arrayBuffer(),pages=[]
 if(/\.pdf$/i.test(file.name)){
 const pdf=await import('./pdf.min.mjs');pdf.GlobalWorkerOptions.workerSrc='/pdf.worker.min.mjs'
 const doc=await pdf.getDocument({data:buf,isEvalSupported:false}).promise
 for(let i=1;i<=doc.numPages;i++){
 const p=await doc.getPage(i), lines=[];let y
 for(const el of (await p.getTextContent()).items){
 if(!el.str?.trim())continue
 if(!lines.length||Math.abs(y-el.transform[5])>5){lines.push('');y=el.transform[5]}
 lines[lines.length-1]+=el.str
 } pages.push(lines.join('\n'))
 }await doc.destroy()
 }else if(/\.pptx$/i.test(file.name)){
 const {unzipSync,strFromU8}=await import('./zip.mjs')
 let size=0
 const files=unzipSync(new Uint8Array(buf),{filter:f=>{if(!/^ppt\/(slides\/slide\d+\.xml|presentation\.xml|_rels\/presentation.xml.rels)$/.test(f.name))return false
 if((size+=f.originalSize)>45000000)throw Error('课件内容过大');return true}})
 const parse=f=>new DOMParser().parseFromString(strFromU8(files[f]),'application/xml')
 const elements=(root,tag)=>[...root.getElementsByTagNameNS('*',tag)]
 let paths=Object.keys(files).filter(n=>n.startsWith('ppt/slides/')).sort((a,b)=>a.localeCompare(b,'en',{numeric:true}))
 if(files['ppt/presentation.xml']&&files['ppt/_rels/presentation.xml.rels']){
 const rel=Object.fromEntries(elements(parse('ppt/_rels/presentation.xml.rels'),'Relationship').map(e=>[e.getAttribute('Id'),'ppt/'+e.getAttribute('Target')]))
 const order=elements(parse('ppt/presentation.xml'),'sldId').map(e=>rel[e.getAttribute('r:id')])
 if(order.length&&order.every(n=>files[n]))paths=order
 }
 for(const f of paths)pages.push(elements(parse(f),'p').map(p=>elements(p,'t').map(x=>x.textContent).join('')).join('\n'))
 }else throw Error('请将旧版 PPT 另存为 PPTX 或 PDF')
 return pages
}
export function outline(pages){
 const result=[]
 pages.forEach((p,i)=>{
 const lines=p.split(/\n/).map(l=>l.trim()).filter(l=>l&&!/\d+\s*\/\s*\d+$/.test(l)&&!/^\d+$/.test(l))
 const title=(lines[0]||'待补充内容').slice(0,50),src=lines.join('\n')
 const prev=result.at(-1)
 if(prev&&prev.title===title&&src&&prev.source.length+src.length<4500){
 const start=prev.page.split('–')[0]
 result[result.length-1]=topic(title,prev.source+'\n'+src,start+'–'+(i+1))
 }else result.push(topic(title,src,String(i+1)))
 })
 return result
}
