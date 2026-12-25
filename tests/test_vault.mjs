import { readFileSync } from "fs";
const mem = new Map();
globalThis.localStorage = { getItem:k=>mem.has(k)?mem.get(k):null, setItem:(k,v)=>mem.set(k,String(v)), removeItem:k=>mem.delete(k) };
globalThis.btoa = s=>Buffer.from(s,"binary").toString("base64");
globalThis.atob = s=>Buffer.from(s,"base64").toString("binary");
new Function(readFileSync(process.argv[2],"utf8"))();
const V = globalThis.NoorVault; let ok=0, bad=0;
const t=(c,m)=>{c?ok++:bad++; console.log((c?"PASS ":"FAIL ")+m)};
const SECRET_MSG="আমি খুব একা লাগছে secret-marker-xyz";
// legacy plaintext gets migrated then removed
localStorage.setItem("noor.chats", JSON.stringify([{role:"user",content:"legacy "+SECRET_MSG}]));
let t0=Date.now(); await V.setup("pin","482915"); console.log("setup ms",Date.now()-t0);
t(!localStorage.getItem("noor.chats"),"legacy plaintext removed");
const conv=await V.startConversation();
await V.save(conv,[{role:"user",content:SECRET_MSG},{role:"assistant",content:"reply",sig:"a".repeat(64)}]);
const dump=[...mem.values()].join("\n");
t(!dump.includes("secret-marker") && !dump.includes("একা") && !dump.includes("482915"),"no plaintext/PIN anywhere in storage");
try{await V.unlock("000000"); t(false,"wrong PIN rejected")}catch(e){t(e.message==="wrong-secret","wrong PIN rejected")}
t0=Date.now(); const s=await V.unlock("482915"); console.log("unlock ms",Date.now()-t0);
const all=await V.readAll(s);
t(all.length===2,"2 conversations (legacy + new)");
t(all.some(c=>c.messages[0].content===SECRET_MSG),"decrypts correctly");
t(all[0].messages[1].sig.length===64,"signature kept");
// continue a conversation: same id overwritten
await V.save(all[0].conv,[...all[0].messages,{role:"user",content:"more"}]);
t(V.count()===2,"continuing overwrites same record");
// tamper detection
const list=JSON.parse(localStorage.getItem("noor.vault.chats")); const b=Buffer.from(list[0].ct,"base64"); b[5]^=1; list[0].ct=b.toString("base64");
localStorage.setItem("noor.vault.chats",JSON.stringify(list));
t((await V.readAll(await V.unlock("482915"))).length===1,"tampered record rejected, others still readable");
// change to pattern
await V.changeSecret(await V.unlock("482915"),"pattern","1-5-9-6-3");
try{await V.unlock("482915");t(false,"old PIN stops working")}catch(e){t(true,"old PIN stops working")}
t((await V.readAll(await V.unlock("1-5-9-6-3"))).length===1,"pattern unlocks same chats");
// lockout after 5 wrong
for(let i=0;i<5;i++){try{await V.unlock("1-2-3-4")}catch(e){}}
t(V.lockoutRemainingMs()>0,"lockout after 5 wrong tries");
try{await V.unlock("1-5-9-6-3");t(false,"locked even with right pattern")}catch(e){t(e.message==="locked-out","locked even with right pattern during lockout")}
// invalid secrets
try{await V.setup("pin","1234");t(false,"4-digit PIN refused")}catch(e){t(true,"4-digit PIN refused")}
V.reset(); t(!V.exists() && V.count()===0,"reset erases vault");
console.log(`\n${ok} passed, ${bad} failed`); process.exit(bad?1:0);
