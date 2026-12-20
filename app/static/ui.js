import {capture} from './microphone.js';

const $ = id => document.getElementById(id);
const Recognizer = window.SpeechRecognition || window.webkitSpeechRecognition;
let cfg, voice = false, clip, stopRecording, speaking, answer;
const cloudVoice = () => voice && cfg?.speech === 'google';
const showError = msg => {
  $('error').textContent = msg;
  $('error').hidden = !msg;
};
for (let i=0; i<25; i++) {
  const bar = document.createElement('i');
  const envelope = Math.sin(Math.PI * i / 24);
  bar.style.height = (8 + 84 * envelope * Math.abs(Math.cos(i * .78))) + '%';
  bar.style.setProperty('--o', .25 + envelope * .75);
  bar.style.setProperty('--d', (-i*.13) + 's');
  document.querySelector('.bars').append(bar);
}
function count() {
  $('count').textContent = $('message').value.length + ' / 2000';
}
function setClip(blob) {
  clip = blob;
  if ($('preview').src) URL.revokeObjectURL($('preview').src);
  $('preview').removeAttribute('src');
  $('preview').hidden = !clip;
  if (clip) $('preview').src = URL.createObjectURL(clip);
}
function switchMode(next) {
  voice = next;
  showError('');
  $('text').setAttribute('aria-pressed', !voice);
  $('voice').setAttribute('aria-pressed', voice);
  $('typed').hidden = cloudVoice();
  $('voiceTools').hidden = !voice;
  $('upload').hidden = !cloudVoice();
  $('preview').hidden = !cloudVoice() || !clip;
  $('record').hidden = !cloudVoice() && !Recognizer;
  $('recordLabel').textContent = cloudVoice() ? 'Start recording' : 'Start dictation';
  $('voiceHelp').textContent = cloudVoice()
    ? 'Record or upload a mono 16-bit PCM WAV, 8–48 kHz, up to 45 seconds. Review it before sending to Google.'
    : Recognizer ? 'Dictation replaces the text below. Your browser may send audio to its speech provider. Review the text before sending.'
                 : 'Dictation is unavailable in this browser. Type a message or enable Google speech on the server.';
  $('sendLabel').textContent = cloudVoice() ? 'Send recording' : 'Generate reply';
}
function lock(busy, recording=false) {
  for (const id of ['text','voice','send','message','reset','key','file','speak'])
    $(id).disabled = busy;
  document.querySelectorAll('[data-example]').forEach(b => b.disabled = busy);
  $('record').disabled = busy && !recording;
  $('record').classList.toggle('active', recording);
  if (recording) $('recordLabel').textContent = 'Stop';
}
function finished() {
  stopRecording = null;
  lock(false);
  $('recordLabel').textContent = cloudVoice() ? 'Start recording' : 'Start dictation';
}
function stopPlayback() {
  if (speaking) window.speechSynthesis.cancel();
  speaking = null;
  $('playLabel').textContent = 'Play reply';
  $('audio').pause();
  $('preview').pause();
}
$('record').onclick = async () => {
  if (stopRecording) return stopRecording();
  stopPlayback();
  showError('');
  lock(true);
  try {
    if (cloudVoice()) {
      setClip(null);
      $('file').value = '';
      stopRecording = await capture(blob => {setClip(blob); finished();});
    } else {
      const r = new Recognizer();
      r.lang = cfg.language;
      r.onresult = e => {
        $('message').value = e.results[0][0].transcript;
        $('speak').checked = true;
        count();
      };
      r.onerror = e => showError('Dictation failed (' + e.error + '). Check microphone permissions or type your message.');
      r.onend = finished;
      stopRecording = () => r.stop();
      r.start();
    }
    lock(true, true);
  } catch(e) {
    finished();
    showError(e.message || 'Microphone unavailable. Check browser permissions.');
  }
};
$('file').onchange = () => {
  const file = $('file').files[0];
  showError('');
  if (file?.size > 4385536) {
    $('file').value = '';
    setClip(null);
    showError('File too large. Record up to 45 seconds of mono WAV audio.');
  } else setClip(file);
};
function clearOutput(busy=false) {
  stopPlayback();
  $('audio').removeAttribute('src');
  answer = null;
  $('result').hidden = true;
  $('empty').hidden = false;
  $('empty').classList.toggle('busy',busy);
  $('emptyTitle').textContent = busy ? 'Preparing a reply…' : 'Ready to respond';
  $('emptyText').textContent = busy ? 'Processing your request.' : 'Your reply and sentiment analysis will appear here.';
  $('latency').textContent = '';
  for (const id of ['reply','transcript','warning','stamp']) $(id).textContent = '';
}
function render(data, ms) {
  answer = data;
  for (const key of ['sentiment','style','reply','transcript']) $(key).textContent = data[key];
  $('sentiment').className = data.sentiment;
  $('play').hidden = data.playback !== 'browser';
  $('audio').hidden = !data.audio_mp3_base64;
  if (data.audio_mp3_base64) $('audio').src = 'data:audio/mpeg;base64,' + data.audio_mp3_base64;
  $('warning').textContent = data.warnings.join(' ');
  $('stamp').textContent = [data.engine === 'demo' ? 'Demo rules' : 'OpenRouter',
    data.channel === 'voice' ? 'Google speech' : 'Text API', 'Storage ' + data.storage].join('  ·  ');
  $('latency').textContent = Math.round(ms) + ' ms';
  $('empty').hidden = true;
  $('result').hidden = false;
  if (window.innerWidth <= 850) document.querySelector('.output').scrollIntoView({behavior:'smooth'});
}
$('send').onclick = async () => {
  const message = $('message').value.trim();
  if (cfg.key_required && !$('key').value) return showError('Enter the support API key from the server configuration.');
  if (cloudVoice() ? !clip : !message)
    return showError(cloudVoice() ? 'Record or upload a WAV first.' : 'Enter a customer message first.');
  showError('');
  lock(true);
  clearOutput(true);
  const headers = {};
  if (cfg.key_required) headers['X-API-Key'] = $('key').value;
  let body;
  if (cloudVoice()) {
    body = new FormData();
    body.append('audio',clip,'request.wav');
  } else {
    body = JSON.stringify({message, speak:$('speak').checked});
    headers['Content-Type'] = 'application/json';
  }
  const start = performance.now();
  try {
    const response = await fetch('/v1/support/' + (cloudVoice() ? 'voice' : 'text'),
      {method:'POST',headers,body});
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || 'Unable to process the request.');
    render(data,performance.now() - start);
  } catch(e) {
    clearOutput();
    showError(e.message);
  } finally { lock(false); }
};
$('play').onclick = () => {
  if (speaking) return stopPlayback();
  if (!window.speechSynthesis) {
    $('warning').textContent = 'Speech playback is unavailable in this browser.';
    return;
  }
  const utterance = new SpeechSynthesisUtterance(answer.reply);
  speaking = utterance;
  utterance.lang = cfg.language;
  utterance.onend = () => {if (utterance === speaking) stopPlayback();};
  utterance.onerror = () => {
    if (utterance !== speaking) return;
    stopPlayback();
    $('warning').textContent = 'Could not play speech. Check installed browser voices.';
  };
  $('playLabel').textContent = 'Stop';
  speechSynthesis.speak(utterance);
};
$('copy').onclick = async () => {
  try {
    await navigator.clipboard.writeText(answer.reply);
    $('copy').lastChild.textContent = 'Copied';
    setTimeout(() => $('copy').lastChild.textContent = 'Copy',1600);
  } catch { $('warning').textContent = 'Select the reply text to copy it manually.'; }
};
$('text').onclick = () => switchMode(false);
$('voice').onclick = () => switchMode(true);
$('message').oninput = count;
document.querySelectorAll('[data-example]').forEach(b => b.onclick = () => {
  $('message').value = b.dataset.example;
  count();
  showError('');
});
$('reset').onclick = () => {
  clearOutput();
  setClip(null);
  $('file').value = $('message').value = $('key').value = '';
  $('speak').checked = true;
  switchMode(false);
  count();
};
count();
lock(true);
try {
  const response = await fetch('/health');
  if (!response.ok) throw new Error();
  cfg = await response.json();
  $('mode').textContent = cfg.engine === 'demo' ? 'Demo replies' : 'OpenRouter';
  $('access').hidden = !cfg.key_required;
  $('info').textContent = [
    cfg.engine === 'demo' ? 'Rule-based replies' : 'Messages sent to OpenRouter',
    cfg.speech === 'google' ? 'Google Cloud speech' : 'Browser speech (may use online services)',
    cfg.firestore ? (cfg.transcripts ? 'Firestore saves transcripts and replies' : 'Firestore saves metadata only') : 'No database storage'
  ].join('  ·  ');
  switchMode(false);
  lock(false);
} catch { showError('Server unavailable. Check the API and refresh this page.'); }
