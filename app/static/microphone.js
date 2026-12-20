export function wav(samples, rate) {
  const data = new DataView(new ArrayBuffer(44 + samples.length * 2));
  function label(pos, text) {
    [...text].forEach((c, i) => data.setUint8(pos + i, c.charCodeAt(0)));
  }
  label(0, 'RIFF');
  data.setUint32(4, data.byteLength - 8, true);
  label(8, 'WAVEfmt ');
  data.setUint32(16, 16, true);
  data.setUint16(20, 1, true); // PCM
  data.setUint16(22, 1, true);
  data.setUint32(24, rate, true);
  data.setUint32(28, rate * 2, true);
  data.setUint16(32, 2, true);
  data.setUint16(34, 16, true);
  label(36, 'data');
  data.setUint32(40, samples.length * 2, true);
  samples.forEach((v, i) => data.setInt16(44 + i * 2, Math.max(-1, Math.min(1, v)) * 32767, true));
  return new Blob([data], {type:'audio/wav'});
}

export async function capture(done) {
  if (!navigator.mediaDevices || !window.AudioWorkletNode)
    throw new Error('Use HTTPS or localhost with microphone access, or upload a WAV.');
  const stream = await navigator.mediaDevices.getUserMedia({audio:{channelCount:1}});
  let context, timer, finished = false;
  function close() {
    clearTimeout(timer);
    stream.getTracks().forEach(t => t.stop());
    if (context) context.close();
  }
  try {
    context = new AudioContext({sampleRate:16000});
    await context.audioWorklet.addModule('/static/capture.js');
    const rate = context.sampleRate;
    const buffer = new Float32Array(rate * 45);
    const node = new AudioWorkletNode(context, 'capture');
    let used = 0;
    function stop() {
      if (finished) return;
      finished = true;
      close();
      done(wav(buffer.subarray(0, used), rate));
    }
    node.port.onmessage = ({data}) => {
      if (finished) return;
      const chunk = data.subarray(0, buffer.length - used);
      buffer.set(chunk, used);
      used += chunk.length;
      if (used === buffer.length) stop();
    };
    context.createMediaStreamSource(stream).connect(node).connect(context.destination);
    await context.resume();
    timer = setTimeout(stop, 45000);
    return stop;
  } catch (e) {
    close();
    throw e;
  }
}
