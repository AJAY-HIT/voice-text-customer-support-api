// Optional Node 22+ smoke test. Runs the actual UI handlers against a live demo
// server using a tiny DOM test double. No microphone, browser or credentials used.
import assert from 'node:assert/strict';
import {writeFileSync} from 'node:fs';
import {wav} from '../app/static/microphone.js';

const url = process.env.RELAY_TEST_URL || 'http://127.0.0.1:8000';
const http = globalThis.fetch;
const html = await (await http(url)).text();
const elements = new Map();
function element() {
  return {style:{setProperty(){}},classList:{toggle(){}},setAttribute(){},
    removeAttribute(){},append(){},pause(){},value:'',checked:false,hidden:false};
}
for (const m of html.matchAll(/id="([^"]+)"/g)) elements.set(m[1], element());
const get = key => {assert(elements.has(key), 'Missing element: '+key); return elements.get(key);};
globalThis.document = {getElementById:get,createElement:element,querySelector:element,querySelectorAll:()=>[]};
globalThis.window = {innerWidth:1200};
globalThis.fetch = (path, opts) => http(url + path, opts);
await import('../app/static/ui.js');
assert.equal(get('mode').textContent, 'Demo replies');
for (const [message,label] of [['Thanks!','positive'],['Charged twice!','negative'],['Where is my order?','neutral']]) {
  get('message').value = message;
  await get('send').onclick();
  assert.equal(get('sentiment').textContent,label);
  assert.equal(get('transcript').textContent,message);
  assert.equal(get('result').hidden,false);
}
get('reset').onclick();
await get('send').onclick();
assert.equal(get('error').hidden,false);
get('voice').onclick();
assert.match(get('voiceHelp').textContent,/unavailable/);
const samples = Float32Array.from({length:16000}, (_,i) => Math.sin(2*Math.PI*i*440/16000));
const blob = wav(samples,16000);
const bytes = new Uint8Array(await blob.arrayBuffer());
assert.equal(bytes.length,32044);
assert.equal(new TextDecoder().decode(bytes.slice(8,12)), 'WAVE');
if (process.env.RELAY_TEST_WAV) writeFileSync(process.env.RELAY_TEST_WAV, bytes);
console.log('Passed UI handler, local API and WAV encoder smoke checks.');
